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
 * Resolves the original task prompt for a Jules session ID so the
 * fleet-merge.yml conflict-recovery path can re-dispatch it (issue #812).
 *
 * The sessionId -> taskId mapping is read through the shared reader in
 * github/fleet-state.ts (local copy first, then origin/fleet-state, the read
 * order ADR-019 Amendment 5 chose); the prompt comes from
 * `.fleet/<date>/issue_tasks.json` on the protected main checkout.
 *
 * CLI: `FLEET_SESSION_ID=<id> bun scripts/fleet/resolve-task-prompt.ts`
 * prints the prompt on stdout, or nothing (exit 0) when the session is not
 * mapped, so the workflow can fall back to the PR body. Exit 2 means invalid
 * input. Read-only: never writes the working tree, main, or any remote branch
 * (the only git mutation is the fetch into refs/remotes/origin/fleet-state).
 */

import fs from "node:fs";
import path from "node:path";
import { findFleetRepoRoot, isFleetDate } from "./github/fleet-paths.js";
import {
  createGitRunner,
  fetchFleetState,
  readFleetSessions,
  type FleetSessionMapping,
  type GitRunner,
} from "./github/fleet-state.js";

export const SESSION_ID_PATTERN = /^[A-Za-z0-9_-]{1,128}$/;
// Bounds the git reads per lookup; planning dates older than this are not
// expected to have open fleet PRs.
export const MAX_FLEET_DATES_SCANNED = 30;

export interface ResolvedTaskPrompt {
  fleetDate: string;
  taskId: string;
  prompt: string;
  source: string;
  /** Full mapping the session was found in (seeds fleet-state on redispatch, #823). */
  sessions: FleetSessionMapping[];
}

export interface ResolveTaskPromptOptions {
  root: string;
  git?: GitRunner;
  warn?: (message: string) => void;
}

function listPlanningDates(fleetRoot: string): string[] {
  if (!fs.existsSync(fleetRoot)) {
    return [];
  }
  return fs
    .readdirSync(fleetRoot, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && isFleetDate(entry.name))
    .filter((entry) => fs.existsSync(path.join(fleetRoot, entry.name, "issue_tasks.json")))
    .map((entry) => entry.name)
    .sort()
    .reverse()
    .slice(0, MAX_FLEET_DATES_SCANNED);
}

function readTaskPrompt(issueTasksPath: string, taskId: string): string | null {
  const parsed = JSON.parse(fs.readFileSync(issueTasksPath, "utf8")) as {
    tasks?: Array<{ id?: unknown; prompt?: unknown }>;
  };
  const task = Array.isArray(parsed.tasks)
    ? parsed.tasks.find((candidate) => candidate?.id === taskId)
    : undefined;
  return typeof task?.prompt === "string" && task.prompt.length > 0 ? task.prompt : null;
}

/**
 * Scans planning dates newest-first and returns the prompt of the task whose
 * session mapping contains `sessionId`. Dates with a malformed mapping or
 * planning artifact are skipped with a warning. Returns null when no date maps
 * the session.
 */
export function resolveTaskPromptForSession(
  sessionId: string,
  options: ResolveTaskPromptOptions
): ResolvedTaskPrompt | null {
  if (!SESSION_ID_PATTERN.test(sessionId)) {
    throw new Error(`Invalid Jules session ID "${sessionId}".`);
  }
  const warn = options.warn ?? console.warn;
  const fleetRoot = path.join(options.root, ".fleet");
  const dates = listPlanningDates(fleetRoot);
  if (dates.length === 0) {
    return null;
  }
  if (options.git) {
    fetchFleetState(options.git, warn);
  }

  for (const fleetDate of dates) {
    try {
      const mapping = readFleetSessions(fleetDate, {
        git: options.git,
        fetch: false,
        localFleetRoot: fleetRoot,
        warn,
      });
      const entry = mapping?.sessions.find((candidate) => candidate.sessionId === sessionId);
      if (!mapping || !entry) {
        continue;
      }
      const prompt = readTaskPrompt(path.join(fleetRoot, fleetDate, "issue_tasks.json"), entry.taskId);
      if (prompt === null) {
        warn(`Warning: task "${entry.taskId}" mapped from ${mapping.source} has no prompt in ${fleetDate}/issue_tasks.json.`);
        return null;
      }
      return { fleetDate, taskId: entry.taskId, prompt, source: mapping.source, sessions: mapping.sessions };
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      warn(`Warning: skipping fleet date ${fleetDate}: ${detail}`);
    }
  }
  return null;
}

export function main(env: NodeJS.ProcessEnv = process.env): number {
  const sessionId = env.FLEET_SESSION_ID ?? "";
  if (!SESSION_ID_PATTERN.test(sessionId)) {
    console.error("FLEET_SESSION_ID must be a Jules session ID ([A-Za-z0-9_-], max 128 chars).");
    return 2;
  }
  const root = findFleetRepoRoot();
  const resolved = resolveTaskPromptForSession(sessionId, {
    root,
    git: createGitRunner(root),
  });
  if (resolved === null) {
    console.error(`No task prompt mapped for session ${sessionId}; caller should fall back to the PR body.`);
    return 0;
  }
  console.error(
    `Resolved session ${sessionId} -> task "${resolved.taskId}" (${resolved.fleetDate}) via ${resolved.source}.`
  );
  process.stdout.write(resolved.prompt);
  return 0;
}

if (import.meta.main) {
  process.exit(main());
}
