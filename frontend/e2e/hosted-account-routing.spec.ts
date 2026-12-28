import { expect, test } from "@playwright/test";

test.skip(process.env.E2E_HOSTED !== "1", "Requires a hosted frontend build");

test("account switching persists at the root while an open form stays scoped to its account", async ({ page, context }) => {
  const accounts = [
    { id: "00000000-0000-4000-8000-000000000001", name: "First account" },
    { id: "00000000-0000-4000-8000-000000000002", name: "Second account" },
  ];
  const marker = (id: string) => "seenmesh-cloud-session:" + id;
  let preferred = accounts[0];
  let allowSwitch = false;
  let submittedAccount: string | undefined;
  await context.route("**/notifications?count=1", route => route.fulfill({ json: { unread: 0 } }));
  await context.route("**/api/**", async route => {
    const path = new URL(route.request().url()).pathname;
    const header = route.request().headers()["x-auth-token"];
    const account = accounts.find(a => marker(a.id) === header);
    const user = { id: preferred.id, name: "Demo User", email: "demo@example.com", role: "admin", must_change_password: false };
    if (path === "/api/auth/cloud/context") return route.fulfill({ json: { account_id: preferred.id, user } });
    if (path === "/api/auth/cloud/workspaces") return route.fulfill({ json: { workspaces: accounts } });
    if (path === "/api/auth/cloud/select") {
      expect(route.request().method()).toBe("POST");
      if (!account || !allowSwitch) return route.fulfill({ status: 403 });
      preferred = account;
      return route.fulfill({ json: user });
    }
    expect(account).toBeDefined();
    if (path === "/api/auth/workspaces") return route.fulfill({ json: [{ ...account, role: "admin", is_own: true }] });
    if (path === "/api/usage/workspace") return route.fulfill({ json: {
      managed: true, enabled: true, limits: { brands: 1 }, used: { brands: 0 }, reserved: {}, schedules: {},
    } });
    if (path === "/api/brands" && route.request().method() === "POST") {
      submittedAccount = header;
      return route.fulfill({ status: 422, json: { detail: "Test submission" } });
    }
    return route.fulfill({ json: [] });
  });

  const draft = await context.newPage();
  await draft.goto("/setup");
  await draft.getByPlaceholder("Acme Inc").fill("First account draft");
  await page.goto("/");
  await expect(page.locator('aside a[href="/profile"]')).toBeVisible();
  await expect(page.locator('aside a[href="/notifications"]')).toBeVisible();
  await page.getByRole("button", { name: "Switch workspace (current: First account)" }).click();
  const selectSecond = page.getByRole("dialog").getByRole("button", { name: "Second account" });
  await selectSecond.click();
  await expect(page.getByText("Could not switch to this workspace.")).toBeVisible();
  allowSwitch = true;
  await selectSecond.click();
  await expect(page.getByRole("button", { name: "Switch workspace (current: Second account)" })).toBeVisible();
  await expect(page).toHaveURL(/\/$/);
  await page.reload();
  await expect(page.getByRole("button", { name: "Switch workspace (current: Second account)" })).toBeVisible();
  await draft.locator('form button[type="submit"]').click();
  await expect.poll(() => submittedAccount).toBe(marker(accounts[0].id));
  expect(preferred).toBe(accounts[1]);
});

test("unauthenticated deep links carry their clean return path to hosted sign-in", async ({ page }) => {
  await page.route("**/api/auth/cloud/context", route => route.fulfill({ status: 401 }));
  await page.route(url => url.pathname === "/login", route => route.fulfill({ contentType: "text/html", body: "Login" }));
  for (const [link, expected] of [
    ["/integrations/website-data-sources#google_search_console", "/integrations/website-data-sources#google_search_console"],
    ["/integrations/ai-models", "/integrations/ai-models"],
    ["/providers?panel=search#google", "/providers?panel=search#google"],
    ["/providers#gauth=seenmesh-cloud-session:obsolete-account", "/providers"],
  ]) {
    await page.goto(link);
    await expect(page).toHaveURL(/\/login\?/);
    expect(new URL(page.url()).searchParams.get("next")).toBe(expected);
  }
});
