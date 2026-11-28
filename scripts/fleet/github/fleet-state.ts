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
 * Shared reader for the fleet session mapping (`.fleet/<date>/sessions.json`)
 * persisted on the unprotected `fleet-state` branch (ADR-019 Amendment 5,
 * issue #375). fleet-dispatch-after-merge.yml commits the mapping there after
 * `fleet-dispatch.ts` writes it; archive-stale-sessions.ts and fleet-merge.ts
 * read it back through this module, and fleet-merge.ts pushes its redispatch
 * write-back there through persistFleetSessions() (issue #812).
 */

import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { assertFleetDate } from "./fleet-paths.js";

export const FLEET_STATE_BRANCH = "fleet-state";
export const FLEET_STATE_REMOTE_REF = `refs/remotes/origin/${FLEET_STATE_BRANCH}`;
// Explicit refspec so the read works in clones whose remote.origin.fetch is
// narrowed to main (single-branch / actions/checkout clones).
export const FLEET_STATE_FETCH_REFSPEC = `+refs/heads/${FLEET_STATE_BRANCH}:${FLEET_STATE_REMOTE_REF}`;

export interface FleetSessionMapping {
  taskId: string;
  sessionId: string;
}

export interface FleetSessionsReadResult {
  sessions: FleetSessionMapping[];
  source: string;
}

/**
 * Runs `git <args>` (feeding `input` on stdin when given) and returns stdout;
 * throws on a non-zero exit.
 */
export type GitRunner = (args: string[], input?: string) => string;

export function createGitRunner(cwd: string): GitRunner {
  return (args, input) =>
    execFileSync("git", args, {
      cwd,
      encoding: "utf8",
      input: input ?? "",
      stdio: ["pipe", "pipe", "pipe"],
    });
}

export function fleetSessionsRelativePath(fleetDate: string): string {
  return `.fleet/${assertFleetDate(fleetDate)}/sessions.json`;
}

/**
 * Fetches `fleet-state` into `refs/remotes/origin/fleet-state`. Returns false
 * (after logging a warning) when the branch or remote is unavailable; callers
 * treat that the same as a missing mapping and keep their fail-closed
 * behaviour.
 */
export function fetchFleetState(
  git: GitRunner,
  warn: (message: string) => void = console.warn
): boolean {
  try {
    git(["fetch", "--quiet", "--no-tags", "origin", FLEET_STATE_FETCH_REFSPEC]);
    return true;
  } catch (error) {
    const detail = error instanceof Error ? error.message.split("\n")[0] : String(error);
    warn(`Warning: could not fetch origin/${FLEET_STATE_BRANCH} (${detail}); falling back to any already-fetched ref.`);
    return false;
  }
}

export function parseFleetSessions(raw: string, source: string): FleetSessionMapping[] {
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    throw new Error(`Malformed fleet session mapping at ${source}: invalid JSON.`);
  }
  if (!Array.isArray(parsed)) {
    throw new Error(`Malformed fleet session mapping at ${source}: expected a JSON array.`);
  }
  return parsed.map((entry, index) => {
    const candidate = entry as { taskId?: unknown; sessionId?: unknown } | null;
    if (
      typeof candidate !== "object" ||
      candidate === null ||
      typeof candidate.taskId !== "string" ||
      typeof candidate.sessionId !== "string" ||
      candidate.taskId.length === 0 ||
      candidate.sessionId.length === 0
    ) {
      throw new Error(
        `Malformed fleet session mapping at ${source}: entry ${index} must have non-empty string taskId and sessionId.`
      );
    }
    return { taskId: candidate.taskId, sessionId: candidate.sessionId };
  });
}

function readFromFleetState(git: GitRunner, relativePath: string): string | null {
  const object = `${FLEET_STATE_REMOTE_REF}:${relativePath}`;
  try {
    git(["cat-file", "-e", object]);
  } catch {
    return null;
  }
  return git(["show", object]);
}

export interface ReadFleetSessionsOptions {
  /** When set, `fleet-state` is consulted when no local copy exists. */
  git?: GitRunner;
  /** Fetch `fleet-state` before reading it. Defaults to true. */
  fetch?: boolean;
  /**
   * Local `.fleet` root, consulted first: it holds same-run writes and the
   * fleet-merge.ts redispatch write-back (written locally before it is pushed
   * to fleet-state by persistFleetSessions).
   */
  localFleetRoot?: string;
  /** Warning sink for fetch failures. Defaults to console.warn. */
  warn?: (message: string) => void;
}

/**
 * Reads `.fleet/<date>/sessions.json`, preferring the local working tree
 * (fresher within a run when fleet-merge.ts redispatch rewrote it) and falling back to
 * `origin/fleet-state:.fleet/<date>/sessions.json` (CI checkouts of main never
 * carry live-date mappings). Returns null when the mapping exists in neither
 * place; throws on an invalid date or a malformed mapping.
 */
export function readFleetSessions(
  fleetDate: string,
  options: ReadFleetSessionsOptions
): FleetSessionsReadResult | null {
  const relativePath = fleetSessionsRelativePath(fleetDate);

  if (options.localFleetRoot) {
    const localPath = path.join(options.localFleetRoot, fleetDate, "sessions.json");
    if (fs.existsSync(localPath)) {
      return {
        sessions: parseFleetSessions(fs.readFileSync(localPath, "utf8"), localPath),
        source: localPath,
      };
    }
  }

  if (options.git) {
    if (options.fetch !== false) {
      fetchFleetState(options.git, options.warn);
    }
    const raw = readFromFleetState(options.git, relativePath);
    if (raw !== null) {
      const source = `origin/${FLEET_STATE_BRANCH}:${relativePath}`;
      return { sessions: parseFleetSessions(raw, source), source };
    }
  }

  return null;
}

interface TreeEntry {
  mode: string;
  type: string;
  sha: string;
  name: string;
}

function parseLsTree(raw: string): TreeEntry[] {
  return raw
    .split("\0")
    .filter((line) => line.length > 0)
    .map((line) => {
      const tab = line.indexOf("\t");
      const [mode, type, sha] = line.slice(0, tab).split(" ");
      return { mode, type, sha, name: line.slice(tab + 1) };
    });
}

/**
 * Returns a new tree equal to `treeish` with the blob at `segments` replaced,
 * built with `git ls-tree`/`git mktree` so the caller's index and working
 * tree are never touched.
 */
function upsertTreeBlob(
  git: GitRunner,
  treeish: string | null,
  segments: string[],
  blobSha: string
): string {
  const [name, ...rest] = segments;
  const entries = treeish ? parseLsTree(git(["ls-tree", "-z", treeish])) : [];
  const existing = entries.find((entry) => entry.name === name);
  let entry: TreeEntry;
  if (rest.length === 0) {
    if (existing && existing.type !== "blob") {
      throw new Error(`Cannot persist to ${FLEET_STATE_BRANCH}: "${name}" exists and is not a file.`);
    }
    entry = { mode: "100644", type: "blob", sha: blobSha, name };
  } else {
    if (existing && existing.type !== "tree") {
      throw new Error(`Cannot persist to ${FLEET_STATE_BRANCH}: "${name}" exists and is not a directory.`);
    }
    entry = {
      mode: "040000",
      type: "tree",
      sha: upsertTreeBlob(git, existing ? existing.sha : null, rest, blobSha),
      name,
    };
  }
  const next = entries.filter((candidate) => candidate.name !== name).concat(entry);
  const input = next.map((e) => `${e.mode} ${e.type} ${e.sha}\t${e.name}\0`).join("");
  return git(["mktree", "-z"], input).trim();
}

export const FLEET_STATE_PERSIST_MAX_ATTEMPTS = 3;
export const FLEET_STATE_PERSIST_RETRY_DELAY_MS = 5_000;
export const FLEET_STATE_COMMITTER_NAME = "github-actions[bot]";
export const FLEET_STATE_COMMITTER_EMAIL = "github-actions[bot]@users.noreply.github.com";

export interface PersistFleetSessionsOptions {
  git: GitRunner;
  /**
   * Full mapping written only when `origin/fleet-state` has no
   * `.fleet/<date>/sessions.json` yet; ignored once the file exists there.
   */
  seedIfMissing?: FleetSessionMapping[];
  /** Push attempts before failing closed. Defaults to 3 (same as the dispatch workflow). */
  maxAttempts?: number;
  /** Base back-off; attempt N waits N * retryDelayMs. Defaults to 5s. */
  retryDelayMs?: number;
  sleep?: (ms: number) => Promise<void>;
  log?: (message: string) => void;
  warn?: (message: string) => void;
}

export interface PersistFleetSessionsResult {
  status: "pushed" | "unchanged";
  commit: string;
  attempts: number;
}

/**
 * Upserts `updates` (taskId -> sessionId) into `base`: matching taskIds get
 * the new sessionId in place, unknown taskIds are appended, and every other
 * entry is kept verbatim.
 */
export function mergeFleetSessions(
  base: FleetSessionMapping[],
  updates: FleetSessionMapping[]
): FleetSessionMapping[] {
  const merged = base.map((entry) => ({ ...entry }));
  for (const update of updates) {
    const existing = merged.find((entry) => entry.taskId === update.taskId);
    if (existing) {
      existing.sessionId = update.sessionId;
    } else {
      merged.push({ taskId: update.taskId, sessionId: update.sessionId });
    }
  }
  return merged;
}

/**
 * Merges `updates` into `.fleet/<date>/sessions.json` on the tip of
 * `origin/fleet-state` and pushes it with
 * `git push origin -- <commit>:refs/heads/fleet-state` (ADR-019 Amendment 5,
 * issue #812).
 *
 * Every attempt re-fetches `fleet-state`, re-reads the tip's sessions.json,
 * and applies only the `updates` entries on top of it (mergeFleetSessions),
 * so entries written by a competing writer between attempts are preserved
 * rather than clobbered. The push is a plain fast-forward of the commit built
 * on the fetched tip; if the tip moves before the push lands, the push is
 * rejected and the next attempt merges onto the new tip. Push rejections are
 * retried up to `maxAttempts` times; a failed fetch, a missing `fleet-state`
 * branch, a malformed tip mapping, or an invalid date/update throws
 * immediately (fail closed). The commit is assembled with git plumbing
 * (unsigned, fixed bot committer) so the caller's HEAD, index, and working
 * tree are untouched, and the only ref ever written is `fleet-state`
 * (never `main`).
 */
export async function persistFleetSessions(
  fleetDate: string,
  updates: FleetSessionMapping[],
  options: PersistFleetSessionsOptions
): Promise<PersistFleetSessionsResult> {
  const relativePath = fleetSessionsRelativePath(fleetDate);
  const maxAttempts = options.maxAttempts ?? FLEET_STATE_PERSIST_MAX_ATTEMPTS;
  if (!Number.isInteger(maxAttempts) || maxAttempts < 1) {
    throw new Error(`persistFleetSessions maxAttempts must be a positive integer (got ${maxAttempts}).`);
  }
  const retryDelayMs = options.retryDelayMs ?? FLEET_STATE_PERSIST_RETRY_DELAY_MS;
  const sleep = options.sleep ?? ((ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms)));
  const log = options.log ?? console.log;
  const warn = options.warn ?? console.warn;
  const { git } = options;

  const validUpdates = parseFleetSessions(
    JSON.stringify(updates),
    `redispatch update for ${relativePath}`
  );
  const seed = options.seedIfMissing
    ? parseFleetSessions(JSON.stringify(options.seedIfMissing), `redispatch seed for ${relativePath}`)
    : [];

  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    try {
      git(["fetch", "--quiet", "--no-tags", "origin", FLEET_STATE_FETCH_REFSPEC]);
    } catch (error) {
      const detail = error instanceof Error ? error.message.split("\n")[0] : String(error);
      throw new Error(
        `Cannot persist ${relativePath}: fetching origin/${FLEET_STATE_BRANCH} failed on attempt ${attempt} (${detail}).`
      );
    }
    const parent = git(["rev-parse", "--verify", `${FLEET_STATE_REMOTE_REF}^{commit}`]).trim();
    const parentTree = git(["rev-parse", "--verify", `${parent}^{tree}`]).trim();
    const tipObject = `${parent}:${relativePath}`;
    let tipExists = true;
    try {
      git(["cat-file", "-e", tipObject]);
    } catch {
      tipExists = false;
    }
    const base = tipExists
      ? parseFleetSessions(git(["show", tipObject]), `origin/${FLEET_STATE_BRANCH}:${relativePath}`)
      : seed;
    const content = JSON.stringify(mergeFleetSessions(base, validUpdates), null, 2);
    const blob = git(["hash-object", "-w", "--stdin"], content).trim();
    const tree = upsertTreeBlob(git, parentTree, relativePath.split("/"), blob);
    if (tree === parentTree) {
      log(`ℹ️  ${FLEET_STATE_BRANCH} already holds the current ${relativePath}.`);
      return { status: "unchanged", commit: parent, attempts: attempt };
    }
    const commit = git([
      "-c",
      `user.name=${FLEET_STATE_COMMITTER_NAME}`,
      "-c",
      `user.email=${FLEET_STATE_COMMITTER_EMAIL}`,
      "commit-tree",
      "--no-gpg-sign",
      tree,
      "-p",
      parent,
      "-m",
      `chore(fleet): persist redispatch session mapping for ${fleetDate}`,
    ]).trim();
    try {
      git(["push", "--quiet", "origin", "--", `${commit}:refs/heads/${FLEET_STATE_BRANCH}`]);
      log(`✅ ${relativePath} persisted to ${FLEET_STATE_BRANCH}.`);
      return { status: "pushed", commit, attempts: attempt };
    } catch (error) {
      const detail = error instanceof Error ? error.message.split("\n")[0] : String(error);
      warn(
        `⚠️  Push to ${FLEET_STATE_BRANCH} rejected (attempt ${attempt}/${maxAttempts}): ${detail}`
      );
      if (attempt < maxAttempts) {
        await sleep(attempt * retryDelayMs);
      }
    }
  }
  throw new Error(
    `Failed to persist ${relativePath} to ${FLEET_STATE_BRANCH} after ${maxAttempts} attempts.`
  );
}
