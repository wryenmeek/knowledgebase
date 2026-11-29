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
 * Conflict-recovery re-dispatch for `.github/workflows/fleet-merge.yml`
 * (issue #823, ADR-019 Amendment 5).
 *
 * Resolves the original task prompt for the conflicting PR's Jules session
 * (resolve-task-prompt.ts: shared fleet-state reader + `issue_tasks.json` on
 * the protected main checkout), starts a new Jules session with it, and then
 * merges `{taskId, sessionId: <new id>}` into `.fleet/<date>/sessions.json` on
 * the unprotected `fleet-state` branch through persistFleetSessions (never
 * `main`). The workflow closes the original PR only after this CLI exits 0,
 * so a failed persist leaves the original PR open.
 *
 * Resolution is three-state (plus a missing prompt):
 * - mapped: dispatch the main prompt, then persist the new session.
 * - unmapped (or no/invalid FLEET_SESSION_ID): dispatch the PR body
 *   (FLEET_FALLBACK_PROMPT) and persist nothing (no taskId); `::warning::`.
 * - no-prompt (mapped task has no prompt on main): same as unmapped; the
 *   inconsistent mapping is not extended.
 * - error (fleet-state fetch failed, malformed sessions.json or
 *   issue_tasks.json): `::error::` and exit 1 BEFORE jules.run, so "unmapped"
 *   is never assumed from unreadable state and the original PR stays open.
 *
 * Env: JULES_REPO (owner/repo), JULES_BASE_BRANCH, FLEET_SESSION_ID (may be
 * empty), FLEET_FALLBACK_PROMPT (PR body), JULES_API_KEY (read by the SDK).
 * Exit 0: dispatched (and persisted when mapped). Exit 1: the mapping could
 * not be read (nothing dispatched), jules.run failed or returned an invalid
 * session id, or the fleet-state persist failed after its retries. Exit 2: invalid input (nothing dispatched).
 */

import { findFleetRepoRoot } from "./github/fleet-paths.js";
import {
  createGitRunner,
  mergeFleetSessions,
  persistFleetSessions,
  type GitRunner,
  type PersistFleetSessionsOptions,
  type PersistFleetSessionsResult,
} from "./github/fleet-state.js";
import {
  SESSION_ID_PATTERN,
  resolveTaskPromptState,
  type ResolvedTaskPrompt,
} from "./resolve-task-prompt.js";

export const REPO_SLUG_PATTERN = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;
// Git ref-name subset; rejects leading '-' so the value cannot become an option.
export const BASE_BRANCH_PATTERN = /^[A-Za-z0-9_][A-Za-z0-9_./-]{0,254}$/;

export interface JulesRunRequest {
  prompt: string;
  source: { github: string; baseBranch: string };
}

export type JulesRunner = (request: JulesRunRequest) => Promise<{ id: string }>;

export interface RedispatchInput {
  repo: string;
  baseBranch: string;
  sessionId: string;
  fallbackPrompt: string;
}

export interface RedispatchDeps {
  root: string;
  git: GitRunner;
  runJules: JulesRunner;
  persistOptions?: Omit<PersistFleetSessionsOptions, "git" | "seedIfMissing">;
  log?: (message: string) => void;
  warn?: (message: string) => void;
}

export interface RedispatchResult {
  newSessionId: string;
  resolved: ResolvedTaskPrompt | null;
  persist: PersistFleetSessionsResult | null;
}

export class RedispatchInputError extends Error {}

export function parseRedispatchEnv(env: NodeJS.ProcessEnv): RedispatchInput {
  const repo = env.JULES_REPO ?? "";
  const baseBranch = env.JULES_BASE_BRANCH ?? "";
  if (!REPO_SLUG_PATTERN.test(repo)) {
    throw new RedispatchInputError("JULES_REPO must be an owner/repo slug.");
  }
  if (!BASE_BRANCH_PATTERN.test(baseBranch) || baseBranch.includes("..")) {
    throw new RedispatchInputError("JULES_BASE_BRANCH must be a plain branch name.");
  }
  return {
    repo,
    baseBranch,
    sessionId: (env.FLEET_SESSION_ID ?? "").trim(),
    fallbackPrompt: env.FLEET_FALLBACK_PROMPT ?? "",
  };
}

export class RedispatchResolutionError extends Error {}

function resolvePrompt(
  input: RedispatchInput,
  deps: RedispatchDeps,
  log: (message: string) => void,
  warn: (message: string) => void
): ResolvedTaskPrompt | null {
  if (input.sessionId.length === 0) {
    warn("No Jules session id found in the PR body; dispatching the PR body.");
    return null;
  }
  if (!SESSION_ID_PATTERN.test(input.sessionId)) {
    warn("FLEET_SESSION_ID is not a plain Jules session id; dispatching the PR body.");
    return null;
  }
  const result = resolveTaskPromptState(input.sessionId, { root: deps.root, git: deps.git, warn });
  switch (result.status) {
    case "mapped":
      return result.resolved;
    case "unmapped":
      return null;
    case "no-prompt":
      log(
        `::warning::Session ${input.sessionId} maps to task "${result.taskId}" (${result.fleetDate}) via ${result.source}, but that task has no prompt on main; dispatching the PR body without recording the new session.`
      );
      return null;
    case "error":
      log(
        `::error::Cannot read the fleet session mapping for session ${input.sessionId} (${result.reason}). Not re-dispatching; the original PR stays open.`
      );
      throw new RedispatchResolutionError(`fleet session mapping unreadable: ${result.reason}`);
  }
}

/**
 * Dispatches a new Jules session for the conflicting task and, when the old
 * session maps to a taskId, persists the new mapping to fleet-state. Throws
 * RedispatchInputError before any dispatch on invalid input; any other throw
 * means the caller must not close the original PR.
 */
export async function redispatchTask(
  input: RedispatchInput,
  deps: RedispatchDeps
): Promise<RedispatchResult> {
  const log = deps.log ?? console.log;
  const warn = deps.warn ?? console.warn;

  const resolved = resolvePrompt(input, deps, log, warn);
  const prompt = resolved ? resolved.prompt : input.fallbackPrompt;
  if (prompt.trim().length === 0) {
    throw new RedispatchInputError("No task prompt resolved and FLEET_FALLBACK_PROMPT is empty.");
  }
  if (resolved) {
    log(`Resolved session ${input.sessionId} -> task "${resolved.taskId}" (${resolved.fleetDate}) via ${resolved.source}.`);
  }

  const run = await deps.runJules({
    prompt,
    source: { github: input.repo, baseBranch: input.baseBranch },
  });
  const newSessionId = typeof run?.id === "string" ? run.id : "";
  if (!SESSION_ID_PATTERN.test(newSessionId)) {
    throw new Error("jules.run returned an invalid session id; refusing to record it.");
  }
  log(`Re-dispatched session: ${newSessionId}`);

  if (!resolved) {
    log(
      `::warning::Session ${input.sessionId || "<none>"} is not mapped to a fleet task; new session ${newSessionId} is not recorded in fleet-state (archive-stale-sessions --apply will skip it).`
    );
    return { newSessionId, resolved, persist: null };
  }

  const update = { taskId: resolved.taskId, sessionId: newSessionId };
  try {
    const persist = await persistFleetSessions(resolved.fleetDate, [update], {
      ...deps.persistOptions,
      git: deps.git,
      seedIfMissing: mergeFleetSessions(resolved.sessions, [update]),
      log: deps.persistOptions?.log ?? log,
      warn: deps.persistOptions?.warn ?? warn,
    });
    return { newSessionId, resolved, persist };
  } catch (error) {
    const detail = error instanceof Error ? error.message : String(error);
    log(
      `::error::New Jules session ${newSessionId} (fleet date ${resolved.fleetDate}, task "${resolved.taskId}") was dispatched but not recorded in .fleet/${resolved.fleetDate}/sessions.json on fleet-state (${detail}). The original PR stays open. Before retrying, either archive session ${newSessionId} in Jules or record {"taskId": "${resolved.taskId}", "sessionId": "${newSessionId}"} in .fleet/${resolved.fleetDate}/sessions.json on fleet-state manually.`
    );
    throw error;
  }
}

async function defaultJulesRunner(request: JulesRunRequest): Promise<{ id: string }> {
  const { jules } = await import("@google/jules-sdk");
  const run = await jules.run(request);
  return { id: run.id };
}

export async function main(
  env: NodeJS.ProcessEnv = process.env,
  overrides: Partial<RedispatchDeps> = {}
): Promise<number> {
  let input: RedispatchInput;
  try {
    input = parseRedispatchEnv(env);
  } catch (error) {
    console.error(error instanceof Error ? error.message : String(error));
    return 2;
  }
  const root = overrides.root ?? findFleetRepoRoot();
  const deps: RedispatchDeps = {
    ...overrides,
    root,
    git: overrides.git ?? createGitRunner(root),
    runJules: overrides.runJules ?? defaultJulesRunner,
  };
  try {
    await redispatchTask(input, deps);
    return 0;
  } catch (error) {
    const detail = error instanceof Error ? error.message : String(error);
    if (error instanceof RedispatchInputError) {
      console.error(detail);
      return 2;
    }
    console.error(`Re-dispatch failed: ${detail}`);
    return 1;
  }
}

if (import.meta.main) {
  process.exit(await main());
}
