import { describe, expect, test } from "bun:test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import {
  createGitRunner,
  FLEET_STATE_FETCH_REFSPEC,
  fleetSessionsRelativePath,
  persistFleetSessions,
  readFleetSessions,
  type GitRunner,
} from "./fleet-state.ts";
import {
  git as fixtureGit,
  testGitRunner,
  withFleetGitFixture,
} from "./fleet-git-fixture.test-helper.ts";
import { hermeticEnv } from "../test-helpers/hermetic-env";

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
        execFileSync("git", args, { cwd, env: hermeticEnv(), encoding: "utf8", stdio: "pipe" });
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

describe("persistFleetSessions (#812)", () => {
  const SESSIONS = [{ taskId: "task-one", sessionId: "s-2" }];
  const REL = `.fleet/${DATE}/sessions.json`;
  const quiet = { log: () => {}, warn: () => {}, sleep: async () => {} };

  test("commits the mapping onto fleet-state only, leaving HEAD, index, and main untouched", async () => {
    await withFleetGitFixture("persist-push", {}, async (fx) => {
      const headBefore = fixtureGit(fx.repo, "rev-parse", "HEAD");
      const mainBefore = fx.originShow("main");

      const result = await persistFleetSessions(DATE, SESSIONS, { git: testGitRunner(fx.repo), ...quiet });

      expect(result.status).toBe("pushed");
      expect(result.attempts).toBe(1);
      expect(JSON.parse(fx.originShow(`fleet-state:${REL}`) ?? "null")).toEqual(SESSIONS);
      expect(fx.originShow("fleet-state:.fleet/.pending_session")).toBe("1\nmain\n2026_06_20\n");
      expect(fx.originShow(`main:${REL}`)).toBeNull();
      expect(fx.originShow("main")).toBe(mainBefore);
      expect(fixtureGit(fx.repo, "rev-parse", "HEAD")).toBe(headBefore);
      expect(fixtureGit(fx.repo, "status", "--porcelain")).toBe("");
      expect(fixtureGit(fx.dir, "--git-dir", fx.origin, "log", "-1", "--format=%cn <%ce>", "fleet-state").trim()).toBe(
        "github-actions[bot] <github-actions[bot]@users.noreply.github.com>"
      );
    });
  });

  test("is a no-op when fleet-state already holds the mapping", async () => {
    await withFleetGitFixture("persist-idempotent", {}, async (fx) => {
      const runner = testGitRunner(fx.repo);
      const first = await persistFleetSessions(DATE, SESSIONS, { git: runner, ...quiet });

      const second = await persistFleetSessions(DATE, SESSIONS, { git: runner, ...quiet });

      expect(second.status).toBe("unchanged");
      expect(second.commit).toBe(first.commit);
    });
  });

  test("overwrites a stale mapping for the same date and keeps sibling dates", async () => {
    const other = `.fleet/2026_06_19/sessions.json`;
    await withFleetGitFixture(
      "persist-overwrite",
      { fleetState: { [REL]: "[]", [other]: '[{"taskId":"x","sessionId":"y"}]' } },
      async (fx) => {
        await persistFleetSessions(DATE, SESSIONS, { git: testGitRunner(fx.repo), ...quiet });

        expect(JSON.parse(fx.originShow(`fleet-state:${REL}`) ?? "null")).toEqual(SESSIONS);
        expect(fx.originShow(`fleet-state:${other}`)).toBe('[{"taskId":"x","sessionId":"y"}]');
      }
    );
  });

  test("retries a rejected push from a fresh fetch and preserves concurrent fleet-state writes", async () => {
    await withFleetGitFixture("persist-retry", {}, async (fx) => {
      const base = testGitRunner(fx.repo);
      let raced = false;
      const pushes: string[][] = [];
      const runner: GitRunner = (args, input) => {
        if (args.includes("push")) {
          pushes.push(args);
          if (!raced) {
            raced = true;
            fx.advanceFleetState({ ".fleet/.pending_session": "2\nmain\n2026_06_21\n" });
          }
        }
        return base(args, input);
      };
      const delays: number[] = [];

      const result = await persistFleetSessions(DATE, SESSIONS, {
        git: runner,
        retryDelayMs: 7,
        log: () => {},
        warn: () => {},
        sleep: async (ms) => {
          delays.push(ms);
        },
      });

      expect(result).toMatchObject({ status: "pushed", attempts: 2 });
      expect(delays).toEqual([7]);
      expect(fx.originShow("fleet-state:.fleet/.pending_session")).toBe("2\nmain\n2026_06_21\n");
      expect(JSON.parse(fx.originShow(`fleet-state:${REL}`) ?? "null")).toEqual(SESSIONS);
      for (const args of pushes) {
        const separator = args.indexOf("--");
        expect(separator).toBeGreaterThan(-1);
        expect(args.slice(separator + 1)).toEqual([expect.stringMatching(/^[0-9a-f]{40}:refs\/heads\/fleet-state$/)]);
      }
    });
  });

  test("fails closed after every push attempt is rejected", async () => {
    await withFleetGitFixture("persist-exhausted", {}, async (fx) => {
      const base = testGitRunner(fx.repo);
      const runner: GitRunner = (args, input) => {
        if (args.includes("push")) throw new Error("remote rejected");
        return base(args, input);
      };
      const warnings: string[] = [];

      await expect(
        persistFleetSessions(DATE, SESSIONS, {
          git: runner,
          log: () => {},
          warn: (m) => warnings.push(m),
          sleep: async () => {},
        })
      ).rejects.toThrow("after 3 attempts");
      expect(warnings).toHaveLength(3);
      expect(fx.originShow(`fleet-state:${REL}`)).toBeNull();
    });
  });

  test("fails closed when the fleet-state branch does not exist", async () => {
    await withFleetGitFixture("persist-no-branch", { fleetState: null }, async (fx) => {
      await expect(
        persistFleetSessions(DATE, SESSIONS, { git: testGitRunner(fx.repo), ...quiet })
      ).rejects.toThrow(`Cannot persist ${REL}: fetching origin/fleet-state failed on attempt 1`);
      expect(fx.originShow("fleet-state")).toBeNull();
      expect(fx.originShow(`main:${REL}`)).toBeNull();
    });
  });

  test("merges only the updated taskId into the tip mapping, keeping other entries", async () => {
    const tip = [
      { taskId: "task-one", sessionId: "s-1" },
      { taskId: "task-two", sessionId: "t-1" },
    ];
    await withFleetGitFixture(
      "persist-merge",
      { fleetState: { [REL]: JSON.stringify(tip) } },
      async (fx) => {
        await persistFleetSessions(DATE, SESSIONS, {
          git: testGitRunner(fx.repo),
          seedIfMissing: [{ taskId: "task-three", sessionId: "ignored" }],
          ...quiet,
        });

        expect(JSON.parse(fx.originShow(`fleet-state:${REL}`) ?? "null")).toEqual([
          { taskId: "task-one", sessionId: "s-2" },
          { taskId: "task-two", sessionId: "t-1" },
        ]);
      }
    );
  });

  test("seeds the full mapping when fleet-state has no sessions.json for the date", async () => {
    await withFleetGitFixture("persist-seed", {}, async (fx) => {
      await persistFleetSessions(DATE, SESSIONS, {
        git: testGitRunner(fx.repo),
        seedIfMissing: [
          { taskId: "task-one", sessionId: "s-1" },
          { taskId: "task-two", sessionId: "t-1" },
        ],
        ...quiet,
      });

      expect(JSON.parse(fx.originShow(`fleet-state:${REL}`) ?? "null")).toEqual([
        { taskId: "task-one", sessionId: "s-2" },
        { taskId: "task-two", sessionId: "t-1" },
      ]);
    });
  });

  test("does not clobber a competing writer's sessions.json for the same date between attempts", async () => {
    await withFleetGitFixture(
      "persist-competing",
      { fleetState: { [REL]: '[{"taskId":"task-one","sessionId":"s-1"}]' } },
      async (fx) => {
        const base = testGitRunner(fx.repo);
        let raced = false;
        const runner: GitRunner = (args, input) => {
          if (args.includes("push") && !raced) {
            raced = true;
            fx.advanceFleetState({
              [REL]: JSON.stringify([
                { taskId: "task-one", sessionId: "s-1" },
                { taskId: "task-two", sessionId: "t-9" },
              ]),
            });
          }
          return base(args, input);
        };

        const result = await persistFleetSessions(DATE, SESSIONS, { git: runner, ...quiet });

        expect(result).toMatchObject({ status: "pushed", attempts: 2 });
        expect(JSON.parse(fx.originShow(`fleet-state:${REL}`) ?? "null")).toEqual([
          { taskId: "task-one", sessionId: "s-2" },
          { taskId: "task-two", sessionId: "t-9" },
        ]);
      }
    );
  });

  test("fails closed without pushing again when the fetch fails mid-retry", async () => {
    await withFleetGitFixture("persist-fetch-mid-retry", {}, async (fx) => {
      const base = testGitRunner(fx.repo);
      let fetches = 0;
      let pushes = 0;
      const runner: GitRunner = (args, input) => {
        if (args.includes("fetch") && ++fetches === 2) throw new Error("network down");
        if (args.includes("push")) {
          pushes += 1;
          throw new Error("remote rejected");
        }
        return base(args, input);
      };
      const before = fx.originShow("fleet-state");

      await expect(persistFleetSessions(DATE, SESSIONS, { git: runner, ...quiet })).rejects.toThrow(
        "fetching origin/fleet-state failed on attempt 2 (network down)"
      );
      expect(pushes).toBe(1);
      expect(fx.originShow("fleet-state")).toBe(before);
    });
  });

  test("fails closed on a malformed sessions.json at the fleet-state tip", async () => {
    await withFleetGitFixture("persist-malformed-tip", { fleetState: { [REL]: "{not json" } }, async (fx) => {
      await expect(
        persistFleetSessions(DATE, SESSIONS, { git: testGitRunner(fx.repo), ...quiet })
      ).rejects.toThrow("Malformed fleet session mapping at origin/fleet-state");
      expect(fx.originShow(`fleet-state:${REL}`)).toBe("{not json");
    });
  });

  test("rejects an invalid date or malformed mapping before touching git", async () => {
    const calls: string[][] = [];
    const runner: GitRunner = (args) => {
      calls.push(args);
      return "";
    };

    await expect(persistFleetSessions("2026_06_20/../x", SESSIONS, { git: runner, ...quiet })).rejects.toThrow(
      "Invalid FLEET_PENDING_DATE"
    );
    await expect(
      persistFleetSessions(DATE, [{ taskId: "", sessionId: "s" }], { git: runner, ...quiet })
    ).rejects.toThrow("Malformed fleet session mapping");
    expect(calls).toEqual([]);
  });
});
