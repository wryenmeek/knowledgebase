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

import { describe, expect, test } from "bun:test";
import fs from "node:fs";
import path from "node:path";
import { CURRENT_REPO_SOURCE } from "./repo-source.ts";

const FLEET_DIR = path.resolve(import.meta.dir, "..");

describe("repo-source", () => {
  test("CURRENT_REPO_SOURCE value is unchanged", () => {
    expect(CURRENT_REPO_SOURCE).toBe("sources/github/wryenmeek/knowledgebase");
  });

  // #811: read-only consumers must not pull archive-stale-sessions.ts (and its
  // Octokit / fleet-dispatch dependencies) just to read the constant.
  test.each(["jules-account-probe.ts", "probe-tracking.ts", "fleet-submit-prs.ts"])(
    "%s does not import archive-stale-sessions",
    (file) => {
      const source = fs.readFileSync(path.join(FLEET_DIR, file), "utf8");
      expect(source).not.toMatch(/from\s+["']\.\/archive-stale-sessions(\.js|\.ts)?["']/);
    },
  );
});
