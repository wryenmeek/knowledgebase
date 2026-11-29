import { describe, expect, test } from "bun:test";
import fs from "node:fs";
import path from "node:path";
import { main, type JulesRunRequest, type JulesRunner, type RedispatchDeps } from "./redispatch-task.ts";
import type { GitRunner } from "./github/fleet-state.ts";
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

function deps(
  fx: FleetGitFixture,
  runJules: JulesRunner,
  logs: string[] = [],
  git: GitRunner = testGitRunner(fx.repo)
): Partial<RedispatchDeps> {
  return {
    root: fx.repo,
    git,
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

  test("exits 1 after dispatch when every fleet-state push is rejected (caller keeps the PR open)", async () => {
    await withFleetGitFixture(
      "redispatch-persist-fails",
      {
        main: { [`.fleet/${DATE}/issue_tasks.json`]: ISSUE_TASKS },
        fleetState: { [SESSIONS_PATH]: JSON.stringify([{ taskId: "task-two", sessionId: "sess-2" }]) },
      },
      async (fx) => {
        const real = testGitRunner(fx.repo);
        let pushes = 0;
        const rejectPush: GitRunner = (args, input) => {
          if (args[0] === "push") {
            pushes += 1;
            throw new Error("! [rejected] (fetch first)");
          }
          return real(args, input);
        };
        const { runJules, calls } = recordingRunner();
        const logs: string[] = [];
        const tipBefore = fx.originShow("fleet-state");
        const mainHead = fx.originShow("main");

        const exit = await main(BASE_ENV, {
          ...deps(fx, runJules, logs, rejectPush),
          persistOptions: { maxAttempts: 2, retryDelayMs: 0 },
        });

        expect(exit).toBe(1);
        expect(calls).toHaveLength(1);
        expect(pushes).toBe(2);
        expect(fx.originShow("fleet-state")).toBe(tipBefore);
        expect(fx.originShow("main")).toBe(mainHead);
        const error = logs.find((m) => m.startsWith("::error::"));
        expect(error).toBeDefined();
        for (const part of ["sess-new", DATE, '"task-two"', "archive session sess-new", "record {\"taskId\": \"task-two\", \"sessionId\": \"sess-new\"}"]) {
          expect(error).toContain(part);
        }
      }
    );
  });

  test("exits 1 before dispatch when fleet-state cannot be fetched", async () => {
    await withFleetGitFixture(
      "redispatch-fetch-fails",
      { main: { [`.fleet/${DATE}/issue_tasks.json`]: ISSUE_TASKS }, fleetState: null },
      async (fx) => {
        const { runJules, calls } = recordingRunner();
        const logs: string[] = [];

        expect(await main(BASE_ENV, deps(fx, runJules, logs))).toBe(1);

        expect(calls).toHaveLength(0);
        expect(logs.some((m) => m.startsWith("::error::") && m.includes("could not fetch origin/fleet-state"))).toBe(true);
      }
    );
  });

  test("exits 1 before dispatch when a fleet-state sessions.json is malformed", async () => {
    await withFleetGitFixture(
      "redispatch-malformed-sessions",
      {
        main: { [`.fleet/${DATE}/issue_tasks.json`]: ISSUE_TASKS },
        fleetState: { [SESSIONS_PATH]: "{not json" },
      },
      async (fx) => {
        const { runJules, calls } = recordingRunner();
        const tipBefore = fx.originShow("fleet-state");
        const logs: string[] = [];

        expect(await main(BASE_ENV, deps(fx, runJules, logs))).toBe(1);

        expect(calls).toHaveLength(0);
        expect(fx.originShow("fleet-state")).toBe(tipBefore);
        expect(logs.some((m) => m.startsWith("::error::") && m.includes("Malformed fleet session mapping"))).toBe(true);
      }
    );
  });

  test("exits 1 before dispatch when the mapped date's issue_tasks.json is malformed", async () => {
    await withFleetGitFixture(
      "redispatch-malformed-tasks",
      {
        main: { [`.fleet/${DATE}/issue_tasks.json`]: "{broken" },
        fleetState: { [SESSIONS_PATH]: JSON.stringify([{ taskId: "task-two", sessionId: "sess-2" }]) },
      },
      async (fx) => {
        const { runJules, calls } = recordingRunner();
        const logs: string[] = [];

        expect(await main(BASE_ENV, deps(fx, runJules, logs))).toBe(1);

        expect(calls).toHaveLength(0);
        expect(logs.some((m) => m.startsWith("::error::") && m.includes(`fleet date ${DATE}`))).toBe(true);
      }
    );
  });

  test("dispatches the PR body without persisting when the mapped task has no prompt", async () => {
    await withFleetGitFixture(
      "redispatch-no-prompt",
      {
        main: { [`.fleet/${DATE}/issue_tasks.json`]: JSON.stringify({ tasks: [{ id: "task-two" }] }) },
        fleetState: { [SESSIONS_PATH]: JSON.stringify([{ taskId: "task-two", sessionId: "sess-2" }]) },
      },
      async (fx) => {
        const { runJules, calls } = recordingRunner();
        const tipBefore = fx.originShow("fleet-state");
        const logs: string[] = [];

        expect(await main(BASE_ENV, deps(fx, runJules, logs))).toBe(0);

        expect(calls.map((c) => c.prompt)).toEqual(["PR body prompt"]);
        expect(fx.originShow("fleet-state")).toBe(tipBefore);
        expect(logs.some((m) => m.startsWith("::warning::") && m.includes('"task-two"') && m.includes("no prompt"))).toBe(true);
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

  test("dispatches the PR body for a malformed session id without consulting fleet-state", async () => {
    const { runJules, calls } = recordingRunner();
    const gitCalls: string[][] = [];
    const recordingGit: GitRunner = (args) => {
      gitCalls.push(args);
      throw new Error("git must not run");
    };

    const exit = await main(
      { ...BASE_ENV, FLEET_SESSION_ID: "abc;rm" },
      { root: ".", git: recordingGit, runJules, log: quiet, warn: quiet }
    );

    expect(exit).toBe(0);
    expect(calls.map((c) => c.prompt)).toEqual(["PR body prompt"]);
    expect(gitCalls).toHaveLength(0);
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
