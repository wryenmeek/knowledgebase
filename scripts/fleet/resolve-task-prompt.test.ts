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

  test(`scans at most ${MAX_FLEET_DATES_SCANNED} planning dates and fetches fleet-state once`, () => {
    const root = path.resolve(import.meta.dir, ".test-workdirs", `resolve-cap-${process.pid}-${Date.now()}`);
    try {
      for (let day = 1; day <= MAX_FLEET_DATES_SCANNED + 5; day += 1) {
        const month = day > 28 ? "08" : "07";
        const dd = String(day > 28 ? day - 28 : day).padStart(2, "0");
        const realDate = `2026_${month}_${dd}`;
        fs.mkdirSync(path.join(root, ".fleet", realDate), { recursive: true });
        fs.writeFileSync(path.join(root, ".fleet", realDate, "issue_tasks.json"), ISSUE_TASKS);
      }
      const calls: string[][] = [];
      const git: GitRunner = (args) => {
        calls.push(args);
        if (args[0] === "fetch") return "";
        throw new Error("missing");
      };

      expect(resolveTaskPromptForSession("sess-1", { root, git, warn: quiet })).toBeNull();
      expect(calls.filter((args) => args[0] === "fetch")).toHaveLength(1);
      const shown = calls.filter((args) => args[0] === "cat-file");
      expect(shown).toHaveLength(MAX_FLEET_DATES_SCANNED);
      expect(shown[0].join(" ")).toContain("2026_08_07");
    } finally {
      fs.rmSync(root, { recursive: true, force: true });
    }
  });

  test("rejects a session ID that is not a plain Jules identifier", () => {
    expect(() => resolveTaskPromptForSession("../etc", { root: "." })).toThrow("Invalid Jules session ID");
    expect(main({ FLEET_SESSION_ID: "--upload-pack=x" })).toBe(2);
    expect(main({})).toBe(2);
  });
});
