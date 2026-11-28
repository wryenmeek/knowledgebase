// Copyright 2026 Google LLC
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

/**
 * jules-account-probe.ts
 *
 * Read-only diagnostic that surfaces source/session/quota state for the
 * operator's Jules account. Use this to diagnose session-cap saturation
 * events without any side effects.
 *
 * Usage:
 *   bun run scripts/fleet/jules-account-probe.ts
 *
 * Output: structured JSON envelope written to stdout.
 */

import { jules } from "@google/jules-sdk";
import type { JulesClient, SessionResource } from "@google/jules-sdk";
import { CURRENT_REPO_SOURCE } from "./archive-stale-sessions.js";
import { assertFleetEnvironment } from "./env.js";

/**
 * Session-scan bounds (#799). The account holds 1,000+ sessions across repos;
 * walking every page exceeded the 5-minute workflow timeout. The Jules list
 * API is assumed newest-first (the SDK's incremental `sync()` relies on this
 * ordering; not verified against the live API), so the cap keeps the first
 * sessions returned. When the scan stops early, totals are lower bounds and
 * `scan.truncated` is true: older stuck `inProgress` sessions beyond the cap
 * are not counted. The installed SDK offers no documented server-side state
 * filter (`sessions({ filter })` is an AIP-160 string documented only for
 * `archived`; `select({ where: { state } })` queries the local cache), so the
 * probe cannot ask the API for active sessions only.
 *
 * The deadline covers sources + sessions. A `deadline` stop means the result
 * is inconclusive; the workflow `notify` job must not report recovery for it.
 */
export const DEFAULT_MAX_SESSIONS = 500;
export const DEFAULT_SESSION_SCAN_DEADLINE_MS = 120_000;
export const SESSION_PAGE_SIZE = 100;

// States that count as "active" (consuming quota)
const ACTIVE_STATES = new Set([
  "queued",
  "planning",
  "awaitingPlanApproval",
  "awaitingUserFeedback",
  "inProgress",
  "paused",
]);

export interface ProbeSource {
  name: string;
  id: string;
  type: string;
  githubRepo?: { owner: string; repo: string };
}

export interface SessionAgeEntry {
  sessionId: string;
  ageHuman: string;
  createdAt: string;
}

export interface SourceSessionSummary {
  sourceName: string;
  activeSessionCount: number;
  inProgressSessionCount: number;
  inProgressAges: SessionAgeEntry[];
}

export type SessionScanStopReason = "exhausted" | "maxSessions" | "deadline";

export interface SessionScanSummary {
  sessionsScanned: number;
  maxSessions: number;
  deadlineMs: number;
  stopReason: SessionScanStopReason;
  truncated: boolean;
}

export interface RepoScopedSummary {
  sourceName: string;
  sessions: number;
  activeSessions: number;
  inProgressSessions: number;
}

export interface AccountProbeOptions {
  maxSessions?: number;
  deadlineMs?: number;
}

export interface AccountProbeEnvelope {
  probedAt: string;
  sources: ProbeSource[];
  sessionsBySource: SourceSessionSummary[];
  scan: SessionScanSummary;
  repoScoped: RepoScopedSummary;
  totals: {
    sources: number;
    sessions: number;
    activeSessions: number;
    inProgressSessions: number;
  };
}

function formatAgeDuration(ageMs: number): string {
  const totalSeconds = Math.floor(ageMs / 1000);
  const days = Math.floor(totalSeconds / 86400);
  const hours = Math.floor((totalSeconds % 86400) / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  if (days > 0) {
    return `${days}d ${hours}h`;
  }
  if (hours > 0) {
    return `${hours}h ${minutes}m`;
  }
  return `${minutes}m`;
}

const DEADLINE = Symbol("deadline");

/** Race one iterator step against an absolute wall-clock deadline. */
async function nextBefore<T>(
  iterator: AsyncIterator<T>,
  deadlineAt: number,
): Promise<IteratorResult<T> | typeof DEADLINE> {
  const remaining = deadlineAt - Date.now();
  if (remaining <= 0) {
    return DEADLINE;
  }
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<typeof DEADLINE>((resolve) => {
    timer = setTimeout(() => resolve(DEADLINE), remaining);
  });
  try {
    return await Promise.race([iterator.next(), timeout]);
  } finally {
    clearTimeout(timer);
  }
}

/** Stop a cursor without waiting on a possibly hung in-flight page fetch. */
function releaseIterator<T>(iterator: AsyncIterator<T>): void {
  void Promise.resolve(iterator.return?.()).catch(() => undefined);
}

function validateBounds(maxSessions: number, deadlineMs: number): void {
  if (!Number.isInteger(maxSessions) || maxSessions < 1) {
    throw new Error(`maxSessions must be a positive integer; got ${maxSessions}`);
  }
  if (!Number.isFinite(deadlineMs) || deadlineMs <= 0) {
    throw new Error(`deadlineMs must be a positive number; got ${deadlineMs}`);
  }
}

/**
 * Pull sessions until the list is exhausted, `maxSessions` is reached, or the
 * absolute `deadlineAt` passes. Each `next()` is raced against the remaining
 * budget, so a hung page fetch is bounded too. At the cap, one extra item is
 * peeked so a list of exactly `maxSessions` reports `exhausted`, not truncated.
 */
export async function collectSessionsBounded(
  client: JulesClient,
  maxSessions: number,
  deadlineAt: number,
): Promise<{ sessions: SessionResource[]; stopReason: SessionScanStopReason }> {
  const sessions: SessionResource[] = [];
  const iterator = client
    .sessions({ pageSize: Math.min(SESSION_PAGE_SIZE, maxSessions), persist: false })
    [Symbol.asyncIterator]();

  while (true) {
    const step = await nextBefore(iterator, deadlineAt);
    if (step === DEADLINE) {
      releaseIterator(iterator);
      return { sessions, stopReason: "deadline" };
    }
    if (step.done) {
      return { sessions, stopReason: "exhausted" };
    }
    if (sessions.length >= maxSessions) {
      // Peeked item exists beyond the cap: the list really is truncated.
      releaseIterator(iterator);
      return { sessions, stopReason: "maxSessions" };
    }
    sessions.push(step.value);
  }
}

async function collectSourcesBounded(
  client: JulesClient,
  deadlineAt: number,
): Promise<{ sources: ProbeSource[]; timedOut: boolean }> {
  const sources: ProbeSource[] = [];
  const iterator = client.sources()[Symbol.asyncIterator]();
  while (true) {
    const step = await nextBefore(iterator, deadlineAt);
    if (step === DEADLINE) {
      releaseIterator(iterator);
      return { sources, timedOut: true };
    }
    if (step.done) {
      return { sources, timedOut: false };
    }
    const source = step.value;
    const entry: ProbeSource = { name: source.name, id: source.id, type: source.type };
    if (source.type === "githubRepo") {
      entry.githubRepo = { owner: source.githubRepo.owner, repo: source.githubRepo.repo };
    }
    sources.push(entry);
  }
}

export async function runAccountProbe(
  client: JulesClient,
  options: AccountProbeOptions = {},
): Promise<AccountProbeEnvelope> {
  const maxSessions = options.maxSessions ?? DEFAULT_MAX_SESSIONS;
  const deadlineMs = options.deadlineMs ?? DEFAULT_SESSION_SCAN_DEADLINE_MS;
  validateBounds(maxSessions, deadlineMs);
  const probedAt = new Date().toISOString();
  // One wall-clock budget covers both the sources and the sessions listing.
  const deadlineAt = Date.now() + deadlineMs;

  const { sources, timedOut: sourcesTimedOut } = await collectSourcesBounded(client, deadlineAt);

  // Bounded, read-only session scan (no write-through cache persistence).
  const { sessions, stopReason } = sourcesTimedOut
    ? { sessions: [] as SessionResource[], stopReason: "deadline" as const }
    : await collectSessionsBounded(client, maxSessions, deadlineAt);

  // Aggregate by source
  const now = Date.now();
  const bySource = new Map<
    string,
    { active: number; inProgress: number; inProgressAges: SessionAgeEntry[] }
  >();

  let totalActive = 0;
  let totalInProgress = 0;

  for (const session of sessions) {
    const sourceName = session.sourceContext?.source || "(no source)";
    if (!bySource.has(sourceName)) {
      bySource.set(sourceName, { active: 0, inProgress: 0, inProgressAges: [] });
    }
    const bucket = bySource.get(sourceName)!;

    if (ACTIVE_STATES.has(session.state)) {
      bucket.active++;
      totalActive++;
    }

    if (session.state === "inProgress") {
      bucket.inProgress++;
      totalInProgress++;
      const ageMs = now - new Date(session.createTime).getTime();
      bucket.inProgressAges.push({
        sessionId: session.id,
        ageHuman: formatAgeDuration(ageMs),
        createdAt: session.createTime,
      });
    }
  }

  const sessionsBySource: SourceSessionSummary[] = Array.from(bySource.entries()).map(
    ([sourceName, data]) => ({
      sourceName,
      activeSessionCount: data.active,
      inProgressSessionCount: data.inProgress,
      inProgressAges: data.inProgressAges,
    })
  );

  const repoBucket = bySource.get(CURRENT_REPO_SOURCE);
  const repoScoped: RepoScopedSummary = {
    sourceName: CURRENT_REPO_SOURCE,
    sessions: sessions.filter((s) => s.sourceContext?.source === CURRENT_REPO_SOURCE).length,
    activeSessions: repoBucket?.active ?? 0,
    inProgressSessions: repoBucket?.inProgress ?? 0,
  };

  return {
    probedAt,
    sources,
    sessionsBySource,
    scan: {
      sessionsScanned: sessions.length,
      maxSessions,
      deadlineMs,
      stopReason,
      truncated: stopReason !== "exhausted",
    },
    repoScoped,
    totals: {
      sources: sources.length,
      sessions: sessions.length,
      activeSessions: totalActive,
      inProgressSessions: totalInProgress,
    },
  };
}

async function main(): Promise<void> {
  assertFleetEnvironment({ requireJulesApiKey: true });
  const result = await runAccountProbe(jules);
  if (result.scan.truncated) {
    console.error(
      `⚠️ jules-account-probe: session scan stopped early (${result.scan.stopReason}) after ` +
        `${result.scan.sessionsScanned} sessions; totals are lower bounds.`,
    );
  }
  await new Promise<void>((resolve) => {
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`, () => resolve());
  });
  if (result.scan.stopReason === "deadline") {
    // A hung page fetch may still hold the event loop open; exit explicitly.
    process.exit(0);
  }
}

if (import.meta.main) {
  main().catch((error: unknown) => {
    console.error("❌ jules-account-probe failed:", String(error));
    process.exit(1);
  });
}
