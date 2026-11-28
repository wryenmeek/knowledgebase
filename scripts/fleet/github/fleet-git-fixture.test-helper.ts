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

// Test-only helper: real git repositories (bare origin + clone) for
// fleet-state persistence/read tests. Not imported by runtime code.

import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import type { GitRunner } from "./fleet-state.ts";

export const TEST_WORKDIR_ROOT = path.resolve(import.meta.dir, "..", ".test-workdirs");

const GIT_TEST_CONFIG = [
  "-c",
  "core.hooksPath=/dev/null",
  "-c",
  "commit.gpgsign=false",
  "-c",
  "user.name=Fleet Test",
  "-c",
  "user.email=fleet-test@example.invalid",
];

/**
 * process.env without inherited repository-redirecting GIT_* variables
 * (GIT_DIR, GIT_INDEX_FILE, GIT_WORK_TREE, ...), so fixtures stay hermetic
 * when the suite runs from inside a git hook or another git process.
 */
function hermeticGitEnv(): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = {};
  for (const [key, value] of Object.entries(process.env)) {
    if (!key.startsWith("GIT_")) env[key] = value;
  }
  return env;
}

export function git(cwd: string, ...args: string[]): string {
  return execFileSync("git", [...GIT_TEST_CONFIG, ...args], {
    cwd,
    encoding: "utf8",
    env: hermeticGitEnv(),
    stdio: ["ignore", "pipe", "pipe"],
  });
}

/** createGitRunner() semantics with signing/hooks disabled, a fixed test identity, and a hermetic env. */
export function testGitRunner(cwd: string): GitRunner {
  return (args, input) =>
    execFileSync("git", [...GIT_TEST_CONFIG, ...args], {
      cwd,
      encoding: "utf8",
      env: hermeticGitEnv(),
      input: input ?? "",
      stdio: ["pipe", "pipe", "pipe"],
    });
}

export interface FleetGitFixture {
  dir: string;
  origin: string;
  repo: string;
  originShow: (spec: string) => string | null;
  /** Commits `files` to origin's fleet-state from an independent clone. */
  advanceFleetState: (files: Record<string, string>) => void;
}

function writeFiles(root: string, files: Record<string, string>): void {
  for (const [relative, content] of Object.entries(files)) {
    const target = path.join(root, relative);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, content);
  }
}

export function withFleetGitFixture(
  name: string,
  options: { main?: Record<string, string>; fleetState?: Record<string, string> | null },
  run: (fixture: FleetGitFixture) => Promise<void> | void
): Promise<void> {
  const dir = path.join(TEST_WORKDIR_ROOT, `${name}-${process.pid}-${Date.now()}`);
  const origin = path.join(dir, "origin.git");
  const repo = path.join(dir, "repo");
  fs.mkdirSync(repo, { recursive: true });
  git(dir, "init", "-q", "--bare", "-b", "main", origin);
  git(repo, "init", "-q", "-b", "main");
  git(repo, "remote", "add", "origin", origin);
  writeFiles(repo, { "README.md": "fixture\n", ...(options.main ?? {}) });
  git(repo, "add", "-A", "-f");
  git(repo, "commit", "-q", "-m", "main");
  git(repo, "push", "-q", "origin", "main");
  if (options.fleetState !== null) {
    git(repo, "checkout", "-q", "--orphan", "fleet-state");
    git(repo, "rm", "-rq", "--cached", ".");
    for (const entry of fs.readdirSync(repo)) {
      if (entry !== ".git") fs.rmSync(path.join(repo, entry), { recursive: true, force: true });
    }
    writeFiles(repo, options.fleetState ?? { ".fleet/.pending_session": "1\nmain\n2026_06_20\n" });
    git(repo, "add", "-A", "-f");
    git(repo, "commit", "-q", "-m", "fleet-state");
    git(repo, "push", "-q", "origin", "fleet-state");
    git(repo, "checkout", "-q", "-f", "main");
    git(repo, "branch", "-q", "-D", "fleet-state");
  }

  const fixture: FleetGitFixture = {
    dir,
    origin,
    repo,
    originShow: (spec) => {
      try {
        return git(dir, "--git-dir", origin, "show", spec);
      } catch {
        return null;
      }
    },
    advanceFleetState: (files) => {
      const other = path.join(dir, `other-${Date.now()}-${Math.random().toString(36).slice(2)}`);
      git(dir, "clone", "-q", "-b", "fleet-state", origin, other);
      writeFiles(other, files);
      git(other, "add", "-A", "-f");
      git(other, "commit", "-q", "-m", "advance");
      git(other, "push", "-q", "origin", "fleet-state");
    },
  };

  const cleanup = () => {
    fs.rmSync(dir, { recursive: true, force: true });
    try {
      fs.rmdirSync(TEST_WORKDIR_ROOT);
    } catch {
      // Another fixture may still be using the shared test workdir root.
    }
  };
  return Promise.resolve()
    .then(() => run(fixture))
    .finally(cleanup);
}
