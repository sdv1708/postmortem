// Needs POSTMORTEM_TRAJECTORY_DIR=tests/fixtures/trajectories on the backend.
import { expect, test, type Page } from "@playwright/test";

const LIST = "**/bff/api/investigations";
const DETAIL = `${LIST}/deploy-ambiguity`;

const row = (page: Page, id: string) =>
  page.getByRole("listitem").filter({ has: page.getByRole("link", { name: id, exact: true }) });

const step = (page: Page, number: number) =>
  page.getByRole("listitem").filter({
    has: page.getByRole("heading", { name: `Step ${number}`, exact: true }),
  });

test("opens a recorded investigation and a step", async ({ page }) => {
  await page.goto("/incidents");
  await page.getByRole("link", { name: "Investigations" }).click();
  await expect(page.getByRole("heading", { name: "Investigations" })).toBeVisible();

  const concluded = row(page, "deploy-ambiguity");
  await expect(concluded).toContainText("Concluded");
  await expect(concluded).toContainText("db-pool: resource exhaustion");
  await expect(concluded).toContainText(/\d+ ms/);
  const inconclusive = row(page, "no-conclusion");
  await expect(inconclusive).toContainText("Inconclusive");
  await expect(inconclusive).toContainText("its last turn has no tool call");

  await concluded.getByRole("link").click();
  await expect(page.getByRole("heading", { name: "deploy-ambiguity" })).toBeVisible();
  const result = page.getByRole("region", { name: "Result" });
  await expect(result).toContainText("The primary connection pool had no idle connection");
  await expect(result).toContainText("resource exhaustion");
  await expect(result).toContainText("2026-05-09T14:31:08Z");
  await expect(result.getByText("db-pool.log:1", { exact: true })).toBeVisible();
  await expect(result.getByText("api-gateway.log:4", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Findings" })).toHaveCount(0);
  const totals = page.getByRole("region", { name: "Totals" });
  await expect(totals).toContainText("Steps4");
  await expect(totals).toContainText("Tool calls5 / 40");

  await expect(page.getByRole("heading", { name: /^Step \d$/ })).toHaveText([
    "Step 1",
    "Step 2",
    "Step 3",
    "Step 4",
  ]);
  const second = step(page, 2);
  const output = second.getByText("Lines 1 to 6 of 6 in db-pool.log.");
  await expect(output).toBeHidden();
  await second.getByRole("heading", { name: "Step 2" }).click();
  await expect(output).toBeVisible();
  await expect(second.getByText("source: db-pool.log")).toBeVisible();
  await expect(second.getByText("pattern: deploy")).toBeVisible();
  await expect(step(page, 3)).toContainText("rejected");
});

test("follows a causal chain to its findings", async ({ page }) => {
  await page.goto("/investigations");
  await row(page, "findings").getByRole("link").click();

  const result = page.getByRole("region", { name: "Result" });
  await expect(result).toContainText("Failure mechanismRequests waited for a connection");
  await expect(result).toContainText("Amplifying conditionThe lost cache node");
  await expect(result).toContainText("SymptomsF2");
  await expect(result).not.toContainText("Trigger");

  const pool = page.locator("#finding-F1");
  await expect(pool).not.toBeInViewport();
  await result.getByRole("link", { name: "F1" }).click();
  await expect(pool).toBeInViewport();
  await expect(pool).toContainText("The primary pool had no idle connection");
  await expect(pool).toContainText("2026-05-09T14:31:08Z to 2026-05-09T14:34:05Z");
  await expect(pool.getByText("db-pool.log:4", { exact: true })).toBeVisible();

  // The header of a small screen must not cover the heading of the first Finding.
  await page.setViewportSize({ width: 375, height: 812 });
  await result.getByRole("link", { name: "F2" }).click();
  const heading = page.locator("#finding-F2").getByRole("heading");
  await expect(heading).toBeInViewport();
  const header = await page.getByRole("banner").first().boundingBox();
  await expect
    .poll(async () => (await heading.boundingBox())!.y)
    .toBeGreaterThan(header!.y + header!.height);

  const checks = { 2: "The citation check failed", 3: "The time check failed", 5: "The order check failed" };
  for (const [number, message] of Object.entries(checks)) {
    const rejected = step(page, Number(number));
    await expect(rejected).toContainText("rejected");
    await rejected.getByRole("heading", { name: /^Step/ }).click();
    await expect(rejected).toContainText(message);
  }
});

test("marks a cause that begins after the first symptom", async ({ page }) => {
  await page.goto("/investigations/findings");
  const result = page.getByRole("region", { name: "Result" });
  await expect(result).toContainText("SymptomsF2");
  await expect(result).not.toContainText("Order not supported");

  await page.route(`${LIST}/findings`, async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.result.causal_chain.late_cause = true;
    await route.fulfill({ response, json: body });
  });
  await page.reload();
  await expect(result).toContainText("Order not supported");
});

test("folds a long output and shows an inconclusive reason", async ({ page }) => {
  await page.goto("/investigations/no-conclusion");
  await expect(page.getByRole("region", { name: "Result" })).toContainText(
    "The model stopped: its last turn has no tool call.",
  );

  const first = step(page, 1);
  await first.getByRole("heading").click();
  const lastLine = first.getByText("db-pool.log:6: ");
  await expect(first.getByText("14 of 14 matches.")).toBeVisible();
  await expect(lastLine).toHaveCount(0);
  await first.getByRole("button", { name: "Show full output (15 lines)" }).click();
  await expect(lastLine).toBeVisible();
  await first.getByRole("button", { name: "Show less" }).click();
  await expect(lastLine).toHaveCount(0);

  await step(page, 2).getByRole("heading").click();
  await expect(step(page, 2)).toContainText("This Step has no tool call");
});

test("shows a failed investigation and its attempts", async ({ page }) => {
  await page.goto("/investigations");
  const failed = row(page, "rate-limited");
  await expect(failed).toContainText("Failed");
  await expect(failed).toContainText("The model call failed. Attempts: 5.");

  await failed.getByRole("link").click();
  const result = page.getByRole("region", { name: "Result" });
  await expect(result).toContainText("Failed Investigation");
  await expect(result.getByText("rate_limited", { exact: true })).toBeVisible();

  const second = step(page, 2);
  await expect(second).toContainText("1 failed attempt");
  await second.getByRole("heading").click();
  await expect(second).toContainText("1. rate_limited: Error code: 429");
  await expect(second).toContainText("The arguments are not a JSON object");

  const last = step(page, 3);
  await last.getByRole("heading").click();
  await expect(last).toContainText("3. provider_error: Error code: 503");
  await expect(last).toContainText("The model gave no turn");
});

test("marks a call that did not run", async ({ page }) => {
  await page.route(DETAIL, async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.steps[1].results.pop();
    await route.fulfill({ response, json: body });
  });
  await page.goto("/investigations/deploy-ambiguity");

  await step(page, 2).getByRole("heading").click();
  await expect(step(page, 2)).toContainText("Not run: the Investigation ended before this call");
});

test("shows an empty state and names an unreadable file", async ({ page }) => {
  await page.route(LIST, (route) =>
    route.fulfill({ json: { investigations: [], unreadable: ["broken.json"] } }),
  );
  await page.goto("/investigations");

  await expect(page.getByText("No investigations yet")).toBeVisible();
  await expect(page.getByText("broken.json")).toBeVisible();
});

test("shows an error state and recovers with a retry", async ({ page }) => {
  let fail = true;
  await page.route(LIST, (route) =>
    fail ? route.fulfill({ status: 500, json: { detail: "disk error" } }) : route.fallback(),
  );
  await page.goto("/investigations");

  await expect(page.getByText("disk error")).toBeVisible();
  fail = false;
  await page.getByRole("button", { name: "Retry" }).click();
  await expect(row(page, "deploy-ambiguity")).toBeVisible();
});

test("says that an investigation does not exist", async ({ page }) => {
  // A proxy that does not encode the path drops the part after # and gets the list.
  await page.goto(`/investigations/${encodeURIComponent("#missing")}`);

  await expect(page.getByText("investigation not found")).toBeVisible();
  await page.getByRole("link", { name: "All investigations" }).click();
  await expect(row(page, "deploy-ambiguity")).toBeVisible();
});
