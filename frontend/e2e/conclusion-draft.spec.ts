import { expect, test, type Page } from "@playwright/test";

const BASE = process.env.UI_BASE ?? "http://localhost:3000";

const INCIDENT_ID = "11111111-1111-4111-8111-111111111111";
const RUN_ID = "22222222-2222-4222-8222-222222222222";
const ARTIFACT_ID = "33333333-3333-4333-8333-333333333333";

interface MockHypothesisSpec {
  id: string;
  rank: number;
  title: string;
  summary: string;
  review_status: "pending" | "accepted" | "rejected";
  support_status: "supported" | "partial" | "unsupported";
  criticalChallenge?: boolean;
}

function makeHypothesis(spec: MockHypothesisSpec) {
  return {
    id: spec.id,
    run_id: RUN_ID,
    rank: spec.rank,
    advisory_rank: spec.rank,
    ranking_rationale: null,
    leading_but_critically_challenged: Boolean(spec.criticalChallenge),
    origin: "initial",
    title: spec.title,
    summary: spec.summary,
    assumption: false,
    review_status: spec.review_status,
    support_status: spec.support_status,
    support_rationale: null,
    unknowns: [],
    validation_steps: [],
    supporting_evidence: [
      {
        id: `ref-${spec.id}`,
        artifact_id: ARTIFACT_ID,
        source_name: "api-errors.log",
        line_start: 1,
        line_end: 1,
        quoted_text: "14:32 api 500s spike",
        verifier_status: "verified",
      },
    ],
    contradicting_evidence: [],
    action_items: [],
    reviewer_notes: [],
    challenge: spec.criticalChallenge
      ? {
          id: `chal-${spec.id}`,
          challenged_claim: spec.title,
          severity: "critical",
          counterclaims: [],
          evidence_gaps: ["Missing thread dump"],
          falsification_tests: ["Check pool metrics"],
        }
      : null,
  };
}

async function setupIncidentRoutes(
  page: Page,
  initialHypotheses: MockHypothesisSpec[],
) {
  const hypotheses = initialHypotheses.map(makeHypothesis);
  let conclusion: Record<string, unknown> | null = null;
  const finalizePayloads: Array<Record<string, unknown>> = [];
  const supersedePayloads: Array<Record<string, unknown>> = [];

  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace(/^\/bff/, "");
    const method = route.request().method();

    const json = (body: unknown, status = 200) =>
      route.fulfill({
        status,
        contentType: "application/json",
        body: JSON.stringify(body),
      });

    if (path === `/api/incidents/${INCIDENT_ID}` && method === "GET") {
      return json({
        id: INCIDENT_ID,
        workspace_id: "ws-1",
        title: "Conclusion draft consistency test",
        summary: "Test incident",
        severity: "sev2",
        status: "investigating",
        started_at: null,
        detected_at: null,
        resolved_at: null,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      });
    }

    if (path === `/api/incidents/${INCIDENT_ID}/artifacts` && method === "GET") {
      return json([
        {
          id: ARTIFACT_ID,
          incident_id: INCIDENT_ID,
          source_type: "logs",
          source_name: "api-errors.log",
          body: "14:32 api 500s spike",
          line_count: 1,
          included_in_analysis_run: true,
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
          lines: [{ number: 1, text: "14:32 api 500s spike" }],
        },
      ]);
    }

    if (path === `/api/incidents/${INCIDENT_ID}/analysis-runs` && method === "GET") {
      return json([
        {
          id: RUN_ID,
          incident_id: INCIDENT_ID,
          status: "succeeded",
          error: null,
          failure_code: null,
          failed_substep: null,
          experiment_metadata: {
            pipeline_version: "1",
            prompt_version: "1",
            model_provider: "mock",
            retrieval_strategy: "default",
            chunking_strategy: "lines",
            verifier_version: "1",
            reasoning_budget: null,
          },
          artifact_ids: [ARTIFACT_ID],
          stage_events: [],
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
          started_at: "2026-01-01T00:00:00Z",
          completed_at: "2026-01-01T00:01:00Z",
        },
      ]);
    }

    if (
      path === `/api/incidents/${INCIDENT_ID}/disputed-conclusions` &&
      method === "GET"
    ) {
      return json([]);
    }

    if (
      path === `/api/incidents/${INCIDENT_ID}/analysis-runs/${RUN_ID}/timeline` &&
      method === "GET"
    ) {
      return json([]);
    }

    if (
      path === `/api/incidents/${INCIDENT_ID}/analysis-runs/${RUN_ID}/impact` &&
      method === "GET"
    ) {
      return json([]);
    }

    if (
      path === `/api/incidents/${INCIDENT_ID}/analysis-runs/${RUN_ID}/hypotheses` &&
      method === "GET"
    ) {
      return json(hypotheses);
    }

    const reviewMatch = path.match(
      new RegExp(
        `^/api/incidents/${INCIDENT_ID}/analysis-runs/${RUN_ID}/hypotheses/([^/]+)/review$`,
      ),
    );
    if (reviewMatch && method === "POST") {
      const hypId = reviewMatch[1];
      const payload = route.request().postDataJSON() as {
        decision: "pending" | "accepted" | "rejected";
      };
      const hyp = hypotheses.find((h) => h.id === hypId);
      if (!hyp) return json({ detail: "Not found" }, 404);
      hyp.review_status = payload.decision;
      return json(hyp);
    }

    if (
      path === `/api/incidents/${INCIDENT_ID}/analysis-runs/${RUN_ID}/diagnostics` &&
      method === "GET"
    ) {
      return json({
        run_id: RUN_ID,
        total_duration_ms: 1000,
        stages: [],
        model_calls: 1,
        retrieval_traces: 1,
        token_usage: { input_tokens: 10, output_tokens: 10 },
        warnings: [],
      });
    }

    if (
      path === `/api/incidents/${INCIDENT_ID}/analysis-runs/${RUN_ID}/postmortem` &&
      method === "GET"
    ) {
      return json({
        id: "pm-1",
        run_id: RUN_ID,
        incident_title: "Conclusion draft consistency test",
        incident_severity: "sev2",
        summary: "Provisional summary",
        lessons_learned: [],
        evidence_sufficiency: "sufficient",
        evidence_gaps: [],
        next_validation_steps: [],
        conclusion_status: conclusion ? "finalized" : "provisional",
        composer_version: "1",
        timeline: [],
        impact_claims: [],
        hypotheses,
        conclusion,
        created_at: "2026-01-01T00:01:00Z",
      });
    }

    if (
      path === `/api/incidents/${INCIDENT_ID}/analysis-runs/${RUN_ID}/remediation` &&
      method === "GET"
    ) {
      return json([]);
    }

    if (
      path === `/api/incidents/${INCIDENT_ID}/analysis-runs/${RUN_ID}/evaluation` &&
      method === "GET"
    ) {
      return json(null);
    }

    if (
      path === `/api/incidents/${INCIDENT_ID}/analysis-runs/${RUN_ID}/conclusion` &&
      method === "GET"
    ) {
      if (!conclusion) return json({ detail: "Not found" }, 404);
      return json(conclusion);
    }

    if (
      path === `/api/incidents/${INCIDENT_ID}/analysis-runs/${RUN_ID}/conclusion` &&
      method === "POST"
    ) {
      const payload = route.request().postDataJSON() as {
        summary: string;
        factors: Array<{
          hypothesis_id: string;
          role: string;
          partial_support_acknowledgment?: string;
          critical_challenge_override?: string;
        }>;
        human_assumptions?: string[];
      };
      finalizePayloads.push(payload);
      const mechInput = payload.factors.find((f) => f.role === "failure_mechanism")!;
      const mechHyp = hypotheses.find((h) => h.id === mechInput.hypothesis_id)!;
      conclusion = {
        id: "conc-1",
        run_id: RUN_ID,
        incident_id: INCIDENT_ID,
        summary: payload.summary,
        finalized_by: "reviewer",
        finalized_by_display: "Reviewer",
        finalized_at: "2026-01-01T00:02:00Z",
        failure_mechanism: {
          id: "cf-1",
          role: "failure_mechanism",
          hypothesis_id: mechHyp.id,
          title: mechHyp.title,
          summary: mechHyp.summary,
          support_status: mechHyp.support_status,
          advisory_rank: mechHyp.advisory_rank,
          supporting_evidence: mechHyp.supporting_evidence,
          partial_support_acknowledgment: mechInput.partial_support_acknowledgment ?? null,
          critical_challenge_override: mechInput.critical_challenge_override ?? null,
          challenge: mechHyp.challenge,
        },
        triggers: [],
        amplifying_conditions: [],
        human_assumptions: [],
        disputed: false,
        discrepancies: [],
        supersedes: null,
        superseded_by: null,
        history: [],
        authoritative: true,
        created_at: "2026-01-01T00:02:00Z",
      };
      return json(conclusion, 201);
    }

    if (
      path ===
        `/api/incidents/${INCIDENT_ID}/analysis-runs/${RUN_ID}/conclusion/discrepancies` &&
      method === "POST"
    ) {
      const payload = route.request().postDataJSON() as { explanation: string };
      const discrepancy = {
        id: "disc-1",
        conclusion_id: "conc-1",
        run_id: RUN_ID,
        explanation: payload.explanation,
        raised_by: "reviewer",
        raised_by_display: "Reviewer",
        created_at: "2026-01-01T00:03:00Z",
      };
      if (conclusion) {
        conclusion = {
          ...conclusion,
          disputed: true,
          discrepancies: [discrepancy],
        };
      }
      return json(discrepancy, 201);
    }

    if (
      path ===
        `/api/incidents/${INCIDENT_ID}/analysis-runs/${RUN_ID}/conclusion/supersede` &&
      method === "POST"
    ) {
      const payload = route.request().postDataJSON() as {
        summary: string;
        factors: Array<{
          hypothesis_id: string;
          role: string;
          partial_support_acknowledgment?: string;
          critical_challenge_override?: string;
        }>;
        human_assumptions?: string[];
        supersedes_conclusion_id: string;
        discrepancy_id: string;
      };
      supersedePayloads.push(payload);
      const mechInput = payload.factors.find((f) => f.role === "failure_mechanism")!;
      const mechHyp = hypotheses.find((h) => h.id === mechInput.hypothesis_id)!;
      conclusion = {
        id: "conc-2",
        run_id: RUN_ID,
        incident_id: INCIDENT_ID,
        summary: payload.summary,
        finalized_by: "reviewer",
        finalized_by_display: "Reviewer",
        finalized_at: "2026-01-01T00:04:00Z",
        failure_mechanism: {
          id: "cf-2",
          role: "failure_mechanism",
          hypothesis_id: mechHyp.id,
          title: mechHyp.title,
          summary: mechHyp.summary,
          support_status: mechHyp.support_status,
          advisory_rank: mechHyp.advisory_rank,
          supporting_evidence: mechHyp.supporting_evidence,
          partial_support_acknowledgment: mechInput.partial_support_acknowledgment ?? null,
          critical_challenge_override: mechInput.critical_challenge_override ?? null,
          challenge: mechHyp.challenge,
        },
        triggers: [],
        amplifying_conditions: [],
        human_assumptions: [],
        disputed: false,
        discrepancies: [],
        supersedes: {
          id: "conc-1",
          run_id: RUN_ID,
          incident_id: INCIDENT_ID,
          summary: "Old summary",
          finalized_by: "reviewer",
          finalized_by_display: "Reviewer",
          finalized_at: "2026-01-01T00:02:00Z",
          disputed: true,
          discrepancies: [],
        },
        superseded_by: null,
        history: [
          {
            id: "conc-1",
            run_id: RUN_ID,
            incident_id: INCIDENT_ID,
            summary: "Old summary",
            finalized_by: "reviewer",
            finalized_by_display: "Reviewer",
            finalized_at: "2026-01-01T00:02:00Z",
            disputed: true,
            discrepancies: [],
          },
        ],
        authoritative: true,
        created_at: "2026-01-01T00:04:00Z",
      };
      return json(conclusion, 201);
    }

    return json({ detail: `Unhandled ${method} ${path}` }, 404);
  });

  return { finalizePayloads, supersedePayloads };
}

test("rejecting a selected hypothesis prunes it immediately and excludes it on mouse-click submit", async ({
  page,
}) => {
  const { finalizePayloads } = await setupIncidentRoutes(page, [
    {
      id: "hyp-a",
      rank: 1,
      title: "Hypothesis A",
      summary: "Connection pool exhaustion",
      review_status: "accepted",
      support_status: "supported",
    },
    {
      id: "hyp-b",
      rank: 2,
      title: "Hypothesis B",
      summary: "Upstream timeout",
      review_status: "accepted",
      support_status: "supported",
    },
  ]);

  await page.goto(`${BASE}/incidents/${INCIDENT_ID}`);

  const roleA = page.getByLabel("Causal role for Hypothesis A");
  const roleB = page.getByLabel("Causal role for Hypothesis B");
  await expect(roleA).toBeVisible();
  await expect(roleB).toBeVisible();

  await roleA.selectOption("failure_mechanism");

  // Reject Hypothesis A from its review card.
  await page.getByRole("button", { name: "Reject" }).first().click();
  await expect(roleA).toBeHidden();

  // Select Hypothesis B as failure_mechanism and fill summary.
  await roleB.selectOption("failure_mechanism");
  await page
    .getByPlaceholder(/Summarize the causal account/)
    .fill("Upstream timeout caused the 500 spike.");

  await expect(page.getByText("Choose exactly one failure mechanism.")).toBeHidden();
  const finalizeBtn = page.getByRole("button", { name: "Finalize root cause conclusion" });
  await expect(finalizeBtn).toBeEnabled();

  // Re-accepting A must not restore its previously invalidated role.
  await page.getByRole("button", { name: "Accept" }).first().click();
  await expect(roleA).toBeVisible();
  await expect(roleA).toHaveValue("none");
  await expect(page.getByText("Choose exactly one failure mechanism.")).toBeHidden();
  await expect(finalizeBtn).toBeEnabled();

  await finalizeBtn.click();
  await expect(page.getByText("finalized by human")).toBeVisible();

  expect(finalizePayloads).toHaveLength(1);
  expect(finalizePayloads[0].factors).toEqual([
    { hypothesis_id: "hyp-b", role: "failure_mechanism" },
  ]);
});

test("keyboard submission excludes rejected hypothesis and does not restore stale acknowledgment", async ({
  page,
}) => {
  const { finalizePayloads } = await setupIncidentRoutes(page, [
    {
      id: "hyp-a",
      rank: 1,
      title: "Hypothesis A",
      summary: "Partial pool hypothesis",
      review_status: "accepted",
      support_status: "partial",
    },
    {
      id: "hyp-b",
      rank: 2,
      title: "Hypothesis B",
      summary: "Upstream timeout",
      review_status: "accepted",
      support_status: "supported",
    },
  ]);

  await page.goto(`${BASE}/incidents/${INCIDENT_ID}`);

  const roleA = page.getByLabel("Causal role for Hypothesis A");
  await roleA.selectOption("failure_mechanism");
  await page
    .getByLabel("Partial-support acknowledgment for Hypothesis A")
    .fill("Stale acknowledgment that should be pruned.");

  // Reject Hypothesis A.
  await page.getByRole("button", { name: "Reject" }).first().click();
  await expect(roleA).toBeHidden();

  // Select Hypothesis B and fill summary.
  await page.getByLabel("Causal role for Hypothesis B").selectOption("failure_mechanism");
  await page
    .getByPlaceholder(/Summarize the causal account/)
    .fill("Upstream timeout caused the 500 spike.");

  // Re-accept A and verify both role and acknowledgment were pruned.
  await page.getByRole("button", { name: "Accept" }).first().click();
  await expect(roleA).toHaveValue("none");
  await roleA.selectOption("trigger");
  await expect(page.getByLabel("Partial-support acknowledgment for Hypothesis A")).toHaveValue("");
  await roleA.selectOption("none");

  const finalizeBtn = page.getByRole("button", { name: "Finalize root cause conclusion" });
  await expect(finalizeBtn).toBeEnabled();
  await finalizeBtn.focus();
  await finalizeBtn.press("Enter");

  await expect(page.getByText("finalized by human")).toBeVisible();
  expect(finalizePayloads).toHaveLength(1);
  expect(finalizePayloads[0].factors).toEqual([
    { hypothesis_id: "hyp-b", role: "failure_mechanism" },
  ]);
});

test("partial-support acknowledgment, critical-challenge override, and supersession remain enforced", async ({
  page,
}) => {
  const { finalizePayloads, supersedePayloads } = await setupIncidentRoutes(page, [
    {
      id: "hyp-p",
      rank: 1,
      title: "Partial Hypothesis",
      summary: "Partial evidence",
      review_status: "accepted",
      support_status: "partial",
    },
    {
      id: "hyp-c",
      rank: 2,
      title: "Critical Hypothesis",
      summary: "Critically challenged mechanism",
      review_status: "accepted",
      support_status: "supported",
      criticalChallenge: true,
    },
  ]);

  await page.goto(`${BASE}/incidents/${INCIDENT_ID}`);

  const finalizeBtn = page.getByRole("button", { name: "Finalize root cause conclusion" });
  await page
    .getByPlaceholder(/Summarize the causal account/)
    .fill("Mechanism summary with required qualifications.");

  // Partial support requires acknowledgment.
  const roleP = page.getByLabel("Causal role for Partial Hypothesis");
  await roleP.selectOption("failure_mechanism");
  await expect(finalizeBtn).toBeDisabled();
  await expect(
    page.getByText(/Add the required partial-support acknowledgment or critical-challenge override/),
  ).toBeVisible();
  await page
    .getByLabel("Partial-support acknowledgment for Partial Hypothesis")
    .fill("Acknowledged missing trace.");
  await expect(finalizeBtn).toBeEnabled();

  // Switch to critically challenged hypothesis as failure_mechanism.
  await roleP.selectOption("none");
  const roleC = page.getByLabel("Causal role for Critical Hypothesis");
  await roleC.selectOption("failure_mechanism");
  await expect(finalizeBtn).toBeDisabled();
  await page
    .getByLabel("Critical-challenge override for Critical Hypothesis")
    .fill("Override: metrics confirm pool saturation.");
  await expect(finalizeBtn).toBeEnabled();

  await finalizeBtn.click();
  await expect(page.getByText("finalized by human")).toBeVisible();
  expect(finalizePayloads[0].factors).toEqual([
    {
      hypothesis_id: "hyp-c",
      role: "failure_mechanism",
      critical_challenge_override: "Override: metrics confirm pool saturation.",
    },
  ]);

  // Flag discrepancy and verify supersession enforces the same rules.
  await page
    .getByPlaceholder(/Explain what is wrong with this conclusion/)
    .fill("Need to supersede with updated framing.");
  await page.getByRole("button", { name: "Flag discrepancy" }).click();
  await expect(page.getByText("Supersede this conclusion")).toBeVisible();

  const supersedeBtn = page.getByRole("button", { name: "Finalize superseding conclusion" });
  await page.getByLabel("Causal role for Critical Hypothesis").selectOption("failure_mechanism");
  await page
    .getByPlaceholder(/Summarize the causal account/)
    .fill("Superseding causal account.");
  await expect(supersedeBtn).toBeDisabled();
  await page
    .getByLabel("Critical-challenge override for Critical Hypothesis")
    .fill("Override confirmed on reinterpretation.");
  await expect(supersedeBtn).toBeEnabled();
  await supersedeBtn.click();

  await expect(page.getByText("superseding conclusion")).toBeVisible();
  expect(supersedePayloads).toHaveLength(1);
  expect(supersedePayloads[0].supersedes_conclusion_id).toBe("conc-1");
  expect(supersedePayloads[0].discrepancy_id).toBe("disc-1");
});
