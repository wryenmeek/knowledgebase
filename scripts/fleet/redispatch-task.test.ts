import { describe, expect, test } from "bun:test";
import fs from "node:fs";
import path from "node:path";
import { main, type JulesRunRequest, type JulesRunner } from "./redispatch-task.ts";
import { testGitRunner, withFleetGitFixture, type FleetGitFixture } from "./github/fleet-git-fixture.test-helper.ts";

const DATE = "2026_06_20";
const SESSIONS_PATH = `.fleet/${DATE}/sessions.json`;
const ISSUE_TASKS = JSON.stringify({
  tasks: [
    { id: "task-one", prompt: "Fix issue #1 from main" },
    { id: "task-two", prompt: "Fix issue #2 from main" },
  ],
});
const BASE_ENV = {
  JULES_REPO: "owner/repo",
  JULES_BASE_BRANCH: "main",
  FLEET_SESSION_ID: "sess-2",
  FLEET_FALLBACK_PROMPT: "PR body prompt",
};
const quiet = () => {};

function recordingRunner(newId = "sess-new"): { runJules: JulesRunner; calls: JulesRunRequest[] } {
  const calls: JulesRunRequest[] = [];
  return {
    calls,
    runJules: async (request) => {
      calls.push(request);
      return { id: newId };
    },
  };
}

function deps(fx: FleetGitFixture, runJules: JulesRunner, logs: string[] = []) {
  return {
    root: fx.repo,
    git: testGitRunner(fx.repo),
    runJules,
    log: (m: string) => logs.push(m),
    warn: (m: string) => logs.push(m),
  };
}

function fleetStateSessions(fx: FleetGitFixture): unknown {
  const raw = fx.originShow(`fleet-state:${SESSIONS_PATH}`);
  return raw === null ? null : JSON.parse(raw);
}

describe("redispatch-task CLI (#823)", () => {
  test("dispatches the main prompt and merges the new session into fleet-state", async () => {
    await withFleetGitFixture(
      "redispatch-mapped",
      {
        main: { [`.fleet/${DATE}/issue_tasks.json`]: ISSUE_TASKS },
        fleetState: {
          [SESSIONS_PATH]: JSON.stringify([
            { taskId: "task-one", sessionId: "sess-1" },
            { taskId: "task-two", sessionId: "sess-2" },
          ]),
        },
      },
      async (fx) => {
        const { runJules, calls } = recordingRunner();
        const mainHead = fx.originShow("main");

        expect(await main(BASE_ENV, deps(fx, runJules))).toBe(0);

        expect(calls).toEqual([
          { prompt: "Fix issue #2 from main", source: { github: "owner/repo", baseBranch: "main" } },
        ]);
        expect(fleetStateSessions(fx)).toEqual([
          { taskId: "task-one", sessionId: "sess-1" },
          { taskId: "task-two", sessionId: "sess-new" },
        ]);
        expect(fx.originShow("main")).toBe(mainHead);
      }
    );
  });

  test("seeds fleet-state with the full local mapping when the date is missing there", async () => {
    await withFleetGitFixture(
      "redispatch-seed",
      { main: { [`.fleet/${DATE}/issue_tasks.json`]: ISSUE_TASKS } },
      async (fx) => {
        fs.writeFileSync(
          path.join(fx.repo, SESSIONS_PATH),
          JSON.stringify([
            { taskId: "task-one", sessionId: "sess-1" },
            { taskId: "task-two", sessionId: "sess-2" },
          ])
        );
        const { runJules } = recordingRunner();

        expect(await main(BASE_ENV, deps(fx, runJules))).toBe(0);

        expect(fleetStateSessions(fx)).toEqual([
          { taskId: "task-one", sessionId: "sess-1" },
          { taskId: "task-two", sessionId: "sess-new" },
        ]);
      }
    );
  });

  test("dispatches the PR body and records nothing when the session is unmapped", async () => {
    await withFleetGitFixture(
      "redispatch-unmapped",
      {
        main: { [`.fleet/${DATE}/issue_tasks.json`]: ISSUE_TASKS },
        fleetState: { [SESSIONS_PATH]: JSON.stringify([{ taskId: "task-one", sessionId: "sess-1" }]) },
      },
      async (fx) => {
        const { runJules, calls } = recordingRunner();
        const tipBefore = fx.originShow("fleet-state");
        const logs: string[] = [];

        expect(await main(BASE_ENV, deps(fx, runJules, logs))).toBe(0);

        expect(calls.map((c) => c.prompt)).toEqual(["PR body prompt"]);
        expect(fx.originShow("fleet-state")).toBe(tipBefore);
        expect(logs.some((m) => m.startsWith("::warning::") && m.includes("sess-new is not recorded"))).toBe(true);
      }
    );
  });

  test("dispatches the PR body when no session id was found", async () => {
    await withFleetGitFixture("redispatch-no-session", {}, async (fx) => {
      const { runJules, calls } = recordingRunner();

      expect(await main({ ...BASE_ENV, FLEET_SESSION_ID: "" }, deps(fx, runJules))).toBe(0);

      expect(calls.map((c) => c.prompt)).toEqual(["PR body prompt"]);
    });
  });

  test("exits 1 after dispatch when the fleet-state persist fails (caller keeps the PR open)", async () => {
    await withFleetGitFixture(
      "redispatch-persist-fails",
      { main: { [`.fleet/${DATE}/issue_tasks.json`]: ISSUE_TASKS }, fleetState: null },
      async (fx) => {
        fs.writeFileSync(
          path.join(fx.repo, SESSIONS_PATH),
          JSON.stringify([{ taskId: "task-two", sessionId: "sess-2" }])
        );
        const { runJules, calls } = recordingRunner();
        const logs: string[] = [];

        expect(await main(BASE_ENV, deps(fx, runJules, logs))).toBe(1);

        expect(calls).toHaveLength(1);
        expect(fx.originShow(`fleet-state:${SESSIONS_PATH}`)).toBeNull();
        expect(logs.some((m) => m.startsWith("::error::") && m.includes("sess-new"))).toBe(true);
      }
    );
  });

  test("exits 1 without persisting when jules.run fails or returns an unsafe id", async () => {
    await withFleetGitFixture(
      "redispatch-run-fails",
      {
        main: { [`.fleet/${DATE}/issue_tasks.json`]: ISSUE_TASKS },
        fleetState: { [SESSIONS_PATH]: JSON.stringify([{ taskId: "task-two", sessionId: "sess-2" }]) },
      },
      async (fx) => {
        const tipBefore = fx.originShow("fleet-state");
        const failing: JulesRunner = async () => {
          throw new Error("quota");
        };

        expect(await main(BASE_ENV, deps(fx, failing))).toBe(1);
        expect(await main(BASE_ENV, deps(fx, recordingRunner("../evil").runJules))).toBe(1);

        expect(fx.originShow("fleet-state")).toBe(tipBefore);
      }
    );
  });

  test("exits 2 on invalid input without dispatching", async () => {
    const { runJules, calls } = recordingRunner();
    const noGit = { root: ".", git: () => { throw new Error("git must not run"); }, runJules, log: quiet, warn: quiet };

    expect(await main({ ...BASE_ENV, JULES_REPO: "owner" }, noGit)).toBe(2);
    expect(await main({ ...BASE_ENV, JULES_BASE_BRANCH: "--upload-pack=x" }, noGit)).toBe(2);
    expect(await main({ ...BASE_ENV, JULES_BASE_BRANCH: "" }, noGit)).toBe(2);
    expect(
      await main({ ...BASE_ENV, FLEET_SESSION_ID: "", FLEET_FALLBACK_PROMPT: " " }, noGit)
    ).toBe(2);
    expect(calls).toHaveLength(0);
  });
});
