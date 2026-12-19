import { test, expect } from "@playwright/test";
import type { Readable } from "node:stream";

const BASE = process.env.UI_BASE ?? "http://localhost:3000";

async function streamToString(stream: Readable | null): Promise<string> {
  if (!stream) return "";
  const chunks: Buffer[] = [];
  for await (const chunk of stream) {
    chunks.push(Buffer.from(chunk));
  }
  return Buffer.concat(chunks).toString("utf-8");
}

test("create incident and view it in the workflow hub", async ({ page }) => {
  await page.goto(`${BASE}/incidents`);
  await expect(page.getByRole("heading", { name: "Incidents" })).toBeVisible();

  await page.getByRole("link", { name: "New incident" }).click();
  await expect(page).toHaveURL(/\/incidents\/new$/);

  const title = `Deploy spike ${Date.now()}`;
  await page.getByLabel("Title").fill(title);
  await page.getByLabel("Severity").selectOption("sev2");
  await page.getByLabel("Summary").fill("API 500s climbing after the 14:28 deploy.");
  await page.getByRole("button", { name: "Create incident" }).click();

  await page.waitForURL(/\/incidents\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name: title })).toBeVisible();
  await expect(page.getByText("sev2")).toBeVisible();
  await expect(page.getByText("API 500s climbing after the 14:28 deploy.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Evidence", exact: true })).toBeVisible();

  await page.getByLabel("Source type").selectOption("logs");
  await page.getByLabel("Source name").fill("api-errors.log");
  await page.getByLabel("Artifact text").fill("14:28 deploy started\n14:32 api 500s spike");
  await page.getByRole("button", { name: "Add evidence" }).click();
  await expect(page.getByRole("button", { name: /api-errors\.log/ })).toBeVisible();
  await expect(page.getByRole("rowheader", { name: "1" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "14:28 deploy started" })).toBeVisible();
  await expect(page.getByRole("rowheader", { name: "2" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "14:32 api 500s spike" })).toBeVisible();

  // The upload input stays disabled until the add-evidence mutation settles, and a
  // file picked while it is disabled is ignored.
  await expect(page.getByLabel("Upload files")).toBeEnabled();
  await page.getByLabel("Upload files").setInputFiles({
    name: "deploy-notes.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("deploy v184 released\nrollback prepared"),
  });
  await expect(page.getByLabel("Source name")).toHaveValue("deploy-notes.txt");
  await expect(page.getByLabel("Artifact text")).toHaveValue("deploy v184 released\nrollback prepared");

  await expect(page.getByRole("heading", { name: "Analysis runs", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Postmortem" })).toBeVisible();

  await expect(page.getByRole("heading", { name: "No analysis runs yet" })).toBeVisible();
  await page.getByRole("button", { name: "Start analysis run" }).click();
  await expect(page.getByRole("heading", { name: "No analysis runs yet" })).toBeHidden();

  for (const stage of [
    "Normalizing evidence",
    "Extracting incident facts",
    "Analyzing causal hypotheses",
    "Verifying citations",
    "Drafting postmortem",
    "Flagging unsupported claims",
  ]) {
    await expect(page.getByText(stage, { exact: true })).toBeVisible();
  }

  await expect(page.getByText("succeeded", { exact: true })).toBeVisible();

  // Time-only evidence keeps its inferred timestamp label.
  await expect(page.getByText(/Timeline candidates/)).toBeVisible();
  await expect(page.getByText("api-errors.log:2")).toBeVisible();
  await expect(page.getByText("inferred").first()).toBeVisible();
  await expect(page.getByRole("img", { name: /Citation verified/ }).first()).toBeVisible();
  const citedSnippet = "14:32 api 500s spike";
  const citation = page.getByRole("button", { name: /api-errors\.log:2/ });
  await expect(citation).toContainText(citedSnippet);
  await citation.click();
  await expect(page.getByRole("rowheader", { name: "2" })).toHaveClass(/bg-amber-100/);
  await expect(page.getByRole("cell", { name: citedSnippet })).toHaveClass(/bg-amber-50/);

  await expect(page.getByRole("button", { name: "Export clean" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Export audit" })).toBeVisible();

  await page.getByRole("button", { name: "api-errors.log Logs 2 lines" }).click();
  await expect(page.getByText("Locked · in analysis")).toBeVisible();
  // `exact` keeps the artifact's Delete apart from the page's "Delete incident".
  await expect(page.getByRole("button", { name: "Delete", exact: true })).toBeDisabled();

  await page.getByLabel("Incident status").selectOption("resolved");
  await expect(page.getByLabel("Incident status")).toHaveValue("resolved");
  await page.reload();
  await expect(page.getByLabel("Incident status")).toHaveValue("resolved");

  await page.getByRole("link", { name: "Back to all incidents" }).click();
  await expect(page).toHaveURL(/\/incidents$/);
  await expect(page.getByText(title)).toBeVisible();
});

test("create incident and delete it from the detail page", async ({ page }) => {
  await page.goto(`${BASE}/incidents/new`);

  const title = `Discarded incident ${Date.now()}`;
  await page.getByLabel("Title").fill(title);
  await page.getByLabel("Summary").fill("Created only to verify deletion.");
  await page.getByRole("button", { name: "Create incident" }).click();

  await page.waitForURL(/\/incidents\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name: title })).toBeVisible();

  page.once("dialog", async (dialog) => {
    expect(dialog.message()).toContain(title);
    await dialog.accept();
  });
  await page.getByRole("button", { name: "Delete incident" }).click();

  await expect(page).toHaveURL(/\/incidents$/);
  await expect(page.getByText(title)).toBeHidden();
});

test("seed the canonical demo scenario and review its multi-hypothesis postmortem", async ({
  page,
}) => {
  await page.goto(`${BASE}/incidents`);

  await expect(
    page.getByRole("heading", { name: "Seed a synthetic incident" }),
  ).toBeVisible();
  // Select by scenario title so fixture order can change.
  const deployCard = page
    .getByRole("listitem")
    .filter({ hasText: "Ambiguous deploy-related API error spike" });
  await deployCard.getByRole("button", { name: "Seed demo scenario" }).click();

  await page.waitForURL(/\/incidents\/[0-9a-f-]{36}$/);
  await expect(
    page.getByRole("heading", { name: "Ambiguous deploy-related API error spike" }),
  ).toBeVisible();
  await expect(page.getByText("succeeded", { exact: true })).toBeVisible();

  await expect(page.getByText(/RCA hypotheses · 3/)).toBeVisible();
  await expect(
    page.getByText("Deploy v184 connection-pool refactor regressed connection handling"),
  ).toBeVisible();
  await expect(page.getByRole("img", { name: /Citation verified/ }).first()).toBeVisible();

  // The replay adds a candidate during expansion.
  await expect(
    page.getByText("Cache-node eviction shifted read load onto the primary database"),
  ).toBeVisible();
  await expect(page.getByText("added by falsifier").first()).toBeVisible();

  await expect(page.getByText(/Review findings · unsupported · 1/)).toBeVisible();

  await expect(page.getByText("Stress test").first()).toBeVisible();
  await expect(page.getByText("material challenge").first()).toBeVisible();
  await expect(page.getByText("critical challenge").first()).toBeVisible();
  await expect(
    page.getByText(/max_connections unchanged at 40/),
  ).toBeVisible();
  await expect(page.getByText("What's missing").first()).toBeVisible();
  await expect(page.getByText("Ways to test this").first()).toBeVisible();
  await expect(
    page.getByRole("button", { name: /deploy-notes\.md:4/ }).first(),
  ).toBeVisible();

  await expect(page.getByText("How the agent ranked this").first()).toBeVisible();
  await expect(page.getByText("plausibility #1").first()).toBeVisible();

  await expect(page.getByRole("button", { name: "Export clean" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Export audit" })).toBeVisible();

  await page.getByRole("button", { name: /Run diagnostics/ }).click();
  await expect(page.getByText(/Model calls ·/)).toBeVisible();
  await expect(page.getByText(/Retrieval traces ·/)).toBeVisible();
  await expect(page.getByText("Builder").first()).toBeVisible();
  await expect(page.getByText("Falsifier").first()).toBeVisible();
  await expect(page.getByText(/cited/).first()).toBeVisible();
  await expect(page.getByText("Structured outcome").first()).toBeVisible();

  await expect(
    page.getByRole("heading", { name: "Draft: Root cause not finalized" }),
  ).toBeVisible();
  await expect(
    page.getByText(/This is an automated provisional postmortem/),
  ).toBeVisible();

  const download = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Export clean" }).click(),
  ]).then(([d]) => d);
  const stream = await download.createReadStream();
  const exported = await streamToString(stream);
  expect(exported).toContain("Draft: Root cause not finalized");
  expect(exported).toContain("**Status:** provisional");

  // Accepting a hypothesis and finalizing a cause are separate reviewer actions.
  await page.getByRole("button", { name: "Accept", exact: true }).first().click();
  const roleSelect = page.getByLabel(/Causal role for Deploy v184/);
  await expect(roleSelect).toBeVisible();
  await roleSelect.selectOption("failure_mechanism");
  await page
    .getByPlaceholder(/Summarize the causal account/)
    .fill("The v184 connection-pool refactor regressed connection handling.");
  await page
    .getByLabel("Human assumptions")
    .fill("The on-call likely restarted the service manually before the rollback.");
  await page.getByRole("button", { name: "Finalize root cause conclusion" }).click();

  await expect(page.getByText("finalized by human")).toBeVisible();
  await expect(
    page.getByText("The v184 connection-pool refactor regressed connection handling."),
  ).toBeVisible();
  await expect(page.getByText("not evidence-backed")).toBeVisible();
  await expect(
    page.getByText("The on-call likely restarted the service manually before the rollback."),
  ).toBeVisible();
  await expect(page.getByText("Failure mechanism").first()).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Draft: Root cause not finalized" }),
  ).toBeHidden();

  const finalizedDownload = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Export clean" }).click(),
  ]).then(([d]) => d);
  const finalizedMarkdown = await streamToString(await finalizedDownload.createReadStream());
  expect(finalizedMarkdown).toContain("## Root Cause Conclusion");
  expect(finalizedMarkdown).toContain("**Status:** finalized");
  expect(finalizedMarkdown).not.toContain("Draft: Root cause not finalized");
  expect(finalizedMarkdown).toContain("Human assumptions (not evidence-backed):");
  expect(finalizedMarkdown).toContain(
    "The on-call likely restarted the service manually before the rollback.",
  );

  await expect(page.getByText(/Remediation review ·/)).toBeVisible();
  const remediationLink = page.getByLabel(/Accept link target/).first();
  await expect(remediationLink).toBeVisible();
  // The first option is a placeholder.
  await remediationLink.selectOption({ index: 1 });
  await page.getByRole("button", { name: "Accept proposal" }).first().click();
  // The decision records the acting principal. The e2e stack runs with dev bypass,
  // whose default principal id is "single-user" (backend/postmortem/config.py).
  await expect(page.getByText(/Decided by single-user/).first()).toBeVisible();

  const remediationClean = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Export clean" }).click(),
  ]).then(([d]) => d);
  const remediationCleanMarkdown = await streamToString(await remediationClean.createReadStream());
  expect(remediationCleanMarkdown).toContain("## Remediation");

  const remediationAudit = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Export audit" }).click(),
  ]).then(([d]) => d);
  const remediationAuditMarkdown = await streamToString(
    await remediationAudit.createReadStream(),
  );
  expect(remediationAuditMarkdown).toContain("**Accepted:**");

  await page
    .getByPlaceholder(/Explain what is wrong with this conclusion/)
    .fill("The cited deploy postdates the error spike by several minutes.");
  await page.getByRole("button", { name: "Flag discrepancy" }).click();

  await expect(
    page.getByRole("heading", { name: "Disputed — returned to unresolved review" }),
  ).toBeVisible();
  await expect(
    page.getByText("The cited deploy postdates the error spike by several minutes."),
  ).toBeVisible();
  await expect(
    page.getByText("The v184 connection-pool refactor regressed connection handling."),
  ).toBeVisible();

  // The audit export preserves the disputed account.
  const disputedClean = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Export clean" }).click(),
  ]).then(([d]) => d);
  const disputedCleanMarkdown = await streamToString(await disputedClean.createReadStream());
  expect(disputedCleanMarkdown).toContain("**Status:** disputed");
  expect(disputedCleanMarkdown).toContain("Disputed conclusion.");
  expect(disputedCleanMarkdown).toContain("withheld from this clean export");
  expect(disputedCleanMarkdown).not.toContain(
    "The v184 connection-pool refactor regressed connection handling.",
  );

  const disputedAudit = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Export audit" }).click(),
  ]).then(([d]) => d);
  const disputedAuditMarkdown = await streamToString(await disputedAudit.createReadStream());
  expect(disputedAuditMarkdown).toContain("**Recorded discrepancies:**");
  expect(disputedAuditMarkdown).toContain(
    "The cited deploy postdates the error spike by several minutes.",
  );
  expect(disputedAuditMarkdown).toContain(
    "The v184 connection-pool refactor regressed connection handling.",
  );
});

test("supersede a disputed conclusion with a reinterpretation", async ({ page }) => {
  await page.goto(`${BASE}/incidents`);
  const deployCard = page
    .getByRole("listitem")
    .filter({ hasText: "Ambiguous deploy-related API error spike" });
  await deployCard.getByRole("button", { name: "Seed demo scenario" }).click();

  await page.waitForURL(/\/incidents\/[0-9a-f-]{36}$/);
  await expect(page.getByText("succeeded", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Accept", exact: true }).first().click();
  await page.getByLabel(/Causal role for Deploy v184/).selectOption("failure_mechanism");
  await page
    .getByPlaceholder(/Summarize the causal account/)
    .fill("The v184 connection-pool refactor regressed connection handling.");
  await page.getByRole("button", { name: "Finalize root cause conclusion" }).click();
  await expect(page.getByText("finalized by human")).toBeVisible();

  await page
    .getByPlaceholder(/Explain what is wrong with this conclusion/)
    .fill("The cited deploy postdates the error spike by several minutes.");
  await page.getByRole("button", { name: "Flag discrepancy" }).click();
  await expect(
    page.getByRole("heading", { name: "Disputed — returned to unresolved review" }),
  ).toBeVisible();

  // Resolve the dispute by reinterpreting the same run.
  await expect(page.getByText("Supersede this conclusion")).toBeVisible();
  await page.getByLabel(/Causal role for Deploy v184/).selectOption("failure_mechanism");
  await page
    .getByPlaceholder(/Summarize the causal account/)
    .fill("On review, the deploy is the trigger; pool exhaustion is the mechanism.");
  await page.getByRole("button", { name: "Finalize superseding conclusion" }).click();

  await expect(page.getByText("superseding conclusion")).toBeVisible();
  await expect(
    page.getByText("On review, the deploy is the trigger; pool exhaustion is the mechanism."),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Disputed — returned to unresolved review" }),
  ).toBeHidden();
  await expect(page.getByText(/Superseding chain ·/)).toBeVisible();

  const supersededClean = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Export clean" }).click(),
  ]).then(([d]) => d);
  const supersededCleanMarkdown = await streamToString(await supersededClean.createReadStream());
  expect(supersededCleanMarkdown).toContain("**Status:** finalized");
  expect(supersededCleanMarkdown).toContain(
    "On review, the deploy is the trigger; pool exhaustion is the mechanism.",
  );
  expect(supersededCleanMarkdown).toContain("Supersedes an earlier disputed conclusion");
});

test("supersede a disputed conclusion from a new analysis run", async ({ page }) => {
  await page.goto(`${BASE}/incidents`);
  const deployCard = page
    .getByRole("listitem")
    .filter({ hasText: "Ambiguous deploy-related API error spike" });
  await deployCard.getByRole("button", { name: "Seed demo scenario" }).click();
  await page.waitForURL(/\/incidents\/[0-9a-f-]{36}$/);
  await expect(page.getByText("succeeded", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Accept", exact: true }).first().click();
  await page.getByLabel(/Causal role for Deploy v184/).selectOption("failure_mechanism");
  await page
    .getByPlaceholder(/Summarize the causal account/)
    .fill("The v184 connection-pool refactor regressed connection handling.");
  await page.getByRole("button", { name: "Finalize root cause conclusion" }).click();
  await expect(page.getByText("finalized by human")).toBeVisible();
  await page
    .getByPlaceholder(/Explain what is wrong with this conclusion/)
    .fill("Need new evidence: the deploy timing does not line up.");
  await page.getByRole("button", { name: "Flag discrepancy" }).click();
  await expect(
    page.getByRole("heading", { name: "Disputed — returned to unresolved review" }),
  ).toBeVisible();

  await page.getByRole("button", { name: "Start analysis run" }).click();
  await expect(page.getByText("succeeded", { exact: true })).toHaveCount(2, {
    timeout: 90_000,
  });

  // The second run can resolve a dispute on the first.
  const targetSelect = page.getByLabel("Conclusion target");
  await expect(targetSelect).toBeVisible();
  await expect(
    targetSelect.getByRole("option", { name: /Supersede disputed conclusion/ }),
  ).toHaveCount(1);

  await targetSelect.selectOption({ index: 1 });
  const newRunCard = page
    .locator("li")
    .filter({ has: page.getByLabel("Conclusion target") })
    .first();
  await expect(
    newRunCard.getByRole("button", { name: "Finalize superseding conclusion" }),
  ).toBeVisible();
});

test("run the evaluation suite and review the deterministic dashboard", async ({ page }) => {
  await page.goto(`${BASE}/evaluations`);
  await expect(page.getByRole("heading", { name: "Evaluations" })).toBeVisible();

  await page.getByRole("button", { name: "Run all evaluations" }).click();

  await expect(
    page.getByRole("button", { name: /Ambiguous deploy-related API error spike/ }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: /Checkout failures from a degraded payments provider/ }),
  ).toBeVisible();
  const configDriftCard = page.getByRole("button", {
    name: /Latency spike from a drifted cache configuration/,
  });
  await expect(configDriftCard).toBeVisible();

  await configDriftCard.click();

  await expect(page.getByText("passing").first()).toBeVisible();
  await expect(page.getByText(/\d+\/\d+ verified/).first()).toBeVisible();
  // The offline run has no judge score.
  await expect(page.getByText("not scored (no model)").first()).toBeVisible();

  await page.getByRole("button", { name: "Explain checks" }).first().click();
  await expect(page.getByText("citation_integrity").first()).toBeVisible();
});

test("seed the insufficient-evidence scenario and see a refusal, not a confident postmortem", async ({
  page,
}) => {
  await page.goto(`${BASE}/incidents`);
  await expect(
    page.getByRole("heading", { name: "Seed a synthetic incident" }),
  ).toBeVisible();

  const refusalCard = page
    .getByRole("listitem")
    .filter({ hasText: "Insufficient evidence for confident postmortem" });
  await refusalCard.getByRole("button", { name: "Seed demo scenario" }).click();

  await page.waitForURL(/\/incidents\/[0-9a-f-]{36}$/);
  await expect(page.getByText("succeeded", { exact: true })).toBeVisible();

  await expect(
    page.getByText("Insufficient evidence — no confident root cause asserted"),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Draft: Root cause not finalized" }),
  ).toBeVisible();
  await expect(page.getByText("Suggested next evidence")).toBeVisible();
  await expect(
    page.getByText(/Collect timestamped logs spanning the incident window/),
  ).toBeVisible();
  await expect(page.getByText(/RCA hypotheses ·/)).toBeHidden();
  await expect(page.getByRole("button", { name: /sparse-notes\.md/ })).toBeVisible();
});

test("home page links into the incident list", async ({ page }) => {
  await page.goto(BASE);
  await page.getByRole("link", { name: "View incidents" }).click();
  await expect(page).toHaveURL(/\/incidents$/);
  // `exact` keeps the page title apart from the "No incidents yet" empty state.
  await expect(page.getByRole("heading", { name: "Incidents", exact: true })).toBeVisible();
});

test("timeline preserves explicit offsets across precisions and flags malformed zones", async ({
  page,
}) => {
  await page.goto(`${BASE}/incidents/new`, { waitUntil: "networkidle" });

  const title = `Timezone offset ordering ${Date.now()}`;
  await page.getByLabel("Title").fill(title);
  await page.getByLabel("Severity").selectOption("sev2");
  await page.getByLabel("Summary").fill("Verify PM-007 offset normalization and malformed zone handling.");
  await page.getByRole("button", { name: "Create incident" }).click();

  await page.waitForURL(/\/incidents\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name: title })).toBeVisible();

  const logBody = [
    "2026-05-09T14:28+02:00 deploy started",
    "2026-05-09T14:28+25:00 malformed offset alert",
    "2026-05-09T07:15:30-05:00 preflight check passed",
    "2026-05-09T14:28:31+02:00 canary verified",
    "2026-05-09T07:20-05:30 queue drained",
    "2026-05-09T14:28:31BADZONE unknown zone log",
  ].join("\n");

  await page.getByLabel("Source type").selectOption("logs");
  await page.getByLabel("Source name").fill("mixed-offsets.log");
  await page.getByLabel("Artifact text").fill(logBody);
  await page.getByRole("button", { name: "Add evidence" }).click();
  await expect(page.getByRole("button", { name: /mixed-offsets\.log/ })).toBeVisible();

  await page.getByRole("button", { name: "Start analysis run" }).click();
  await expect(page.getByText("succeeded", { exact: true })).toBeVisible();

  const timelineToggle = page.getByRole("button", { name: /Timeline candidates · 6/ });
  await expect(timelineToggle).toBeVisible();

  const rows = timelineToggle.locator("xpath=following-sibling::ol[1]/li");
  await expect(rows).toHaveCount(6);

  // 1. Second-precision negative offset: 07:15:30-05:00 -> 12:15:30Z
  await expect(rows.nth(0)).toContainText("2026-05-09T12:15:30Z");
  await expect(rows.nth(0)).toContainText("preflight check passed");
  await expect(rows.nth(0)).not.toContainText("inferred");

  // 2. Minute-precision positive offset: 14:28+02:00 -> 12:28:00Z (not 14:28:00Z)
  await expect(rows.nth(1)).toContainText("2026-05-09T12:28:00Z");
  await expect(rows.nth(1)).not.toContainText("2026-05-09T14:28:00Z");
  await expect(rows.nth(1)).toContainText("deploy started");
  await expect(rows.nth(1)).not.toContainText("inferred");

  // 3. Second-precision positive offset: 14:28:31+02:00 -> 12:28:31Z
  await expect(rows.nth(2)).toContainText("2026-05-09T12:28:31Z");
  await expect(rows.nth(2)).toContainText("canary verified");
  await expect(rows.nth(2)).not.toContainText("inferred");

  // 4. Minute-precision negative offset: 07:20-05:30 -> 12:50:00Z
  await expect(rows.nth(3)).toContainText("2026-05-09T12:50:00Z");
  await expect(rows.nth(3)).toContainText("queue drained");
  await expect(rows.nth(3)).not.toContainText("inferred");

  // 5. Out-of-range numeric offset: surfaced as uncertain with original spelling preserved
  await expect(rows.nth(4)).toContainText("2026-05-09T14:28+25:00");
  await expect(rows.nth(4)).toContainText("inferred");
  await expect(rows.nth(4)).toContainText("malformed offset alert");
  await expect(rows.nth(4)).not.toContainText("2026-05-09T14:28:00Z");

  // 6. Malformed zone suffix: surfaced as uncertain with original spelling preserved
  await expect(rows.nth(5)).toContainText("2026-05-09T14:28:31BADZONE");
  await expect(rows.nth(5)).toContainText("inferred");
  await expect(rows.nth(5)).toContainText("unknown zone log");
  await expect(rows.nth(5)).not.toContainText("2026-05-09T14:28:31Z");

  // Verify the exported audit Markdown preserves UTC conversions and original malformed spellings.
  const auditDownload = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Export audit" }).click(),
  ]).then(([d]) => d);
  const auditMarkdown = await streamToString(await auditDownload.createReadStream());
  expect(auditMarkdown).toContain("2026-05-09T12:15:30Z");
  expect(auditMarkdown).toContain("2026-05-09T12:28:00Z");
  expect(auditMarkdown).toContain("2026-05-09T12:28:31Z");
  expect(auditMarkdown).toContain("2026-05-09T12:50:00Z");
  expect(auditMarkdown).toContain("2026-05-09T14:28+25:00");
  expect(auditMarkdown).toContain("2026-05-09T14:28:31BADZONE");
  expect(auditMarkdown).not.toContain("2026-05-09T14:28:00Z");
});
