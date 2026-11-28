import { describe, expect, test } from "bun:test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import {
  createGitRunner,
  FLEET_STATE_FETCH_REFSPEC,
  fleetSessionsRelativePath,
  readFleetSessions,
  type GitRunner,
} from "./fleet-state.ts";

const TEST_WORKDIR_ROOT = path.resolve(import.meta.dir, "..", ".test-workdirs");
const DATE = "2026_06_20";
const OBJECT = `refs/remotes/origin/fleet-state:.fleet/${DATE}/sessions.json`;

function fakeGit(files: Record<string, string>, options: { fetchFails?: boolean } = {}) {
  const calls: string[][] = [];
  const git: GitRunner = (args) => {
    calls.push(args);
    if (args[0] === "fetch") {
      if (options.fetchFails) throw new Error("fetch failed");
      return "";
    }
    const object = args[args.length - 1];
    if (!(object in files)) throw new Error(`missing ${object}`);
    return args[0] === "show" ? files[object] : "";
  };
  return { git, calls };
}

function withTempDir(name: string, run: (dir: string) => void): void {
  const dir = path.join(TEST_WORKDIR_ROOT, `${name}-${process.pid}-${Date.now()}`);
  fs.mkdirSync(dir, { recursive: true });
  try {
    run(dir);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
    try {
      fs.rmdirSync(TEST_WORKDIR_ROOT);
    } catch {
      // Another fixture may still be using the shared test workdir root.
    }
  }
}

describe("readFleetSessions", () => {
  test("reads the mapping from origin/fleet-state after fetching it", () => {
    const { git, calls } = fakeGit({
      [OBJECT]: JSON.stringify([{ taskId: "task-one", sessionId: "s-1" }]),
    });

    const result = readFleetSessions(DATE, { git });

    expect(result).toEqual({
      sessions: [{ taskId: "task-one", sessionId: "s-1" }],
      source: `origin/fleet-state:.fleet/${DATE}/sessions.json`,
    });
    expect(calls[0]).toEqual(["fetch", "--quiet", "--no-tags", "origin", FLEET_STATE_FETCH_REFSPEC]);
  });

  test("returns null when the mapping is missing everywhere", () => {
    const { git } = fakeGit({});
    expect(readFleetSessions(DATE, { git })).toBeNull();
  });

  test("warns and returns null when fleet-state cannot be fetched and no local copy exists", () => {
    const { git } = fakeGit({}, { fetchFails: true });
    const warnings: string[] = [];
    expect(readFleetSessions(DATE, { git, warn: (m) => warnings.push(m) })).toBeNull();
    expect(warnings).toHaveLength(1);
    expect(warnings[0]).toContain("could not fetch origin/fleet-state (fetch failed)");
  });

  test("falls back to fleet-state when no local copy exists", () => {
    withTempDir("fleet-state-nolocal", (fleetRoot) => {
      const { git, calls } = fakeGit({ [OBJECT]: JSON.stringify([{ taskId: "t", sessionId: "remote" }]) });

      const result = readFleetSessions(DATE, { git, localFleetRoot: fleetRoot });

      expect(result?.sessions).toEqual([{ taskId: "t", sessionId: "remote" }]);
      expect(calls[0][0]).toBe("fetch");
    });
  });

  test("prefers the local copy over fleet-state without touching git (redispatch write-back)", () => {
    withTempDir("fleet-state-local", (fleetRoot) => {
      fs.mkdirSync(path.join(fleetRoot, DATE));
      fs.writeFileSync(
        path.join(fleetRoot, DATE, "sessions.json"),
        JSON.stringify([{ taskId: "t", sessionId: "redispatched" }])
      );
      const { git, calls } = fakeGit({ [OBJECT]: JSON.stringify([{ taskId: "t", sessionId: "stale" }]) });

      const result = readFleetSessions(DATE, { git, localFleetRoot: fleetRoot });

      expect(result?.sessions).toEqual([{ taskId: "t", sessionId: "redispatched" }]);
      expect(result?.source).toBe(path.join(fleetRoot, DATE, "sessions.json"));
      expect(calls).toEqual([]);
    });
  });

  test("throws on a malformed local copy instead of silently using fleet-state", () => {
    withTempDir("fleet-state-badlocal", (fleetRoot) => {
      fs.mkdirSync(path.join(fleetRoot, DATE));
      fs.writeFileSync(path.join(fleetRoot, DATE, "sessions.json"), JSON.stringify([{ taskId: 1 }]));
      const { git } = fakeGit({ [OBJECT]: JSON.stringify([{ taskId: "t", sessionId: "s" }]) });

      expect(() => readFleetSessions(DATE, { git, localFleetRoot: fleetRoot })).toThrow(
        /Malformed fleet session mapping at .*sessions\.json: entry 0/
      );
    });
  });

  test.each([
    ["invalid JSON", "{not json"],
    ["non-array payload", JSON.stringify({ taskId: "t", sessionId: "s" })],
    ["entry without sessionId", JSON.stringify([{ taskId: "t" }])],
    ["non-string taskId", JSON.stringify([{ taskId: 7, sessionId: "s" }])],
    ["numeric taskId without sessionId", JSON.stringify([{ taskId: 1 }])],
  ])("throws on malformed mapping (%s)", (_label, raw) => {
    const { git } = fakeGit({ [OBJECT]: raw });
    expect(() => readFleetSessions(DATE, { git })).toThrow(/Malformed fleet session mapping/);
  });

  test.each(["2026-06-20", "../2026_06_20", "2026_06_20/../x", "2026_06_20\n", ""])(
    "rejects invalid date %p before touching git",
    (badDate) => {
      const { git, calls } = fakeGit({});
      expect(() => readFleetSessions(badDate, { git })).toThrow(/expected YYYY_MM_DD/);
      expect(calls).toEqual([]);
      expect(() => fleetSessionsRelativePath(badDate)).toThrow(/expected YYYY_MM_DD/);
    }
  );

  test("reads through a real git remote whose fetch refspec is narrowed to main", () => {
    withTempDir("fleet-state-git", (dir) => {
      const sh = (cwd: string, ...args: string[]) =>
        execFileSync("git", args, { cwd, encoding: "utf8", stdio: "pipe" });
      const env = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"];
      const origin = path.join(dir, "origin.git");
      const seed = path.join(dir, "seed");
      const clone = path.join(dir, "clone");
      sh(dir, "init", "-q", "--bare", "-b", "main", origin);
      sh(dir, "init", "-q", "-b", "main", seed);
      sh(seed, ...env, "commit", "-q", "--allow-empty", "-m", "main");
      sh(seed, "push", "-q", origin, "main");
      sh(seed, "checkout", "-q", "-b", "fleet-state");
      fs.mkdirSync(path.join(seed, ".fleet", DATE), { recursive: true });
      fs.writeFileSync(
        path.join(seed, ".fleet", DATE, "sessions.json"),
        JSON.stringify([{ taskId: "task-one", sessionId: "s-1" }])
      );
      sh(seed, "add", ".fleet");
      sh(seed, ...env, "commit", "-q", "-m", "state");
      sh(seed, "push", "-q", origin, "fleet-state");
      sh(dir, "clone", "-q", "--single-branch", "-b", "main", origin, clone);

      const result = readFleetSessions(DATE, { git: createGitRunner(clone) });

      expect(result?.sessions).toEqual([{ taskId: "task-one", sessionId: "s-1" }]);
      expect(readFleetSessions("2026_01_01", { git: createGitRunner(clone) })).toBeNull();
    });
  });
});
