import { expect, test, type BrowserContext } from "@playwright/test";

const BASE = process.env.UI_BASE ?? "http://localhost:3000";

async function waitForSessionCookie(context: BrowserContext): Promise<string> {
  let sid: string | undefined;
  await expect
    .poll(async () => {
      sid = (await context.cookies()).find((c) => c.name === "pm_sid")?.value;
      return sid;
    })
    .toBeTruthy();
  return sid!;
}

test("uninitialized /bff/api/* returns 401 and delayed initial request does not overwrite session", async ({
  page,
  context,
}) => {
  const uninitialized = await page.request.get(`${BASE}/bff/api/incidents`);
  expect(uninitialized.status()).toBe(401);
  expect(uninitialized.headers()["x-postmortem-session-required"]).toBe("1");
  expect(uninitialized.headers()["set-cookie"]).toBeUndefined();
  expect(await uninitialized.json()).toEqual({
    detail: "Workspace session not initialized",
  });

  const apiSetCookies: string[] = [];
  page.on("response", (res) => {
    if (res.url().includes("/bff/api/")) {
      const setCookie = res.headers()["set-cookie"];
      if (setCookie) {
        apiSetCookies.push(`${res.url()}: ${setCookie}`);
      }
    }
  });

  let releaseScenarios!: () => void;
  const scenariosGate = new Promise<void>((resolve) => {
    releaseScenarios = resolve;
  });
  let markScenariosHandled!: () => void;
  const scenariosHandled = new Promise<void>((resolve) => {
    markScenariosHandled = resolve;
  });
  const scenariosResponse = page.waitForResponse(
    (res) => res.url().includes("/bff/api/scenarios") && res.status() === 200,
  );

  await page.route("**/bff/api/scenarios", async (route) => {
    await scenariosGate;
    await route.continue();
    markScenariosHandled();
  });

  await page.goto(`${BASE}/incidents`);
  await expect(page.getByRole("heading", { name: "Incidents" })).toBeVisible();

  const initialSid = await waitForSessionCookie(context);

  await page.getByRole("link", { name: "New incident" }).click();
  await expect(page).toHaveURL(/\/incidents\/new$/);

  const title = `Race check ${Date.now()}`;
  await page.getByLabel("Title").fill(title);
  await page.getByLabel("Summary").fill("Verify delayed initial request preserves session.");
  await page.getByRole("button", { name: "Create incident" }).click();

  await page.waitForURL(/\/incidents\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name: title })).toBeVisible();

  releaseScenarios();
  await Promise.all([scenariosHandled, scenariosResponse]);
  await page.unroute("**/bff/api/scenarios");

  await page.reload();
  await expect(page.getByRole("heading", { name: title })).toBeVisible();

  await page.getByRole("link", { name: "Back to all incidents" }).click();
  await expect(page).toHaveURL(/\/incidents$/);
  await expect(page.getByText(title)).toBeVisible();

  const finalCookies = await context.cookies();
  const finalSid = finalCookies.find((c) => c.name === "pm_sid")?.value;
  expect(finalSid).toBe(initialSid);
  expect(apiSetCookies).toEqual([]);
});

test("independent browser contexts cannot access each other's incidents", async ({
  browser,
}) => {
  const contextA = await browser.newContext();
  const contextB = await browser.newContext();

  try {
    const pageA = await contextA.newPage();
    await pageA.goto(`${BASE}/incidents/new`);

    const titleA = `Isolated A ${Date.now()}`;
    await pageA.getByLabel("Title").fill(titleA);
    await pageA.getByLabel("Summary").fill("Owned by context A.");
    await pageA.getByRole("button", { name: "Create incident" }).click();

    await pageA.waitForURL(/\/incidents\/[0-9a-f-]{36}$/);
    const incidentId = pageA.url().split("/").pop()!;
    await expect(pageA.getByRole("heading", { name: titleA })).toBeVisible();

    const pageB = await contextB.newPage();
    await pageB.goto(`${BASE}/incidents`);
    await expect(pageB.getByRole("heading", { name: "Incidents" })).toBeVisible();
    await waitForSessionCookie(contextB);
    await expect(pageB.getByText(titleA)).toBeHidden();

    const crossRead = await pageB.request.get(`${BASE}/bff/api/incidents/${incidentId}`);
    expect(crossRead.status()).toBe(404);
  } finally {
    await contextA.close();
    await contextB.close();
  }
});

test("existing pm_sid cookie does not rotate across GET, POST, PATCH, or repeat bootstrap", async ({
  page,
  context,
}) => {
  await page.goto(`${BASE}/incidents`);
  await expect(page.getByRole("heading", { name: "Incidents" })).toBeVisible();

  const initialSid = await waitForSessionCookie(context);

  const setCookiesSeen: string[] = [];
  page.on("response", (res) => {
    if (res.url().includes("/bff/")) {
      const setCookie = res.headers()["set-cookie"];
      if (setCookie) {
        setCookiesSeen.push(`${res.url()}: ${setCookie}`);
      }
    }
  });

  await page.getByRole("link", { name: "New incident" }).click();
  const title = `Stable cookie ${Date.now()}`;
  await page.getByLabel("Title").fill(title);
  await page.getByRole("button", { name: "Create incident" }).click();
  await page.waitForURL(/\/incidents\/[0-9a-f-]{36}$/);

  await page.getByLabel("Incident status").selectOption("resolved");
  await expect(page.getByLabel("Incident status")).toHaveValue("resolved");

  const repeatBootstrap = await page.request.post(`${BASE}/bff/session`);
  expect(repeatBootstrap.status()).toBe(200);
  expect(repeatBootstrap.headers()["set-cookie"]).toBeUndefined();
  expect(await repeatBootstrap.json()).toEqual({ initialized: true });

  const currentSid = (await context.cookies()).find((c) => c.name === "pm_sid")?.value;
  expect(currentSid).toBe(initialSid);
  expect(setCookiesSeen).toEqual([]);
});

test("bootstrap failure surfaces an error and recovers on retry", async ({
  page,
  context,
}) => {
  let attempts = 0;
  await page.route("**/bff/session", async (route) => {
    attempts += 1;
    if (attempts === 1) {
      await route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Session store unavailable" }),
      });
      return;
    }
    await route.continue();
  });

  await page.goto(`${BASE}/incidents`);
  await expect(page.getByRole("heading", { name: "Could not reach the backend" })).toBeVisible();

  const cookiesBeforeRetry = await context.cookies();
  expect(cookiesBeforeRetry.find((c) => c.name === "pm_sid")).toBeUndefined();

  await page.reload();
  await expect(page.getByRole("heading", { name: "Incidents" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Could not reach the backend" })).toBeHidden();

  await waitForSessionCookie(context);
});
