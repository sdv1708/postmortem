import { expect, test, type Page } from "@playwright/test";

const BASE = process.env.UI_BASE ?? "http://localhost:3000";
const INCIDENT_ID = "22222222-2222-4222-8222-222222222222";

type MockArtifact = {
  id: string;
  incident_id: string;
  source_type: "incident_notes" | "logs" | "stack_trace" | "deployment_notes" | "other";
  source_name: string;
  body: string;
  line_count: number;
  included_in_analysis_run: boolean;
  created_at: string;
  updated_at: string;
  lines: Array<{ number: number; text: string }>;
};

type MockRun = {
  id: string;
  incident_id: string;
  status: "queued" | "running" | "succeeded" | "failed";
  error: string | null;
  failure_code: string | null;
  failed_substep: string | null;
  experiment_metadata: {
    pipeline_version: string;
    prompt_version: string;
    model_provider: string;
    retrieval_strategy: string;
    chunking_strategy: string;
    verifier_version: string;
    reasoning_budget: Record<string, number | string> | null;
  };
  artifact_ids: string[];
  stage_events: Array<{
    id: string;
    sequence: number;
    stage: string;
    status: "running" | "succeeded" | "failed";
    attempt: number;
    started_at: string | null;
    completed_at: string | null;
    duration_ms: number | null;
    usage: Record<string, unknown> | null;
    warning_codes: string[];
    error: string | null;
  }>;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  completed_at: string | null;
};

function makeArtifact(
  id: string,
  payload: {
    source_type: MockArtifact["source_type"];
    source_name: string;
    body: string;
    included_in_analysis_run?: boolean;
  },
): MockArtifact {
  const rawLines = payload.body.split("\n");
  return {
    id,
    incident_id: INCIDENT_ID,
    source_type: payload.source_type,
    source_name: payload.source_name,
    body: payload.body,
    line_count: rawLines.length,
    included_in_analysis_run: payload.included_in_analysis_run ?? false,
    created_at: "2026-12-01T12:00:00Z",
    updated_at: "2026-12-01T12:00:00Z",
    lines: rawLines.map((text, index) => ({ number: index + 1, text })),
  };
}

function makeRun(overrides: Partial<MockRun> & { id: string; artifact_ids: string[] }): MockRun {
  return {
    incident_id: INCIDENT_ID,
    status: "succeeded",
    error: null,
    failure_code: null,
    failed_substep: null,
    experiment_metadata: {
      pipeline_version: "v1",
      prompt_version: "p1",
      model_provider: "fake",
      retrieval_strategy: "deterministic-chunks-1",
      chunking_strategy: "source-aware-1",
      verifier_version: "v1",
      reasoning_budget: {
        max_calls_per_role: 12,
        max_retrieval_chunks_per_role: 200,
      },
    },
    stage_events: [],
    created_at: "2026-12-01T12:05:00Z",
    updated_at: "2026-12-01T12:05:05Z",
    started_at: "2026-12-01T12:05:00Z",
    completed_at: "2026-12-01T12:05:05Z",
    ...overrides,
  };
}

async function setupIncidentRoutes(
  page: Page,
  options: {
    artifacts: MockArtifact[];
    runs: MockRun[];
    onStartRun?: (payload: { artifact_ids?: string[] | null }) => {
      status: number;
      body: unknown;
    };
  },
) {
  await page.route(`**/bff/api/incidents/${INCIDENT_ID}`, async (route) => {
    if (route.request().method() !== "GET") {
      await route.continue();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: INCIDENT_ID,
        workspace_id: "ws-1",
        title: "Budget recovery incident",
        summary: "Oversized log triggers budget failure and subset retry.",
        severity: "sev1",
        status: "investigating",
        started_at: null,
        detected_at: null,
        resolved_at: null,
        created_at: "2026-12-01T12:00:00Z",
        updated_at: "2026-12-01T12:00:00Z",
      }),
    });
  });

  await page.route(`**/bff/api/incidents/${INCIDENT_ID}/artifacts`, async (route) => {
    const method = route.request().method();
    if (method === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(options.artifacts),
      });
      return;
    }
    if (method === "POST") {
      const payload = route.request().postDataJSON() as {
        source_type: MockArtifact["source_type"];
        source_name: string;
        body: string;
      };
      const created = makeArtifact(`art-${options.artifacts.length + 1}`, payload);
      options.artifacts.push(created);
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify(created),
      });
      return;
    }
    await route.continue();
  });

  await page.route(`**/bff/api/incidents/${INCIDENT_ID}/artifacts/*`, async (route) => {
    if (route.request().method() === "DELETE") {
      const targetId = route.request().url().split("/").pop() ?? "";
      const index = options.artifacts.findIndex((item) => item.id === targetId);
      if (index !== -1) {
        options.artifacts.splice(index, 1);
      }
      await route.fulfill({ status: 204 });
      return;
    }
    await route.continue();
  });

  await page.route(`**/bff/api/incidents/${INCIDENT_ID}/analysis-runs`, async (route) => {
    const method = route.request().method();
    if (method === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(options.runs),
      });
      return;
    }
    if (method === "POST") {
      const payload = (route.request().postDataJSON() ?? {}) as {
        artifact_ids?: string[] | null;
      };
      if (options.onStartRun) {
        const response = options.onStartRun(payload);
        await route.fulfill({
          status: response.status,
          contentType: "application/json",
          body: JSON.stringify(response.body),
        });
        return;
      }
    }
    await route.continue();
  });

  await page.route(
    `**/bff/api/incidents/${INCIDENT_ID}/analysis-runs/*/**`,
    async (route) => {
      const url = route.request().url();
      if (url.endsWith("/timeline") || url.endsWith("/impact") || url.endsWith("/hypotheses") || url.endsWith("/remediation")) {
        await route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
        return;
      }
      if (url.endsWith("/postmortem")) {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            id: "pm-1",
            run_id: "run-1",
            incident_title: "Budget recovery incident",
            incident_severity: "sev1",
            summary: "Subset analysis completed cleanly.",
            lessons_learned: [],
            evidence_sufficiency: "sufficient",
            evidence_gaps: [],
            next_validation_steps: [],
            conclusion_status: "provisional",
            composer_version: "v1",
            timeline: [],
            impact_claims: [],
            hypotheses: [],
            conclusion: null,
            created_at: "2026-12-01T12:05:05Z",
          }),
        });
        return;
      }
      if (url.endsWith("/conclusion")) {
        await route.fulfill({
          status: 404,
          contentType: "application/json",
          body: JSON.stringify({ detail: "this run has no finalized root cause conclusion yet" }),
        });
        return;
      }
      await route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
    },
  );
}

test("defaults to all evidence, preserves explicit deselections on add/delete, and blocks zero-selection submit", async ({
  page,
}) => {
  const artifacts: MockArtifact[] = [
    makeArtifact("art-1", {
      source_type: "logs",
      source_name: "api-errors.log",
      body: "14:28 deploy started\n14:32 api 500s spike",
    }),
    makeArtifact("art-2", {
      source_type: "deployment_notes",
      source_name: "deploy-notes.md",
      body: "v184 released",
    }),
  ];
  const runs: MockRun[] = [];
  const submittedPayloads: Array<{ artifact_ids?: string[] | null }> = [];

  await setupIncidentRoutes(page, {
    artifacts,
    runs,
    onStartRun: (payload) => {
      submittedPayloads.push(payload);
      const selected = payload.artifact_ids ?? artifacts.map((a) => a.id);
      for (const art of artifacts) {
        if (selected.includes(art.id)) {
          art.included_in_analysis_run = true;
        }
      }
      const created = makeRun({ id: "run-all-1", artifact_ids: selected });
      runs.unshift(created);
      return { status: 201, body: created };
    },
  });

  await page.goto(`${BASE}/incidents/${INCIDENT_ID}`);
  await expect(page.getByText("2 of 2 artifacts selected")).toBeVisible();
  await expect(page.getByText(/Informational size only/)).toBeVisible();

  const selectorList = page.getByRole("list", { name: "Evidence artifacts for analysis run" });
  const apiCheckbox = selectorList.getByLabel(/api-errors\.log/);
  const deployCheckbox = selectorList.getByLabel(/deploy-notes\.md/);
  await expect(apiCheckbox).toBeChecked();
  await expect(deployCheckbox).toBeChecked();

  // Deselect one artifact and verify adding a new artifact auto-selects it while preserving deselection.
  await apiCheckbox.uncheck();
  await expect(page.getByText("1 of 2 artifacts selected")).toBeVisible();

  await page.getByLabel("Source type").selectOption("stack_trace");
  await page.getByLabel("Source name").fill("worker.trace");
  await page.getByLabel("Artifact text").fill("RuntimeError: pool exhausted");
  await page.getByRole("button", { name: "Add evidence" }).click();

  await expect(page.getByText("2 of 3 artifacts selected")).toBeVisible();
  await expect(selectorList.getByLabel(/api-errors\.log/)).not.toBeChecked();
  await expect(selectorList.getByLabel(/deploy-notes\.md/)).toBeChecked();
  await expect(selectorList.getByLabel(/worker\.trace/)).toBeChecked();

  // Deleting the newly added artifact prunes it and preserves the remaining selection.
  await page.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(page.getByText("1 of 2 artifacts selected")).toBeVisible();
  await expect(selectorList.getByLabel(/api-errors\.log/)).not.toBeChecked();

  // Zero-selection submission must be prevented.
  await page.getByRole("button", { name: "Clear selection" }).click();
  await expect(page.getByText("0 of 2 artifacts selected")).toBeVisible();
  await expect(
    page.getByText("Select at least one artifact to start an analysis run."),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Start analysis run" })).toBeDisabled();

  // Select all and submit -> submits all artifact IDs.
  await page.getByRole("button", { name: "Select all" }).click();
  await expect(page.getByText("2 of 2 artifacts selected")).toBeVisible();
  await expect(page.getByRole("button", { name: "Start analysis run" })).toBeEnabled();
  await page.getByRole("button", { name: "Start analysis run" }).click();

  await expect.poll(() => submittedPayloads.length).toBe(1);
  expect(submittedPayloads[0]).toEqual({ artifact_ids: ["art-1", "art-2"] });
  await expect(page.getByText("succeeded", { exact: true })).toBeVisible();
});

test("displays structured 422 budget error and allows deselecting oversized artifact and retrying without reload", async ({
  page,
}) => {
  const oversizedBody = Array.from({ length: 6900 }, (_, i) => `line ${i + 1} noisy log`).join("\n");
  const artifacts: MockArtifact[] = [
    makeArtifact("art-huge", {
      source_type: "logs",
      source_name: "huge-prod.log",
      body: oversizedBody,
    }),
    makeArtifact("art-deploy", {
      source_type: "deployment_notes",
      source_name: "deploy-notes.md",
      body: "deploy v184 rolled out at 14:28",
    }),
    makeArtifact("art-notes", {
      source_type: "incident_notes",
      source_name: "incident-notes.md",
      body: "14:32 latency spike observed",
    }),
  ];
  const runs: MockRun[] = [];
  const submittedPayloads: Array<{ artifact_ids?: string[] | null }> = [];

  await setupIncidentRoutes(page, {
    artifacts,
    runs,
    onStartRun: (payload) => {
      submittedPayloads.push(payload);
      const selected = payload.artifact_ids ?? artifacts.map((a) => a.id);
      if (selected.includes("art-huge")) {
        return {
          status: 422,
          body: {
            detail: {
              code: "retrieval_budget_exceeded",
              message:
                "Selected evidence produces 205 chunks under source-aware-1, exceeding the max_retrieval_chunks_per_role limit of 200. Deselect or split oversized artifact(s) and retry.",
              budget: "max_retrieval_chunks_per_role",
              limit: 200,
              actual_chunks: 205,
              chunking_strategy: "source-aware-1",
              artifacts: [
                {
                  artifact_id: "art-huge",
                  source_name: "huge-prod.log",
                  source_type: "logs",
                  line_count: 6900,
                  chunk_count: 203,
                  exceeds_limit: true,
                },
                {
                  artifact_id: "art-deploy",
                  source_name: "deploy-notes.md",
                  source_type: "deployment_notes",
                  line_count: 1,
                  chunk_count: 1,
                  exceeds_limit: false,
                },
                {
                  artifact_id: "art-notes",
                  source_name: "incident-notes.md",
                  source_type: "incident_notes",
                  line_count: 1,
                  chunk_count: 1,
                  exceeds_limit: false,
                },
              ],
            },
          },
        };
      }

      for (const art of artifacts) {
        if (selected.includes(art.id)) {
          art.included_in_analysis_run = true;
        }
      }
      const created = makeRun({ id: "run-subset-1", artifact_ids: selected });
      runs.unshift(created);
      return { status: 201, body: created };
    },
  });

  await page.goto(`${BASE}/incidents/${INCIDENT_ID}`);
  await expect(page.getByText("3 of 3 artifacts selected")).toBeVisible();

  await page.getByRole("button", { name: "Start analysis run" }).click();
  await expect.poll(() => submittedPayloads.length).toBe(1);
  expect(submittedPayloads[0]).toEqual({
    artifact_ids: ["art-huge", "art-deploy", "art-notes"],
  });

  // Structured preflight recovery banner renders exact budget + offending artifact breakdown.
  const alert = page.getByRole("alert");
  await expect(alert.getByRole("heading", { name: "Retrieval budget exceeded" })).toBeVisible();
  await expect(alert.getByText("205 / 200 chunks")).toBeVisible();
  await expect(alert.getByText("max_retrieval_chunks_per_role", { exact: true })).toBeVisible();
  await expect(alert.getByText("huge-prod.log", { exact: true })).toBeVisible();
  await expect(alert.getByText(/203 chunks/)).toBeVisible();
  await expect(alert.getByText("exceeds 200-chunk limit")).toBeVisible();

  // No run was created and oversized artifact was NOT locked.
  await expect(page.getByRole("heading", { name: "No analysis runs yet" })).toBeVisible();

  // Deselect oversized artifact via recovery control (same page, no reload/recreate).
  await alert.getByRole("button", { name: "Deselect oversized (1)" }).click();
  await expect(page.getByText("2 of 3 artifacts selected")).toBeVisible();

  const selectorList = page.getByRole("list", { name: "Evidence artifacts for analysis run" });
  await expect(selectorList.getByLabel(/huge-prod\.log/)).not.toBeChecked();

  // Retry with the smaller subset directly from the same page.
  await page.getByRole("button", { name: "Start analysis run" }).click();
  await expect.poll(() => submittedPayloads.length).toBe(2);
  expect(submittedPayloads[1]).toEqual({
    artifact_ids: ["art-deploy", "art-notes"],
  });

  await expect(page.getByText("succeeded", { exact: true })).toBeVisible();
  await expect(page.getByText("2 artifacts")).toBeVisible();
  // Oversized artifact remains unlocked while included artifacts are marked locked.
  await expect(selectorList.getByText("Locked (prior run)")).toHaveCount(2);
});

test("historical budget_exhausted run surfaces recovery guidance while allowing locked subset retry", async ({
  page,
}) => {
  const artifacts: MockArtifact[] = [
    makeArtifact("art-huge", {
      source_type: "logs",
      source_name: "huge-legacy.log",
      body: "line 1\nline 2\nline 3",
      included_in_analysis_run: true,
    }),
    makeArtifact("art-notes", {
      source_type: "incident_notes",
      source_name: "triage-notes.md",
      body: "14:32 db connection pool saturated",
      included_in_analysis_run: true,
    }),
  ];
  const runs: MockRun[] = [
    makeRun({
      id: "run-failed-1",
      status: "failed",
      failure_code: "budget_exhausted",
      failed_substep: "builder:generate",
      error:
        "role 'builder' exceeded its retrieval budget of 200 chunks (212 chunks across huge-legacy.log [208], triage-notes.md [4])",
      artifact_ids: ["art-huge", "art-notes"],
    }),
  ];
  const submittedPayloads: Array<{ artifact_ids?: string[] | null }> = [];

  await setupIncidentRoutes(page, {
    artifacts,
    runs,
    onStartRun: (payload) => {
      submittedPayloads.push(payload);
      const selected = payload.artifact_ids ?? [];
      const created = makeRun({ id: "run-recovered-2", artifact_ids: selected });
      runs.unshift(created);
      return { status: 201, body: created };
    },
  });

  await page.goto(`${BASE}/incidents/${INCIDENT_ID}`);

  // Historical failure details + recovery guidance stay visible.
  await expect(page.getByText("Reasoning budget exhausted")).toBeVisible();
  await expect(page.getByText("at builder:generate")).toBeVisible();
  await expect(page.getByText(/Allowed retrieval budget: 200 chunks per role/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Review evidence selection" })).toBeVisible();

  // EvidenceManager lock remains intact.
  await expect(page.getByText("Locked · in analysis")).toBeVisible();
  await expect(page.getByRole("button", { name: "Delete", exact: true })).toBeDisabled();

  // Selector still lets user deselect a locked artifact from a prior run and retry with a smaller subset.
  const selectorList = page.getByRole("list", { name: "Evidence artifacts for analysis run" });
  await expect(selectorList.getByText("Locked (prior run)")).toHaveCount(2);
  await selectorList.getByLabel(/huge-legacy\.log/).uncheck();
  await expect(page.getByText("1 of 2 artifacts selected")).toBeVisible();

  await page.getByRole("button", { name: "Start analysis run" }).click();
  await expect.poll(() => submittedPayloads.length).toBe(1);
  expect(submittedPayloads[0]).toEqual({ artifact_ids: ["art-notes"] });

  await expect(page.getByText("succeeded", { exact: true })).toBeVisible();
  await expect(page.getByText("failed", { exact: true })).toBeVisible();
});
