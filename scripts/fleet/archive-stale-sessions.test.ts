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

import { describe, expect, mock, test } from "bun:test";
import fs from "node:fs";
import path from "node:path";
import type { JulesClient, SessionResource } from "@google/jules-sdk";
import {
  archiveStaleSessions,
  buildSessionIssueIndexFromFleet,
  issueResolverFromIndex,
  parseCliArgs,
  type ArchiveCliArgs,
} from "./archive-stale-sessions.ts";
import { CURRENT_REPO_SOURCE } from "./github/repo-source.ts";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function makeSession(overrides: Partial<SessionResource> = {}): SessionResource {
  const now = new Date();
  return {
    name: "sessions/abc123",
    id: "abc123",
    title: "Test session",
    prompt: "Do something",
    state: "inProgress",
    url: "https://jules.google.com/sessions/abc123",
    createTime: now.toISOString(),
    updateTime: now.toISOString(),
    sourceContext: {
      source: "sources/github/myorg/myrepo",
    },
    ...overrides,
  } as SessionResource;
}

function daysAgo(days: number): string {
  return new Date(Date.now() - days * 24 * 60 * 60 * 1000).toISOString();
}

async function* asyncFrom<T>(items: T[]): AsyncIterable<T> {
  for (const item of items) {
    yield item;
  }
}

function makeMockClient(sessions: SessionResource[], archiveFn?: (id: string) => Promise<void>): JulesClient {
  const archiveMock = archiveFn ?? (async (_id: string) => {});
  return {
    sessions: (_options?: unknown) => ({
      [Symbol.asyncIterator]: () => asyncFrom(sessions)[Symbol.asyncIterator](),
      then: (onfulfilled: any) => Promise.resolve({ sessions, nextPageToken: undefined }).then(onfulfilled),
      all: async () => sessions,
    } as any),
    session: (idOrConfig: any) => ({
      archive: () => archiveMock(typeof idOrConfig === "string" ? idOrConfig : idOrConfig.id),
    } as any),
    sources: Object.assign(
      (_options?: unknown) => asyncFrom([])[Symbol.asyncIterator](),
      { get: async (_filter: { github: string }) => undefined }
    ) as any,
    run: async (_config: any) => ({} as any),
    with: (_options: any) => ({} as any),
    connect: (_options: any) => ({} as any),
    select: async (_query: any) => [],
    all: async (_items: any[], _mapper: any) => [],
    storage: {} as any,
    sync: async () => ({} as any),
    getSessionResource: async () => ({} as any),
  } as unknown as JulesClient;
}

const DEFAULT_ARGS: ArchiveCliArgs = {
  state: "inProgress",
  olderThanDays: 7,
  sourceFilter: undefined,
  repoAll: false,
  apply: false,
};

// ---------------------------------------------------------------------------
// parseCliArgs tests
// ---------------------------------------------------------------------------

describe("parseCliArgs", () => {
  test("requires --older-than-days", () => {
    expect(() => parseCliArgs([])).toThrow(
      "--older-than-days is required"
    );
  });

  test("requires positive integer for --older-than-days", () => {
    expect(() => parseCliArgs(["--older-than-days", "0"])).toThrow(
      "--older-than-days must be a positive integer"
    );
    expect(() => parseCliArgs(["--older-than-days", "-5"])).toThrow(
      "--older-than-days must be a positive integer"
    );
    expect(() => parseCliArgs(["--older-than-days", "abc"])).toThrow(
      "--older-than-days must be a positive integer"
    );
  });

  test("defaults to state=inProgress and apply=false", () => {
    const args = parseCliArgs(["--older-than-days", "7"]);
    expect(args.state).toBe("inProgress");
    expect(args.apply).toBe(false);
    expect(args.sourceFilter).toBeUndefined();
    expect(args.olderThanDays).toBe(7);
  });

  test("parses --state override", () => {
    const args = parseCliArgs(["--older-than-days", "3", "--state", "paused"]);
    expect(args.state).toBe("paused");
  });

  test("parses --source-filter", () => {
    const args = parseCliArgs([
      "--older-than-days",
      "3",
      "--source-filter",
      "sources/github/myorg/myrepo",
    ]);
    expect(args.sourceFilter).toBe("sources/github/myorg/myrepo");
  });

  test("trims copy-paste whitespace from --source-filter", () => {
    const args = parseCliArgs([
      "--older-than-days",
      "3",
      "--source-filter",
      "  sources/github/myorg/myrepo\n",
    ]);
    expect(args.sourceFilter).toBe("sources/github/myorg/myrepo");
  });

  test("--apply with whitespace-only --source-filter is denied", () => {
    expect(() =>
      parseCliArgs(["--older-than-days", "7", "--source-filter", "   ", "--apply"])
    ).toThrow("--source-filter requires a non-empty value");
  });

  test("--apply with empty --source-filter is denied", () => {
    expect(() =>
      parseCliArgs(["--older-than-days", "7", "--source-filter", "", "--apply"])
    ).toThrow("--source-filter requires a non-empty value");
  });

  test("parses --apply flag with --repo current", () => {
    const args = parseCliArgs([
      "--older-than-days",
      "3",
      "--repo",
      "current",
      "--apply",
    ]);
    expect(args.apply).toBe(true);
    expect(args.sourceFilter).toBe(CURRENT_REPO_SOURCE);
  });

  test("--apply without source scope fails closed", () => {
    expect(() =>
      parseCliArgs(["--older-than-days", "7", "--apply"])
    ).toThrow("--apply requires an explicit source scope");
  });

  test("--apply with --repo current succeeds and resolves to this repo", () => {
    const args = parseCliArgs([
      "--older-than-days",
      "7",
      "--repo",
      "current",
      "--apply",
    ]);
    expect(args.apply).toBe(true);
    expect(args.sourceFilter).toBe(CURRENT_REPO_SOURCE);
    expect(args.repoAll).toBe(false);
  });

  test("--apply with --repo all succeeds and sets repoAll=true", () => {
    const args = parseCliArgs([
      "--older-than-days",
      "7",
      "--repo",
      "all",
      "--apply",
    ]);
    expect(args.apply).toBe(true);
    expect(args.sourceFilter).toBeUndefined();
    expect(args.repoAll).toBe(true);
  });

  test("--repo with invalid value throws", () => {
    expect(() =>
      parseCliArgs(["--older-than-days", "7", "--repo", "unknown"])
    ).toThrow('--repo must be "current" or "all"');
  });

  test("dry-run without source scope is allowed", () => {
    const args = parseCliArgs(["--older-than-days", "7"]);
    expect(args.apply).toBe(false);
    expect(args.sourceFilter).toBeUndefined();
    expect(args.repoAll).toBe(false);
  });

  test("--source-filter deterministically overrides --repo current regardless of argument order", () => {
    const argsRepoThenSource = parseCliArgs([
      "--older-than-days",
      "7",
      "--repo",
      "current",
      "--source-filter",
      "sources/github/acme/custom-repo",
    ]);
    const argsSourceThenRepo = parseCliArgs([
      "--older-than-days",
      "7",
      "--source-filter",
      "sources/github/acme/custom-repo",
      "--repo",
      "current",
    ]);

    expect(argsRepoThenSource.sourceFilter).toBe("sources/github/acme/custom-repo");
    expect(argsSourceThenRepo.sourceFilter).toBe("sources/github/acme/custom-repo");
    expect(argsRepoThenSource.repoAll).toBe(false);
    expect(argsSourceThenRepo.repoAll).toBe(false);
  });

  test("--repo all cannot be combined with --source-filter", () => {
    expect(() =>
      parseCliArgs([
        "--older-than-days",
        "7",
        "--repo",
        "all",
        "--source-filter",
        "sources/github/acme/custom-repo",
      ])
    ).toThrow("--repo all cannot be combined with --source-filter");

    expect(() =>
      parseCliArgs([
        "--older-than-days",
        "7",
        "--source-filter",
        "sources/github/acme/custom-repo",
        "--repo",
        "all",
      ])
    ).toThrow("--repo all cannot be combined with --source-filter");
  });
});

// ---------------------------------------------------------------------------
// archiveStaleSessions tests
// ---------------------------------------------------------------------------

describe("archiveStaleSessions", () => {
  test("dry-run is the default — no archive calls", async () => {
    const archiveMock = mock(async (_id: string) => {});
    const sessions = [
      makeSession({ id: "old1", state: "inProgress", createTime: daysAgo(10) }),
    ];
    const client = makeMockClient(sessions, archiveMock);

    const result = await archiveStaleSessions(client, DEFAULT_ARGS);

    expect(result.dryRun).toBe(true);
    expect(result.archived).toHaveLength(0);
    expect(result.candidates).toHaveLength(1);
    expect(archiveMock).not.toHaveBeenCalled();
  });

  test("--apply triggers real archive calls", async () => {
    const archiveMock = mock(async (_id: string) => {});
    const sessions = [
      makeSession({ id: "old1", state: "inProgress", createTime: daysAgo(10) }),
      makeSession({ id: "old2", state: "inProgress", createTime: daysAgo(15) }),
    ];
    const client = makeMockClient(sessions, archiveMock);

    const args: ArchiveCliArgs = {
      ...DEFAULT_ARGS,
      sourceFilter: "sources/github/myorg/myrepo",
      apply: true,
    };
    const result = await archiveStaleSessions(client, args);

    expect(result.dryRun).toBe(false);
    expect(result.archived).toHaveLength(2);
    expect(result.archivedCount).toBe(2);
    expect(archiveMock).toHaveBeenCalledTimes(2);
  });

  test("age filter excludes sessions younger than olderThanDays", async () => {
    const archiveMock = mock(async (_id: string) => {});
    const sessions = [
      makeSession({ id: "old", state: "inProgress", createTime: daysAgo(10) }),
      makeSession({ id: "new", state: "inProgress", createTime: daysAgo(2) }),
    ];
    const client = makeMockClient(sessions, archiveMock);

    const result = await archiveStaleSessions(client, { ...DEFAULT_ARGS, apply: false });

    expect(result.candidates).toHaveLength(1);
    expect(result.candidates[0]!.sessionId).toBe("old");
  });

  test("state filter excludes sessions with other states", async () => {
    const sessions = [
      makeSession({ id: "in-progress", state: "inProgress", createTime: daysAgo(10) }),
      makeSession({ id: "completed", state: "completed", createTime: daysAgo(10) }),
      makeSession({ id: "paused", state: "paused", createTime: daysAgo(10) }),
    ];
    const client = makeMockClient(sessions);

    const result = await archiveStaleSessions(client, DEFAULT_ARGS);

    expect(result.candidates).toHaveLength(1);
    expect(result.candidates[0]!.sessionId).toBe("in-progress");
  });

  test("source-filter scopes to specific source", async () => {
    const sessions = [
      makeSession({
        id: "target",
        state: "inProgress",
        createTime: daysAgo(10),
        sourceContext: { source: "sources/github/myorg/myrepo" },
      }),
      makeSession({
        id: "other",
        state: "inProgress",
        createTime: daysAgo(10),
        sourceContext: { source: "sources/github/otherorg/other" },
      }),
    ];
    const client = makeMockClient(sessions);

    const args: ArchiveCliArgs = {
      ...DEFAULT_ARGS,
      sourceFilter: "sources/github/myorg/myrepo",
    };
    const result = await archiveStaleSessions(client, args);

    expect(result.candidates).toHaveLength(1);
    expect(result.candidates[0]!.sessionId).toBe("target");
    expect(result.filters.sourceFilter).toBe("sources/github/myorg/myrepo");
  });

  test("errors during archive are captured per-session, not fatal", async () => {
    const archiveMock = mock(async (id: string) => {
      if (id === "error-session") {
        throw new Error("archive failed: quota exceeded");
      }
    });
    const sessions = [
      makeSession({ id: "ok-session", state: "inProgress", createTime: daysAgo(10), sourceContext: { source: "sources/github/myorg/myrepo" } }),
      makeSession({ id: "error-session", state: "inProgress", createTime: daysAgo(10), sourceContext: { source: "sources/github/myorg/myrepo" } }),
    ];
    const client = makeMockClient(sessions, archiveMock);

    const args: ArchiveCliArgs = {
      ...DEFAULT_ARGS,
      sourceFilter: "sources/github/myorg/myrepo",
      apply: true,
    };
    const result = await archiveStaleSessions(client, args);

    expect(result.archived).toHaveLength(1);
    expect(result.archived[0]!.sessionId).toBe("ok-session");
    expect(result.errors).toHaveLength(1);
    expect(result.errors[0]!.sessionId).toBe("error-session");
    expect(result.errors[0]!.error).toContain("archive failed");
  });

  test("envelope contains filter metadata", async () => {
    const client = makeMockClient([]);
    const args: ArchiveCliArgs = {
      state: "paused",
      olderThanDays: 14,
      sourceFilter: "sources/github/myorg/myrepo",
      repoAll: false,
      apply: false,
    };
    const result = await archiveStaleSessions(client, args);

    expect(result.filters.state).toBe("paused");
    expect(result.filters.olderThanDays).toBe(14);
    expect(result.filters.sourceFilter).toBe("sources/github/myorg/myrepo");
    expect(result.filters.repoAll).toBe(false);
    expect(result.ranAt).toBeString();
  });

  test("mixed-repo sessions: apply with source filter skips non-matching repos", async () => {
    const archiveMock = mock(async (_id: string) => {});
    const sessions = [
      makeSession({
        id: "knowledgebase-session",
        state: "inProgress",
        createTime: daysAgo(10),
        sourceContext: { source: CURRENT_REPO_SOURCE },
      }),
      makeSession({
        id: "other-repo-session",
        state: "inProgress",
        createTime: daysAgo(10),
        sourceContext: { source: "sources/github/wryenmeek/hot-springs-island" },
      }),
    ];
    const client = makeMockClient(sessions, archiveMock);

    const args: ArchiveCliArgs = {
      ...DEFAULT_ARGS,
      sourceFilter: CURRENT_REPO_SOURCE,
      apply: true,
    };
    const result = await archiveStaleSessions(client, args);

    expect(result.candidates).toHaveLength(1);
    expect(result.candidates[0]!.sessionId).toBe("knowledgebase-session");
    expect(result.archived).toHaveLength(1);
    expect(result.archived[0]!.sessionId).toBe("knowledgebase-session");
    expect(archiveMock).toHaveBeenCalledTimes(1);
  });

  test("--repo all (repoAll=true) archives across all sources", async () => {
    const archiveMock = mock(async (_id: string) => {});
    const sessions = [
      makeSession({
        id: "repo-a-session",
        state: "inProgress",
        createTime: daysAgo(10),
        sourceContext: { source: "sources/github/org/repo-a" },
      }),
      makeSession({
        id: "repo-b-session",
        state: "inProgress",
        createTime: daysAgo(10),
        sourceContext: { source: "sources/github/org/repo-b" },
      }),
    ];
    const client = makeMockClient(sessions, archiveMock);

    const args: ArchiveCliArgs = {
      ...DEFAULT_ARGS,
      sourceFilter: undefined,
      repoAll: true,
      apply: true,
    };
    const result = await archiveStaleSessions(client, args);

    expect(result.candidates).toHaveLength(2);
    expect(result.archived).toHaveLength(2);
    expect(result.filters.repoAll).toBe(true);
    expect(archiveMock).toHaveBeenCalledTimes(2);
  });

  test("no archive when candidates list is empty", async () => {
    const archiveMock = mock(async (_id: string) => {});
    const client = makeMockClient([], archiveMock);

    const args: ArchiveCliArgs = {
      ...DEFAULT_ARGS,
      sourceFilter: "sources/github/myorg/myrepo",
      apply: true,
    };
    const result = await archiveStaleSessions(client, args);

    expect(result.candidates).toHaveLength(0);
    expect(result.archived).toHaveLength(0);
    expect(archiveMock).not.toHaveBeenCalled();
  });

  test("apply mode skips current-repo session with no task join and records a warning (P1: ADR-033 soft-warn)", async () => {
    const archiveMock = mock(async (_id: string) => {});
    const sessions = [
      makeSession({
        id: "missing-join",
        state: "inProgress",
        createTime: daysAgo(10),
        sourceContext: { source: CURRENT_REPO_SOURCE },
      }),
      makeSession({
        id: "resolvable",
        state: "inProgress",
        createTime: daysAgo(10),
        sourceContext: { source: CURRENT_REPO_SOURCE },
      }),
    ];
    const client = makeMockClient(sessions, archiveMock);
    const restoreCalls: number[] = [];

    const result = await archiveStaleSessions(
      client,
      {
        ...DEFAULT_ARGS,
        sourceFilter: CURRENT_REPO_SOURCE,
        apply: true,
      },
      {
        issueResolver: {
          resolveIssuesForSession: (id) => (id === "resolvable" ? [350] : null),
        },
        restoreIssueLabels: async (n) => {
          restoreCalls.push(n);
        },
      }
    );

    // Missing join is recorded as a skip, not a thrown error.
    expect(result.skipped).toHaveLength(1);
    expect(result.skipped[0]!.sessionId).toBe("missing-join");
    expect(result.skipped[0]!.reason).toContain("No issue mapping found");
    expect(result.skipped[0]!.reason).toContain("Session skipped");

    // The resolvable session is still archived and its label restored.
    expect(result.archived).toHaveLength(1);
    expect(result.archived[0]!.sessionId).toBe("resolvable");
    expect(restoreCalls).toEqual([350]);

    // The unresolvable session was NEVER archived.
    expect(archiveMock).toHaveBeenCalledTimes(1);
    expect(archiveMock).toHaveBeenCalledWith("resolvable");

    // No errors envelope (skip is non-fatal, distinct from errors).
    expect(result.errors).toEqual([]);
  });

  test("apply mode invokes restoreIssueLabels per linked issue after archive (P2: success path)", async () => {
    const order: string[] = [];
    const archiveMock = mock(async (id: string) => {
      order.push(`archive:${id}`);
    });
    const sessions = [
      makeSession({
        id: "session-A",
        state: "inProgress",
        createTime: daysAgo(10),
        sourceContext: { source: CURRENT_REPO_SOURCE },
      }),
    ];
    const client = makeMockClient(sessions, archiveMock);
    const restoreCalls: number[] = [];

    const result = await archiveStaleSessions(
      client,
      {
        ...DEFAULT_ARGS,
        sourceFilter: CURRENT_REPO_SOURCE,
        apply: true,
      },
      {
        issueResolver: { resolveIssuesForSession: () => [350, 351] },
        restoreIssueLabels: async (n) => {
          order.push(`restore:${n}`);
          restoreCalls.push(n);
        },
      }
    );

    expect(restoreCalls).toEqual([350, 351]);
    expect(order).toEqual(["archive:session-A", "restore:350", "restore:351"]);
    expect(result.archived).toHaveLength(1);
    expect(result.skipped).toEqual([]);
  });

  test("non-current-repo sessions are archived WITHOUT restoreIssueLabels (cross-repo restore-skip)", async () => {
    const archiveMock = mock(async (_id: string) => {});
    const sessions = [
      makeSession({
        id: "cross-repo",
        state: "inProgress",
        createTime: daysAgo(10),
        sourceContext: { source: "sources/github/wryenmeek/hot-springs-island" },
      }),
    ];
    const client = makeMockClient(sessions, archiveMock);
    const restoreCalls: number[] = [];

    const result = await archiveStaleSessions(
      client,
      {
        ...DEFAULT_ARGS,
        repoAll: true,
        apply: true,
      },
      {
        issueResolver: {
          resolveIssuesForSession: () => {
            throw new Error("resolver must NOT be consulted for cross-repo sessions");
          },
        },
        restoreIssueLabels: async (n) => {
          restoreCalls.push(n);
        },
      }
    );

    expect(result.archived).toHaveLength(1);
    expect(result.archived[0]!.sessionId).toBe("cross-repo");
    expect(restoreCalls).toEqual([]);
    expect(archiveMock).toHaveBeenCalledTimes(1);
  });
});

describe("buildSessionIssueIndexFromFleet", () => {
  test("indexes sessionId -> issue numbers through sessions/task join", () => {
    const tempRoot = fs.mkdtempSync(path.join(process.cwd(), "tmp-fleet-join-"));
    const dateDir = path.join(tempRoot, "2026_06_22");
    fs.mkdirSync(dateDir, { recursive: true });
    fs.writeFileSync(
      path.join(dateDir, "sessions.json"),
      JSON.stringify([{ taskId: "task-one", sessionId: "session-1" }])
    );
    fs.writeFileSync(
      path.join(dateDir, "issue_tasks.json"),
      JSON.stringify({
        tasks: [{ id: "task-one", issues: [350, 351] }],
      })
    );

    const index = buildSessionIssueIndexFromFleet(tempRoot);
    expect(index.get("session-1")).toEqual([350, 351]);
    fs.rmSync(tempRoot, { recursive: true, force: true });
  });

  test("reads sessions.json from origin/fleet-state and skips non-date dirs (#375)", () => {
    const tempRoot = fs.mkdtempSync(path.join(process.cwd(), "tmp-fleet-state-join-"));
    try {
      for (const dir of ["2026_06_22", "not-a-date"]) {
        fs.mkdirSync(path.join(tempRoot, dir), { recursive: true });
        fs.writeFileSync(
          path.join(tempRoot, dir, "issue_tasks.json"),
          JSON.stringify({ tasks: [{ id: "task-one", issues: [375] }] })
        );
      }
      const calls: string[][] = [];
      const git = (args: string[]): string => {
        calls.push(args);
        if (args[0] === "fetch") return "";
        if (args[args.length - 1] !== "refs/remotes/origin/fleet-state:.fleet/2026_06_22/sessions.json") {
          throw new Error("missing");
        }
        return args[0] === "show"
          ? JSON.stringify([{ taskId: "task-one", sessionId: "session-remote" }])
          : "";
      };

      const index = buildSessionIssueIndexFromFleet(tempRoot, { git });

      expect(index.get("session-remote")).toEqual([375]);
      expect(calls.filter((args) => args[0] === "fetch")).toHaveLength(1);
      expect(calls.some((args) => args.join(" ").includes("not-a-date"))).toBe(false);
    } finally {
      fs.rmSync(tempRoot, { recursive: true, force: true });
    }
  });

  test("skips and logs a malformed date while still indexing a valid one (#375)", () => {
    const tempRoot = fs.mkdtempSync(path.join(process.cwd(), "tmp-fleet-malformed-"));
    try {
      for (const [date, sessions] of [
        ["2026_06_21", [{ taskId: 1 }]],
        ["2026_06_22", [{ taskId: "task-one", sessionId: "session-ok" }]],
      ] as const) {
        fs.mkdirSync(path.join(tempRoot, date), { recursive: true });
        fs.writeFileSync(path.join(tempRoot, date, "sessions.json"), JSON.stringify(sessions));
        fs.writeFileSync(
          path.join(tempRoot, date, "issue_tasks.json"),
          JSON.stringify({ tasks: [{ id: "task-one", issues: [375] }] })
        );
      }
      const warnings: string[] = [];

      const index = buildSessionIssueIndexFromFleet(tempRoot, { warn: (m) => warnings.push(m) });

      expect(index.get("session-ok")).toEqual([375]);
      expect(index.size).toBe(1);
      expect(warnings).toHaveLength(1);
      expect(warnings[0]).toContain("skipping fleet date 2026_06_21");
      expect(warnings[0]).toContain("Malformed fleet session mapping");
    } finally {
      fs.rmSync(tempRoot, { recursive: true, force: true });
    }
  });

  test("end-to-end: --apply restores labels for the issue joined via fleet-state (#375 AC4)", async () => {
    const tempRoot = fs.mkdtempSync(path.join(process.cwd(), "tmp-fleet-e2e-"));
    try {
      // CI checkout of main: issue_tasks.json is local, sessions.json only on fleet-state.
      fs.mkdirSync(path.join(tempRoot, "2026_06_22"), { recursive: true });
      fs.writeFileSync(
        path.join(tempRoot, "2026_06_22", "issue_tasks.json"),
        JSON.stringify({ tasks: [{ id: "task-one", issues: [375] }] })
      );
      const git = (args: string[]): string => {
        if (args[0] === "fetch") return "";
        if (args[args.length - 1] !== "refs/remotes/origin/fleet-state:.fleet/2026_06_22/sessions.json") {
          throw new Error("missing");
        }
        return args[0] === "show"
          ? JSON.stringify([{ taskId: "task-one", sessionId: "session-A" }])
          : "";
      };
      const archiveMock = mock(async (_id: string) => {});
      const client = makeMockClient(
        [
          makeSession({
            id: "session-A",
            state: "inProgress",
            createTime: daysAgo(10),
            sourceContext: { source: CURRENT_REPO_SOURCE },
          }),
        ],
        archiveMock
      );
      const restoreCalls: number[] = [];

      const result = await archiveStaleSessions(
        client,
        { ...DEFAULT_ARGS, sourceFilter: CURRENT_REPO_SOURCE, apply: true },
        {
          issueResolver: issueResolverFromIndex(buildSessionIssueIndexFromFleet(tempRoot, { git })),
          restoreIssueLabels: async (n) => {
            restoreCalls.push(n);
          },
        }
      );

      expect(restoreCalls).toEqual([375]);
      expect(archiveMock).toHaveBeenCalledTimes(1);
      expect(result.archived).toHaveLength(1);
      expect(result.skipped).toEqual([]);
    } finally {
      fs.rmSync(tempRoot, { recursive: true, force: true });
    }
  });
});
