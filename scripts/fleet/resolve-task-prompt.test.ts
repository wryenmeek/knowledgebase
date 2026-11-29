import { describe, expect, test } from "bun:test";
import fs from "node:fs";
import path from "node:path";
import { MAX_FLEET_DATES_SCANNED, main, resolveTaskPromptForSession } from "./resolve-task-prompt.ts";
import { testGitRunner, withFleetGitFixture } from "./github/fleet-git-fixture.test-helper.ts";
import type { GitRunner } from "./github/fleet-state.ts";

const DATE = "2026_06_20";
const ISSUE_TASKS = JSON.stringify({
  tasks: [
    { id: "task-one", prompt: "Fix issue #1 from main" },
    { id: "task-two", prompt: "Fix issue #2 from main" },
  ],
});
const quiet = () => {};

describe("resolveTaskPromptForSession (#812)", () => {
  test("resolves the mapping from origin/fleet-state and the prompt from main's issue_tasks.json", async () => {
    await withFleetGitFixture(
      "resolve-fleet-state",
      {
        main: { [`.fleet/${DATE}/issue_tasks.json`]: ISSUE_TASKS },
        fleetState: {
          [`.fleet/${DATE}/sessions.json`]: JSON.stringify([{ taskId: "task-two", sessionId: "sess-2" }]),
        },
      },
      (fx) => {
        const resolved = resolveTaskPromptForSession("sess-2", {
          root: fx.repo,
          git: testGitRunner(fx.repo),
          warn: quiet,
        });

        expect(resolved).toEqual({
          fleetDate: DATE,
          taskId: "task-two",
          prompt: "Fix issue #2 from main",
          source: `origin/fleet-state:.fleet/${DATE}/sessions.json`,
          sessions: [{ taskId: "task-two", sessionId: "sess-2" }],
        });
      }
    );
  });

  test("prefers the local mapping over fleet-state (shared reader order)", async () => {
    await withFleetGitFixture(
      "resolve-local-first",
      {
        main: { [`.fleet/${DATE}/issue_tasks.json`]: ISSUE_TASKS },
        fleetState: {
          [`.fleet/${DATE}/sessions.json`]: JSON.stringify([{ taskId: "task-two", sessionId: "sess-x" }]),
        },
      },
      (fx) => {
        fs.writeFileSync(
          path.join(fx.repo, ".fleet", DATE, "sessions.json"),
          JSON.stringify([{ taskId: "task-one", sessionId: "sess-x" }])
        );

        const resolved = resolveTaskPromptForSession("sess-x", {
          root: fx.repo,
          git: testGitRunner(fx.repo),
          warn: quiet,
        });

        expect(resolved?.taskId).toBe("task-one");
        expect(resolved?.prompt).toBe("Fix issue #1 from main");
      }
    );
  });

  test("returns null for an unmapped session so the caller falls back to the PR body", async () => {
    await withFleetGitFixture(
      "resolve-unmapped",
      {
        main: { [`.fleet/${DATE}/issue_tasks.json`]: ISSUE_TASKS },
        fleetState: {
          [`.fleet/${DATE}/sessions.json`]: JSON.stringify([{ taskId: "task-one", sessionId: "sess-1" }]),
        },
      },
      (fx) => {
        expect(
          resolveTaskPromptForSession("sess-missing", { root: fx.repo, git: testGitRunner(fx.repo), warn: quiet })
        ).toBeNull();
      }
    );
  });

  test("never takes the prompt from fleet-state, even when it carries issue_tasks.json", async () => {
    await withFleetGitFixture(
      "resolve-untrusted-prompt",
      {
        fleetState: {
          [`.fleet/${DATE}/sessions.json`]: JSON.stringify([{ taskId: "task-one", sessionId: "sess-1" }]),
          [`.fleet/${DATE}/issue_tasks.json`]: JSON.stringify({ tasks: [{ id: "task-one", prompt: "injected" }] }),
        },
      },
      (fx) => {
        expect(
          resolveTaskPromptForSession("sess-1", { root: fx.repo, git: testGitRunner(fx.repo), warn: quiet })
        ).toBeNull();
      }
    );
  });

  test("skips a date whose mapping is malformed and keeps scanning older dates", () => {
    const root = path.resolve(import.meta.dir, ".test-workdirs", `resolve-malformed-${process.pid}-${Date.now()}`);
    try {
      for (const date of ["2026_06_21", DATE]) {
        fs.mkdirSync(path.join(root, ".fleet", date), { recursive: true });
        fs.writeFileSync(path.join(root, ".fleet", date, "issue_tasks.json"), ISSUE_TASKS);
      }
      fs.writeFileSync(path.join(root, ".fleet", "2026_06_21", "sessions.json"), "{not json");
      fs.writeFileSync(
        path.join(root, ".fleet", DATE, "sessions.json"),
        JSON.stringify([{ taskId: "task-one", sessionId: "sess-1" }])
      );
      const warnings: string[] = [];

      const resolved = resolveTaskPromptForSession("sess-1", { root, warn: (m) => warnings.push(m) });

      expect(resolved?.fleetDate).toBe(DATE);
      expect(warnings.some((w) => w.includes("skipping fleet date 2026_06_21"))).toBe(true);
    } finally {
      fs.rmSync(root, { recursive: true, force: true });
    }
  });

  test(`ignores a mapping only present on the ${MAX_FLEET_DATES_SCANNED + 1}st-newest planning date`, () => {
    const root = path.resolve(import.meta.dir, ".test-workdirs", `resolve-cap-${process.pid}-${Date.now()}`);
    try {
      const dates: string[] = [];
      for (let day = 1; day <= MAX_FLEET_DATES_SCANNED + 1; day += 1) {
        const month = day > 28 ? "08" : "07";
        const dd = String(day > 28 ? day - 28 : day).padStart(2, "0");
        dates.push(`2026_${month}_${dd}`);
      }
      for (const date of dates) {
        fs.mkdirSync(path.join(root, ".fleet", date), { recursive: true });
        fs.writeFileSync(path.join(root, ".fleet", date, "issue_tasks.json"), ISSUE_TASKS);
      }
      const mapping = (sessionId: string) => JSON.stringify([{ taskId: "task-one", sessionId }]);
      // dates[0] is the oldest (31st newest); dates[1] is the 30th newest.
      fs.writeFileSync(path.join(root, ".fleet", dates[0], "sessions.json"), mapping("sess-oldest"));
      fs.writeFileSync(path.join(root, ".fleet", dates[1], "sessions.json"), mapping("sess-30th"));
      let fetches = 0;
      const git: GitRunner = (args) => {
        if (args[0] === "fetch") {
          fetches += 1;
          return "";
        }
        throw new Error("missing");
      };

      expect(resolveTaskPromptForSession("sess-oldest", { root, git, warn: quiet })).toBeNull();
      expect(resolveTaskPromptForSession("sess-30th", { root, git, warn: quiet })?.fleetDate).toBe(dates[1]);
      expect(fetches).toBe(2);
    } finally {
      fs.rmSync(root, { recursive: true, force: true });
    }
  });

  test("returns null with a warning when origin/fleet-state is missing and no local mapping exists", async () => {
    await withFleetGitFixture(
      "resolve-no-fleet-state",
      { main: { [`.fleet/${DATE}/issue_tasks.json`]: ISSUE_TASKS }, fleetState: null },
      (fx) => {
        const warnings: string[] = [];

        const resolved = resolveTaskPromptForSession("sess-1", {
          root: fx.repo,
          git: testGitRunner(fx.repo),
          warn: (m) => warnings.push(m),
        });

        expect(resolved).toBeNull();
        expect(warnings).toEqual([expect.stringContaining("could not fetch origin/fleet-state")]);
      }
    );
  });

  test("skips a malformed sessions.json on fleet-state with a warning", async () => {
    await withFleetGitFixture(
      "resolve-malformed-fleet-state",
      {
        main: { [`.fleet/${DATE}/issue_tasks.json`]: ISSUE_TASKS },
        fleetState: { [`.fleet/${DATE}/sessions.json`]: "{not json" },
      },
      (fx) => {
        const warnings: string[] = [];

        const resolved = resolveTaskPromptForSession("sess-1", {
          root: fx.repo,
          git: testGitRunner(fx.repo),
          warn: (m) => warnings.push(m),
        });

        expect(resolved).toBeNull();
        expect(warnings).toEqual([
          expect.stringContaining(`skipping fleet date ${DATE}: Malformed fleet session mapping at origin/fleet-state`),
        ]);
      }
    );
  });

  test("skips a malformed issue_tasks.json with a warning", async () => {
    await withFleetGitFixture(
      "resolve-malformed-tasks",
      {
        main: { [`.fleet/${DATE}/issue_tasks.json`]: "{not json" },
        fleetState: {
          [`.fleet/${DATE}/sessions.json`]: JSON.stringify([{ taskId: "task-one", sessionId: "sess-1" }]),
        },
      },
      (fx) => {
        const warnings: string[] = [];

        const resolved = resolveTaskPromptForSession("sess-1", {
          root: fx.repo,
          git: testGitRunner(fx.repo),
          warn: (m) => warnings.push(m),
        });

        expect(resolved).toBeNull();
        expect(warnings).toEqual([expect.stringContaining(`skipping fleet date ${DATE}`)]);
      }
    );
  });

  test("rejects a session ID that is not a plain Jules identifier", () => {
    expect(() => resolveTaskPromptForSession("../etc", { root: "." })).toThrow("Invalid Jules session ID");
    expect(main({ FLEET_SESSION_ID: "--upload-pack=x" })).toBe(2);
    expect(main({})).toBe(2);
  });
});
