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
 * read it back through this module.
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

/** Runs `git <args>` and returns stdout; throws on a non-zero exit. */
export type GitRunner = (args: string[]) => string;

export function createGitRunner(cwd: string): GitRunner {
  return (args) =>
    execFileSync("git", args, {
      cwd,
      encoding: "utf8",
      stdio: ["ignore", "pipe", "pipe"],
    });
}

export function fleetSessionsRelativePath(fleetDate: string): string {
  return `.fleet/${assertFleetDate(fleetDate)}/sessions.json`;
}

/**
 * Fetches `fleet-state` into `refs/remotes/origin/fleet-state`. Returns false
 * when the branch (or the remote) is unavailable; callers treat that the same
 * as a missing mapping and keep their fail-closed behaviour.
 */
export function fetchFleetState(git: GitRunner): boolean {
  try {
    git(["fetch", "--quiet", "--no-tags", "origin", FLEET_STATE_FETCH_REFSPEC]);
    return true;
  } catch {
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
  /** When set, `fleet-state` is consulted first (canonical store). */
  git?: GitRunner;
  /** Fetch `fleet-state` before reading. Defaults to true. */
  fetch?: boolean;
  /** Local `.fleet` root used as a fallback (historical files on main, same-run writes). */
  localFleetRoot?: string;
}

/**
 * Reads `.fleet/<date>/sessions.json`, preferring
 * `origin/fleet-state:.fleet/<date>/sessions.json` and falling back to the
 * local working tree. Returns null when the mapping exists in neither place;
 * throws on an invalid date or a malformed mapping.
 */
export function readFleetSessions(
  fleetDate: string,
  options: ReadFleetSessionsOptions
): FleetSessionsReadResult | null {
  const relativePath = fleetSessionsRelativePath(fleetDate);

  if (options.git) {
    if (options.fetch !== false) {
      fetchFleetState(options.git);
    }
    const raw = readFromFleetState(options.git, relativePath);
    if (raw !== null) {
      const source = `origin/${FLEET_STATE_BRANCH}:${relativePath}`;
      return { sessions: parseFleetSessions(raw, source), source };
    }
  }

  if (options.localFleetRoot) {
    const localPath = path.join(options.localFleetRoot, fleetDate, "sessions.json");
    if (fs.existsSync(localPath)) {
      return {
        sessions: parseFleetSessions(fs.readFileSync(localPath, "utf8"), localPath),
        source: localPath,
      };
    }
  }

  return null;
}
