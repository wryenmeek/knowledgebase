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

const FLEET_DIR = path.resolve(import.meta.dir, "..");

// Static `import`/`export ... from`, side-effect `import "x"`, and dynamic `import("x")`.
const SPECIFIER_PATTERN =
  /(?:\bfrom\s*|\bimport\s*\(\s*|\bimport\s+)["']([^"']+)["']/g;

function readFleetFile(relPath: string): string {
  return fs.readFileSync(path.join(FLEET_DIR, relPath), "utf8");
}

function importSpecifiers(source: string): string[] {
  return [...source.matchAll(SPECIFIER_PATTERN)].map((m) => m[1]);
}

/** Resolves a relative specifier to an on-disk .ts file (fleet uses `.js` specifiers for `.ts` sources). */
function resolveLocal(fromFile: string, specifier: string): string {
  const base = path.resolve(path.dirname(fromFile), specifier);
  for (const candidate of [base, base.replace(/\.js$/, ".ts"), `${base}.ts`]) {
    if (candidate.endsWith(".ts") && fs.existsSync(candidate)) return candidate;
  }
  throw new Error(`cannot resolve ${specifier} from ${fromFile}`);
}

/** Every local file and external package specifier reachable from `entry` (relative imports only are followed). */
function transitiveImports(entry: string): { files: Set<string>; packages: Set<string> } {
  const files = new Set<string>();
  const packages = new Set<string>();
  const queue = [path.join(FLEET_DIR, entry)];
  while (queue.length > 0) {
    const file = queue.pop()!;
    if (files.has(file)) continue;
    files.add(file);
    for (const spec of importSpecifiers(fs.readFileSync(file, "utf8"))) {
      if (spec.startsWith(".")) queue.push(resolveLocal(file, spec));
      else packages.add(spec);
    }
  }
  return { files, packages };
}

describe("repo-source", () => {
  test("repo-source.ts has no imports", () => {
    expect(importSpecifiers(readFleetFile("github/repo-source.ts"))).toEqual([]);
  });

  test("archive-stale-sessions.ts no longer exports CURRENT_REPO_SOURCE", () => {
    const source = readFleetFile("archive-stale-sessions.ts");
    expect(source).not.toMatch(/export\s+(const\s+CURRENT_REPO_SOURCE\b|\{[^}]*\bCURRENT_REPO_SOURCE\b[^}]*\})/);
  });

  test("specifier scan catches static, side-effect, and dynamic imports", () => {
    const sample = [
      'import { a } from "./a.js";',
      'import "./b.js";',
      'export { c } from "./c.js";',
      'const d = await import("./d.js");',
    ].join("\n");
    expect(importSpecifiers(sample)).toEqual(["./a.js", "./b.js", "./c.js", "./d.js"]);
  });

  // #811: read-only consumers must not pull archive-stale-sessions.ts (and its
  // Octokit / fleet-state dependencies) just to read the constant.
  test.each(["jules-account-probe.ts", "probe-tracking.ts"])(
    "%s does not transitively import archive-stale-sessions or octokit",
    (entry) => {
      const { files, packages } = transitiveImports(entry);
      const names = [...files].map((f) => path.relative(FLEET_DIR, f));
      expect(names).toContain("github/repo-source.ts");
      expect(names).not.toContain("archive-stale-sessions.ts");
      expect([...packages].filter((p) => /octokit/i.test(p))).toEqual([]);
    },
  );

  test("fleet-submit-prs.ts does not import archive-stale-sessions", () => {
    const specs = importSpecifiers(readFleetFile("fleet-submit-prs.ts"));
    expect(specs.filter((s) => /archive-stale-sessions/.test(s))).toEqual([]);
  });
});
