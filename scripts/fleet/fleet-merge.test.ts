import { afterEach, describe, expect, test } from "bun:test";
import {
  clearIssueProgressLabelsAfterMerge,
  loadRedispatchSessions,
  persistRedispatchSessions,
  restoreIssueForRedispatch,
} from "./fleet-merge.ts";
import fs from "node:fs";
import path from "node:path";
import { testGitRunner, withFleetGitFixture } from "./github/fleet-git-fixture.test-helper.ts";
import { PreflightFailureError } from "./github/mutation-diagnostics.ts";

const originalFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = originalFetch;
});

describe("fleet-merge issue label lifecycle", () => {
  test("successful merge clears in-progress and awaiting-feedback labels", async () => {
    const calls: string[] = [];
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      calls.push(String(input));
      return new Response("", { status: 200 });
    }) as typeof fetch;

    await clearIssueProgressLabelsAfterMerge(
      "https://api.github.test/repos/wryenmeek/knowledgebase",
      { Authorization: "******" },
      350
    );

    expect(calls).toEqual([
      "https://api.github.test/repos/wryenmeek/knowledgebase/issues/350/labels/in-progress",
      "https://api.github.test/repos/wryenmeek/knowledgebase/issues/350/labels/awaiting-feedback",
    ]);
  });

  test("merge-conflict redispatch only removes progress labels and restores ready-for-agent", async () => {
    const calls: string[] = [];
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      calls.push(String(input));
      return new Response("", { status: 200 });
    }) as typeof fetch;

    await restoreIssueForRedispatch(
      "https://api.github.test/repos/wryenmeek/knowledgebase",
      { Authorization: "******" },
      350
    );

    expect(calls).toEqual([
      "https://api.github.test/repos/wryenmeek/knowledgebase/issues/350/labels/in-progress",
      "https://api.github.test/repos/wryenmeek/knowledgebase/issues/350/labels/awaiting-feedback",
      "https://api.github.test/repos/wryenmeek/knowledgebase/issues/350/labels",
    ]);
  });

  test("clearing progress labels removes awaiting-feedback", async () => {
    const calls: string[] = [];
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      calls.push(String(input));
      return new Response("", { status: 200 });
    }) as typeof fetch;

    await clearIssueProgressLabelsAfterMerge(
      "https://api.github.test/repos/wryenmeek/knowledgebase",
      { Authorization: "******" },
      351
    );

    expect(calls).toContain(
      "https://api.github.test/repos/wryenmeek/knowledgebase/issues/351/labels/awaiting-feedback"
    );
  });
});

describe("loadRedispatchSessions (#375)", () => {
  const missingGit = (args: string[]): string => {
    if (args[0] === "fetch") return "";
    throw new Error("missing");
  };

  test("fails closed with a preflight error when the reader returns null", () => {
    let caught: unknown;
    try {
      loadRedispatchSessions("2026_06_20", { git: missingGit });
    } catch (error) {
      caught = error;
    }
    expect(caught).toBeInstanceOf(PreflightFailureError);
    const envelope = (caught as PreflightFailureError).envelope;
    expect(envelope.operation).toBe("fleet-merge:redispatch");
    expect(envelope.classification).toBe("preflight");
    expect(envelope.failures).toEqual([
      "Session mapping .fleet/2026_06_20/sessions.json not found in the local checkout or on origin/fleet-state.",
    ]);
  });

  test("returns the fleet-state mapping when present", () => {
    const git = (args: string[]): string => {
      if (args[0] === "fetch" || args[0] === "cat-file") return "";
      return JSON.stringify([{ taskId: "t", sessionId: "s" }]);
    };
    expect(loadRedispatchSessions("2026_06_20", { git })).toEqual([{ taskId: "t", sessionId: "s" }]);
  });
});

describe("persistRedispatchSessions (#812)", () => {
  const DATE = "2026_06_20";
  const SESSIONS = [{ taskId: "task-one", sessionId: "s-new" }];
  const quiet = { log: () => {}, warn: () => {}, sleep: async () => {} };

  test("writes the local copy and pushes the mapping to fleet-state, not main", async () => {
    await withFleetGitFixture("redispatch-persist", {}, async (fx) => {
      const fleetDir = path.join(fx.repo, ".fleet", DATE);
      fs.mkdirSync(fleetDir, { recursive: true });

      const result = await persistRedispatchSessions(DATE, fleetDir, SESSIONS, "task-one", {
        git: testGitRunner(fx.repo),
        ...quiet,
      });

      expect(result.status).toBe("pushed");
      expect(JSON.parse(fs.readFileSync(path.join(fleetDir, "sessions.json"), "utf8"))).toEqual(SESSIONS);
      expect(JSON.parse(fx.originShow(`fleet-state:.fleet/${DATE}/sessions.json`) ?? "null")).toEqual(SESSIONS);
      expect(fx.originShow(`main:.fleet/${DATE}/sessions.json`)).toBeNull();
    });
  });

  test("fails closed when the push is rejected but keeps the local copy for reruns", async () => {
    await withFleetGitFixture("redispatch-persist-fail", {}, async (fx) => {
      const fleetDir = path.join(fx.repo, ".fleet", DATE);
      fs.mkdirSync(fleetDir, { recursive: true });
      const base = testGitRunner(fx.repo);

      await expect(
        persistRedispatchSessions(DATE, fleetDir, SESSIONS, "task-one", {
          git: (args, input) => {
            if (args.includes("push")) throw new Error("remote rejected");
            return base(args, input);
          },
          ...quiet,
        })
      ).rejects.toThrow("after 3 attempts");
      expect(JSON.parse(fs.readFileSync(path.join(fleetDir, "sessions.json"), "utf8"))).toEqual(SESSIONS);
      expect(fx.originShow(`fleet-state:.fleet/${DATE}/sessions.json`)).toBeNull();
    });
  });

  test("validates the mapping before writing the local copy or touching git", async () => {
    await withFleetGitFixture("redispatch-persist-invalid", {}, async (fx) => {
      const fleetDir = path.join(fx.repo, ".fleet", DATE);
      fs.mkdirSync(fleetDir, { recursive: true });
      const calls: string[][] = [];
      const git = (args: string[]) => {
        calls.push(args);
        return "";
      };

      await expect(
        persistRedispatchSessions(DATE, fleetDir, [{ taskId: "task-one", sessionId: "" }], "task-one", {
          git,
          ...quiet,
        })
      ).rejects.toThrow("Malformed fleet session mapping");
      await expect(
        persistRedispatchSessions(DATE, fleetDir, SESSIONS, "task-missing", { git, ...quiet })
      ).rejects.toThrow('exactly one entry for task "task-missing"');
      await expect(
        persistRedispatchSessions("../2026_06_20", fleetDir, SESSIONS, "task-one", { git, ...quiet })
      ).rejects.toThrow("Invalid FLEET_PENDING_DATE");
      expect(fs.existsSync(path.join(fleetDir, "sessions.json"))).toBe(false);
      expect(calls).toEqual([]);
    });
  });

  test("merges only the redispatched task onto fleet-state, keeping concurrent entries", async () => {
    const REL = `.fleet/${DATE}/sessions.json`;
    await withFleetGitFixture(
      "redispatch-persist-merge",
      {
        fleetState: {
          [REL]: JSON.stringify([
            { taskId: "task-one", sessionId: "s-old" },
            { taskId: "task-two", sessionId: "t-concurrent" },
          ]),
        },
      },
      async (fx) => {
        const fleetDir = path.join(fx.repo, ".fleet", DATE);
        fs.mkdirSync(fleetDir, { recursive: true });
        const local = [
          { taskId: "task-one", sessionId: "s-new" },
          { taskId: "task-two", sessionId: "t-stale" },
        ];

        await persistRedispatchSessions(DATE, fleetDir, local, "task-one", {
          git: testGitRunner(fx.repo),
          ...quiet,
        });

        expect(JSON.parse(fx.originShow(`fleet-state:${REL}`) ?? "null")).toEqual([
          { taskId: "task-one", sessionId: "s-new" },
          { taskId: "task-two", sessionId: "t-concurrent" },
        ]);
      }
    );
  });
});
