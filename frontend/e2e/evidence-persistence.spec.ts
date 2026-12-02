import { test, expect, type Page } from "@playwright/test";

const BASE = process.env.UI_BASE ?? "http://localhost:3000";
const INCIDENT_ID = "11111111-1111-4111-8111-111111111111";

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

function makeArtifact(
  id: string,
  payload: {
    source_type: MockArtifact["source_type"];
    source_name: string;
    body: string;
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
    included_in_analysis_run: false,
    created_at: "2026-12-01T12:00:00Z",
    updated_at: "2026-12-01T12:00:00Z",
    lines: rawLines.map((text, index) => ({ number: index + 1, text })),
  };
}

async function setupBaseIncidentRoutes(page: Page) {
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
        title: "Evidence persistence test incident",
        summary: "Testing evidence save and error propagation.",
        severity: "sev2",
        status: "open",
        started_at: null,
        detected_at: null,
        resolved_at: null,
        created_at: "2026-12-01T12:00:00Z",
        updated_at: "2026-12-01T12:00:00Z",
      }),
    });
  });

  await page.route(`**/bff/api/incidents/${INCIDENT_ID}/analysis-runs`, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([]),
    });
  });
}

test("preserves draft inputs and displays error on 422 for 256-char source_name", async ({
  page,
}) => {
  await setupBaseIncidentRoutes(page);
  await page.route(`**/bff/api/incidents/${INCIDENT_ID}/artifacts`, async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      });
      return;
    }
    await route.fulfill({
      status: 422,
      contentType: "application/json",
      body: JSON.stringify({
        detail: [{ msg: "String should have at most 255 characters" }],
      }),
    });
  });

  await page.goto(`${BASE}/incidents/${INCIDENT_ID}`);
  await expect(page.getByRole("heading", { name: "Evidence persistence test incident" })).toBeVisible();

  const longName = "a".repeat(256);
  await page.getByLabel("Source type").selectOption("logs");
  await page.getByLabel("Source name").fill(longName);
  await page.getByLabel("Artifact text").fill("14:28 deploy started\n14:32 api 500s spike");
  await page.getByRole("button", { name: "Add evidence" }).click();

  await expect(page.getByText("String should have at most 255 characters")).toBeVisible();
  await expect(page.getByLabel("Source type")).toHaveValue("logs");
  await expect(page.getByLabel("Source name")).toHaveValue(longName);
  await expect(page.getByLabel("Artifact text")).toHaveValue(
    "14:28 deploy started\n14:32 api 500s spike",
  );
});

test("preserves draft inputs on HTTP 500 and network abort", async ({ page }) => {
  await setupBaseIncidentRoutes(page);
  let mode: "500" | "abort" = "500";

  await page.route(`**/bff/api/incidents/${INCIDENT_ID}/artifacts`, async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      });
      return;
    }
    if (mode === "500") {
      await route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Database write failed" }),
      });
      return;
    }
    await route.abort("failed");
  });

  await page.goto(`${BASE}/incidents/${INCIDENT_ID}`);
  await expect(page.getByRole("heading", { name: "Evidence persistence test incident" })).toBeVisible();

  await page.getByLabel("Source type").selectOption("stack_trace");
  await page.getByLabel("Source name").fill("trace.log");
  await page.getByLabel("Artifact text").fill("Error: boom\n  at main.ts:10");

  await page.getByRole("button", { name: "Add evidence" }).click();
  await expect(page.getByText("Database write failed")).toBeVisible();
  await expect(page.getByLabel("Source type")).toHaveValue("stack_trace");
  await expect(page.getByLabel("Source name")).toHaveValue("trace.log");
  await expect(page.getByLabel("Artifact text")).toHaveValue("Error: boom\n  at main.ts:10");

  mode = "abort";
  await page.getByRole("button", { name: "Add evidence" }).click();
  await expect(page.getByLabel("Source type")).toHaveValue("stack_trace");
  await expect(page.getByLabel("Source name")).toHaveValue("trace.log");
  await expect(page.getByLabel("Artifact text")).toHaveValue("Error: boom\n  at main.ts:10");
});

test("reports accurate succeeded/failed counts and per-file errors on mixed bulk upload", async ({
  page,
}) => {
  await setupBaseIncidentRoutes(page);
  const stored: MockArtifact[] = [];

  await page.route(`**/bff/api/incidents/${INCIDENT_ID}/artifacts`, async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(stored),
      });
      return;
    }
    const payload = route.request().postDataJSON() as {
      source_type: MockArtifact["source_type"];
      source_name: string;
      body: string;
    };
    if (payload.source_name === "bad.log") {
      await route.fulfill({
        status: 422,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Unsupported log encoding" }),
      });
      return;
    }
    const created = makeArtifact(`art-${stored.length + 1}`, payload);
    stored.push(created);
    await route.fulfill({
      status: 201,
      contentType: "application/json",
      body: JSON.stringify(created),
    });
  });

  await page.goto(`${BASE}/incidents/${INCIDENT_ID}`);
  await expect(page.getByRole("heading", { name: "Evidence persistence test incident" })).toBeVisible();

  await page.getByLabel("Upload files").setInputFiles([
    {
      name: "ok-1.log",
      mimeType: "text/plain",
      buffer: Buffer.from("first log line"),
    },
    {
      name: "empty.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("   "),
    },
    {
      name: "bad.log",
      mimeType: "text/plain",
      buffer: Buffer.from("corrupt content"),
    },
    {
      name: "ok-2.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("second note line"),
    },
  ]);

  await expect(page.getByText("Added 2 of 4 files (2 failed).")).toBeVisible();
  await expect(page.getByText("empty.txt: File is empty")).toBeVisible();
  await expect(page.getByText("bad.log: Unsupported log encoding")).toBeVisible();
  await expect(page.getByRole("button", { name: /ok-1\.log/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /ok-2\.txt/ })).toBeVisible();
});

test("clears sourceName and body after a successful save", async ({ page }) => {
  await setupBaseIncidentRoutes(page);
  const stored: MockArtifact[] = [];

  await page.route(`**/bff/api/incidents/${INCIDENT_ID}/artifacts`, async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(stored),
      });
      return;
    }
    const payload = route.request().postDataJSON() as {
      source_type: MockArtifact["source_type"];
      source_name: string;
      body: string;
    };
    const created = makeArtifact("art-1", payload);
    stored.push(created);
    await route.fulfill({
      status: 201,
      contentType: "application/json",
      body: JSON.stringify(created),
    });
  });

  await page.goto(`${BASE}/incidents/${INCIDENT_ID}`);
  await expect(page.getByRole("heading", { name: "Evidence persistence test incident" })).toBeVisible();

  await page.getByLabel("Source type").selectOption("deployment_notes");
  await page.getByLabel("Source name").fill("deploy-v184.md");
  await page.getByLabel("Artifact text").fill("Deployed v184 at 14:28");
  await page.getByRole("button", { name: "Add evidence" }).click();

  await expect(page.getByRole("button", { name: /deploy-v184\.md/ })).toBeVisible();
  await expect(page.getByLabel("Source name")).toHaveValue("");
  await expect(page.getByLabel("Artifact text")).toHaveValue("");
});

test("clears draft, shows saved artifact, and surfaces refresh error when GET fails after POST", async ({
  page,
}) => {
  await setupBaseIncidentRoutes(page);
  let getCount = 0;

  await page.route(`**/bff/api/incidents/${INCIDENT_ID}/artifacts`, async (route) => {
    if (route.request().method() === "GET") {
      getCount += 1;
      if (getCount === 1) {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify([]),
        });
        return;
      }
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Upstream timeout" }),
      });
      return;
    }

    const payload = route.request().postDataJSON() as {
      source_type: MockArtifact["source_type"];
      source_name: string;
      body: string;
    };
    const created = makeArtifact("art-saved-1", payload);
    await route.fulfill({
      status: 201,
      contentType: "application/json",
      body: JSON.stringify(created),
    });
  });

  await page.goto(`${BASE}/incidents/${INCIDENT_ID}`);
  await expect(page.getByRole("heading", { name: "Evidence persistence test incident" })).toBeVisible();

  await page.getByLabel("Source type").selectOption("logs");
  await page.getByLabel("Source name").fill("api-errors.log");
  await page.getByLabel("Artifact text").fill("14:32 api 500s spike");
  await page.getByRole("button", { name: "Add evidence" }).click();

  await expect(page.getByLabel("Source name")).toHaveValue("");
  await expect(page.getByLabel("Artifact text")).toHaveValue("");
  await expect(page.getByRole("button", { name: /api-errors\.log/ })).toBeVisible();
  await expect(page.getByRole("cell", { name: "14:32 api 500s spike" })).toBeVisible();
  await expect(
    page.getByText('Saved "api-errors.log", but failed to refresh the evidence list: Upstream timeout'),
  ).toBeVisible();
});

test("switching artifacts keeps Replace evidence disabled and isolates unsaved drafts", async ({
  page,
}) => {
  const first = makeArtifact("art-1", {
    source_type: "logs",
    source_name: "first.log",
    body: "line 1 from first",
  });
  const second = makeArtifact("art-2", {
    source_type: "deployment_notes",
    source_name: "second.md",
    body: "line 1 from second",
  });

  await setupBaseIncidentRoutes(page);
  await page.route(`**/bff/api/incidents/${INCIDENT_ID}/artifacts`, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([first, second]),
    });
  });

  await page.goto(`${BASE}/incidents/${INCIDENT_ID}`);
  await expect(page.getByRole("button", { name: /first\.log/ })).toBeVisible();

  const replaceButton = page.getByRole("button", { name: "Replace evidence" });
  const replaceTextarea = page.getByLabel("Replacement text");

  await expect(replaceButton).toBeDisabled();
  await expect(replaceTextarea).toHaveValue("line 1 from first");

  // Switch to the second artifact without editing — must stay clean and disabled immediately.
  await page.getByRole("button", { name: /second\.md/ }).click();
  await expect(replaceButton).toBeDisabled();
  await expect(replaceTextarea).toHaveValue("line 1 from second");
  await expect(page.getByText("Unsaved changes")).toBeHidden();

  // Edit second, switch back to first — first must remain clean and disabled.
  await replaceTextarea.fill("line 1 from second\nunsaved edit");
  await expect(replaceButton).toBeEnabled();
  await page.getByRole("button", { name: /first\.log/ }).click();
  await expect(replaceButton).toBeDisabled();
  await expect(replaceTextarea).toHaveValue("line 1 from first");
});
