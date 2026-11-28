import { afterEach, describe, expect, test } from "bun:test";
import {
  clearIssueProgressLabelsAfterMerge,
  loadRedispatchSessions,
  restoreIssueForRedispatch,
} from "./fleet-merge.ts";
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
