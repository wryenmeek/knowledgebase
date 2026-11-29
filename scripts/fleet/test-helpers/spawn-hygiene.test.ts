import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import path from "node:path";

// Static guard (#819): every git/bun spawn in fleet tests must pass an
// explicit `env:` (use hermeticEnv()) and spawn Bun via process.execPath.

const FLEET_ROOT = path.resolve(import.meta.dir, "..");
const SPAWN_CALL = /\b(?:Bun\.spawnSync|Bun\.spawn|spawnSync|spawn|execFileSync|execFile|execSync)\s*\(/g;
const GIT_OR_BUN_TARGET =
  /^\s*(?:\{\s*cmd:\s*\[\s*)?(?:["'`](?:git|bun)["'`]|(?:process\.execPath|BUN_EXECUTABLE)\b)/;
const BARE_BUN = /(?:cmd:\s*\[\s*|\b(?:spawnSync|spawn|execFileSync|execFile)\s*\(\s*)["'`]bun["'`]/;

function callArguments(source: string, openParen: number): string {
  let depth = 0;
  for (let i = openParen; i < source.length; i++) {
    const ch = source[i];
    if (ch === "(") depth++;
    else if (ch === ")" && --depth === 0) return source.slice(openParen + 1, i);
  }
  return source.slice(openParen + 1);
}

function findSpawnViolations(source: string): string[] {
  const violations: string[] = [];
  for (const match of source.matchAll(SPAWN_CALL)) {
    const start = match.index ?? 0;
    const args = callArguments(source, start + match[0].length - 1);
    const line = source.slice(0, start).split("\n").length;
    if (BARE_BUN.test(`${match[0]}${args}`)) {
      violations.push(`line ${line}: spawns "bun" from PATH; use process.execPath`);
    }
    if (GIT_OR_BUN_TARGET.test(args) && !/\benv\s*[:,}]/.test(args)) {
      violations.push(`line ${line}: git/bun spawn without env: (use hermeticEnv())`);
    }
  }
  return violations;
}

describe("fleet test spawn hygiene (#819)", () => {
  test("scanner flags missing env and bare bun, accepts hermetic calls", () => {
    expect(findSpawnViolations(`spawnSync("git", ["status"], { cwd });`)).toHaveLength(1);
    expect(findSpawnViolations(`Bun.spawnSync({ cmd: ["git", "x"], cwd });`)).toHaveLength(1);
    expect(findSpawnViolations(`execFileSync("git", args, { cwd, encoding: "utf8" });`)).toHaveLength(1);
    expect(
      findSpawnViolations(`Bun.spawnSync({ cmd: ["bun", "run", f], env: hermeticEnv() });`)
    ).toHaveLength(1);
    expect(findSpawnViolations(`spawnSync("bun", [f], { cwd, env: hermeticEnv() });`)).toHaveLength(1);
    expect(
      findSpawnViolations(`spawnSync(BUN_EXECUTABLE, [f], { cwd, encoding: "utf8" });`)
    ).toHaveLength(1);
    expect(
      findSpawnViolations(`Bun.spawnSync({ cmd: [process.execPath, "run", f], env: hermeticEnv({ A: "1" }) });`)
    ).toEqual([]);
    expect(findSpawnViolations(`execFileSync("git", args, { cwd, env: hermeticEnv() });`)).toEqual([]);
    expect(findSpawnViolations(`spawnSync("gh", ["pr"], { cwd });`)).toEqual([]);
  });

  test("fleet test files spawn git/bun hermetically", async () => {
    const offenders: string[] = [];
    const glob = new Bun.Glob("**/*.{test,test-helper}.ts");
    for await (const rel of glob.scan({ cwd: FLEET_ROOT })) {
      if (rel.includes("node_modules") || rel === "test-helpers/spawn-hygiene.test.ts") continue;
      const source = readFileSync(path.join(FLEET_ROOT, rel), "utf8");
      for (const violation of findSpawnViolations(source)) offenders.push(`${rel} ${violation}`);
    }
    expect(offenders).toEqual([]);
  });
});
