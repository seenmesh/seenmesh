import { readFile } from "node:fs/promises";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { chooseColumnOption, openColumnFilter } from "./table-filters";

const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aZfoAAAAASUVORK5CYII=", "base64");

const mockreal = { id: "mockreal-id", slug: "mockreal", website_url: "https://mockreal.com/", name: "MockReal", brand_name: "MockReal", description: "Practice interviews with confidence", brand_aliases: [], settings: {}, default_language: "en", default_country: "US", created_at: "2026-01-01T00:00:00Z" };
const hirelala = { ...mockreal, id: "hirelala-id", slug: "hirelala", name: "Hirelala", brand_name: "Hirelala", description: "Find your next opportunity" };
const admin = { id: "admin-id", name: "Gary", email: "gary@example.com", role: "admin", is_active: true, must_change_password: false, last_login_at: null, created_at: "2026-01-01T00:00:00Z" };
const person = { ...admin, id: "person-id", name: "Alex", email: "alex@example.com", role: "member" };
const member = (role: string) => ({ user_id: person.id, name: person.name, email: person.email, role, user_role: "member", effective_role: role, is_active: true, added_at: admin.created_at });

async function mockApp(page: Page, options: { empty?: boolean; viewer?: boolean; owner?: boolean; role?: "owner" | "editor" | "viewer"; active?: number; mail?: boolean } = {}) {
  let invitations: { id: string; email: string }[] = [];
  let brands = options.empty ? [] : [{ ...mockreal, logo_version: null as string | null }, { ...hirelala, logo_version: null as string | null }];
  const deletedBrands: typeof brands = [];
  const deletedAt = new Date();
  const purgeAt = new Date(deletedAt.getTime() + 7 * 86400_000);
  const feedsByBrand = new Map<string, { feeds: string[]; google_news: boolean }>();
  let logoVersion = 0;
  let displayName = "Test account";
  const users = [admin, person];
  const members: Record<string, ReturnType<typeof member>[]> = {
    [mockreal.id]: [member(options.role ?? (options.viewer ? "viewer" : "owner"))], [hirelala.id]: [member("viewer")],
  };
  const requests: { path: string; method: string; body: any }[] = [];
  await page.addInitScript(({ user, rememberedId }) => {
    if (localStorage.getItem("seenmesh-app")) return;
    localStorage.setItem("seenmesh-app", JSON.stringify({ state: { token: "test-token", user, brandId: rememberedId, theme: "light" }, version: 0 }));
  }, { user: options.viewer || options.owner || options.role ? person : admin, rememberedId: mockreal.id });
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(/^\/api/, "");
    const method = request.method();
    const body = request.headers()["content-type"]?.includes("multipart/form-data") ? null : request.postDataJSON();
    requests.push({ path, method, body });
    let data: any = [];
    if (path === "/meta") data = { auth_required: true };
    else if (path === "/auth/logout") { await route.fulfill({ status: 204 }); return; }
    else if (path.endsWith("/chat/conversations") && method === "POST") data = { id: "conversation-1", title: "New chat", updated_at: admin.created_at };
    else if (path === "/auth/login") data = { token: "viewer-token", user: person };
    else if (path === "/workspace") {
      if (method === "PATCH") displayName = body.display_name;
      data = { display_name: displayName };
    }
    else if (path === "/usage/workspace") data = {
      managed: false, enabled: true, limits: {}, used: { brands: brands.length, checks: 37 }, reserved: {}, schedules: {},
    };
    else if (path === "/auth/workspaces" && request.headers()["x-auth-token"] === "viewer-token") {
      data = [{ id: "viewer", is_own: true, role: person.role, name: person.name, can_manage_system_settings: false }];
    }
    else if (path === "/auth/workspaces" && !options.viewer && !options.owner && !options.role) {
      data = [{ id: "own", is_own: true, role: "admin", name: admin.name, can_manage_system_settings: true }];
    }
    else if (path === "/auth/me") data = options.viewer || options.owner || options.role ? person : admin;
    else if (path === "/brands") {
      if (method === "POST") {
        const created = { ...mockreal, ...body, logo_version: null, id: "new-id", slug: "new-brand" };
        brands = [...brands, created];
        data = created;
      } else data = request.headers()["x-auth-token"] === "viewer-token" ? brands.filter((p) => p.id === hirelala.id) : brands;
    } else if (path === "/brands/deleted") {
      data = deletedBrands.map(({ id, name, brand_name }) => ({
        id, name, brand_name, deleted_at: deletedAt.toISOString(), purge_at: purgeAt.toISOString(),
      }));
    } else if (method === "DELETE" && /^\/brands\/[^/]+$/.test(path)) {
      const id = path.split("/")[2];
      deletedBrands.push(...brands.filter(b => b.id === id));
      brands = brands.filter(b => b.id !== id);
      return route.fulfill({ status: 204 });
    } else if (method === "POST" && /^\/brands\/[^/]+\/restore$/.test(path)) {
      const index = deletedBrands.findIndex(b => b.id === path.split("/")[2]);
      if (index < 0) return route.fulfill({ status: 404, json: { detail: "Brand not found" } });
      brands.push(...deletedBrands.splice(index, 1));
      return route.fulfill({ status: 204 });
    } else if (path.endsWith("/marketing/profile")) {
      data = { fields: {}, kit: {}, approved_at: null, suggestions: {}, has_logo: false };
    } else if (path.endsWith("/marketing/placements")) {
      data = { placements: [], opportunities: [], has_referrals: false };
    } else if (path.endsWith("/marketing/research")) {
      data = { groups: [], questions: [] };
    } else if (path.endsWith("/marketing/results")) {
      data = { days: 0, publications: [], ga4: false, event: "" };
    } else if (path.endsWith("/marketing/launch")) {
      data = null;
    } else if (path.endsWith("/content/writers")) {
      data = { writers: [] };
    } else if (path.endsWith("/rss")) {
      const brand = brands.find(p => path.includes(p.id))!;
      if (method === "PUT") feedsByBrand.set(brand.id, body);
      data = { feeds: [], google_news: false, ...feedsByBrand.get(brand.id), google_news_terms: [brand.name, "Rival"],
        legacy_feeds: brand.id === mockreal.id && !feedsByBrand.has(brand.id) ? ["https://example.org/legacy"] : [] };
    } else if (path.endsWith("/logo")) {
      const brand = brands.find((p) => path.includes(p.id))!;
      if (method === "GET") {
        await route.fulfill({ contentType: "image/png", body: PNG }); return;
      }
      brand.logo_version = method === "DELETE" ? null : String(++logoVersion);
      data = brand;
    } else if (path === "/users") {
      if (method === "POST") {
        const created = { ...person, ...body, id: "new-user" };
        users.push(created);
        for (const assignment of body.brand_assignments) members[assignment.brand_id].push({ ...member(assignment.role), user_id: created.id, name: created.name, email: created.email });
        data = created;
      } else data = users;
    } else if (path === "/invitations") {
      if (method === "POST") {
        const invitation = {
          id: "invite-" + body.email, email: body.email, role: body.role, created_at: "2026-01-01T00:00:00Z", expires_at: "2099-01-08T00:00:00Z",
          brand_roles: Object.fromEntries(body.brand_assignments.map((a: { brand_id: string; role: string }) => [a.brand_id, a.role])),
        };
        invitations = [...invitations.filter(i => i.email !== body.email), invitation];
        data = { ...invitation, link: "http://localhost/invite/own/secret-token", email_sent: !!options.mail };
      } else data = invitations;
    } else if (path.startsWith("/invitations/")) {
      invitations = invitations.filter(i => i.id !== path.split("/")[2]);
      await route.fulfill({ status: 204 }); return;
    } else if (/\/members\//.test(path)) {
      const [, , pid, , uid] = path.split("/");
      members[pid] = members[pid].filter((m) => m.user_id !== uid);
      if (method === "PUT") { data = member(body.role); members[pid].push(data); }
      else { await route.fulfill({ status: 204 }); return; }
    } else if (path.endsWith("/members")) data = members[path.split("/")[2]] ?? [];
    else if (path === "/integrations/providers") data = { categories: {}, providers: [], planned: [] };
    else if (path === "/integrations/property-bindings") data = { domains: [], providers: {} };
    else if (path === "/notifications") data = { unread: 0, items: [] };
    else if (path.endsWith("/overview")) data = { brand: brands.find((p) => path.includes(p.id)), seo: [], geo: { current: null, previous: null, runs_history: [] }, brand_monitoring: { total: 0, mentions: {}, with_intent: 0 }, opportunities: { counts: {}, top: [] }, actions: { counts: {}, recent: [], outcomes: [] } };
    else if (path.endsWith("/jobs/activity")) data = { active: options.active ?? 0 };
    else if (options.role && path.endsWith("/domains")) data = [{ id: "website-id", brand_id: mockreal.id, hostname: "mockreal.com", base_url: "https://mockreal.com", role: "primary", watch_urls: [] }];
    else if (path.endsWith("/plan")) data = { summary: {}, setup: [], business: [], strategy: [], fix: [], routine: [], manual: [], members: [] };
    else if (path.endsWith("/actions/linked")) data = {};
    else if (path.endsWith("/scorecard")) data = null;
    else if (/^\/brands\/[^/]+$/.test(path)) data = brands.find((p) => path.includes(p.id));
    await route.fulfill({ json: data });
  });
  return requests;
}

test("entry pages remain available with no brands", async ({ page }, testInfo) => {
  const requests = await mockApp(page, { empty: true });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Brands", exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("empty.png") });
  await expect(page.getByText("No brands yet")).toBeVisible();
  await expect(page.locator("aside nav").getByRole("link")).toHaveText(["Brands", "Integrations", "Team", "Workspace settings"]);
  await expect(page.getByRole("button", { name: "System settings" })).toHaveAttribute("aria-expanded", "false");
  const add = page.getByRole("button", { name: "Add", exact: true });
  await expect(add).toBeVisible();
  await add.press("Tab");
  await expect(page.getByRole("link", { name: "Recently deleted", exact: true })).toBeFocused();
  await page.getByRole("link", { name: "Team", exact: true }).click();
  await expect(page.getByRole("heading", { name: /^Team/ })).toBeVisible();
  await page.getByRole("link", { name: "Workspace settings", exact: true }).click();
  await expect(page.getByRole("heading", { name: /^Workspace/, level: 1 })).toBeVisible();
  await expect(page.getByLabel("Workspace name")).toHaveValue("Test account");
  await expect(page.getByText("Workspace usage", { exact: true })).toHaveCount(0);
  expect(requests.some(r => r.path === "/usage/workspace")).toBe(false);
  await expect(page.getByRole("link", { name: "Billing" })).toHaveCount(0);
  expect(requests.filter((r) => r.path.startsWith("/brands/") && r.path !== "/brands/deleted")).toEqual([]);
});

test("old results bookmarks open the same brand’s Growth Plan", async ({ page }) => {
  await mockApp(page);
  for (const route of ["results", "actions"]) {
    await page.goto(`/brand/hirelala/${route}`);
    await expect(page).toHaveURL(/\/brand\/hirelala\/plan\?status=all$/);
    await expect(page.getByRole("heading", { name: "Your growth plan" })).toBeVisible();
    await expect(page.locator("aside").getByRole("link", { name: "Results", exact: true })).toHaveCount(0);
  }
});

test("paid traffic platforms are one optional plan task with searchable external links", async ({ page, context }) => {
  await mockApp(page);
  const title = "Paid traffic platforms (optional)";
  await page.route("**/api/brands/mockreal-id/plan", route => route.fulfill({ json: {
    summary: {}, setup: [], business: [], fix: [], routine: [], manual: [], members: [admin],
    strategy: [{ id: "ads", code: 1, key: "strategy:paid_traffic", section: "strategy", category: "general",
      title, why: "You pay the platform directly.", cadence: "once", status: "todo", impact: 40,
      target_urls: [], target_keywords: [], steps: [], suggestions: {}, evidence: [], result_mode: "manual" }],
  } }));
  await page.goto("/brand/mockreal/plan");
  const trigger = page.getByRole("table").getByRole("button", { name: title });
  await expect(page.getByRole("button", { name: /Paid traffic platforms/ })).toHaveCount(1);
  await trigger.click();
  await expect(page).toHaveURL(/item=ads/);
  const drawer = page.getByRole("dialog", { name: title });
  await expect(drawer.getByRole("button", { name: "Not relevant" })).toBeVisible();
  await expect(drawer.getByRole("combobox")).toBeEnabled();
  await expect(drawer.getByRole("region", { name: "Ad platforms" })).toBeHidden();
  await drawer.getByText("24 ad platforms", { exact: true }).click();
  const links = drawer.getByRole("region", { name: "Ad platforms" }).getByRole("link");
  await expect(links).toHaveCount(24);
  await expect(links.locator("svg.lucide-external-link")).toHaveCount(24);
  const destinations = await links.evaluateAll(anchors => anchors.map(a => (a as HTMLAnchorElement).href));
  expect(new Set(destinations).size).toBe(24);
  for (const href of destinations) {
    const url = new URL(href);
    expect(url.protocol).toBe("https:");
    expect(url.search).toBe("?utm_source=seenmesh");
  }
  const search = drawer.getByRole("searchbox");
  await search.fill("no match here");
  await expect(drawer.getByRole("status")).toContainText("No matching platforms");
  await search.fill("ChatGPT");
  await expect(links).toHaveCount(1);
  await expect(links).toHaveAttribute("href", "https://ads.openai.com/?utm_source=seenmesh");
  await search.fill("INSTAGRAM");
  await expect(links).toHaveCount(1);
  const meta = drawer.getByRole("link", { name: /Meta Ads/ });
  await expect(meta).toHaveAttribute("rel", "noopener noreferrer");
  const destination = "https://www.facebook.com/adsmanager/?utm_source=seenmesh";
  await context.route(destination, route => route.fulfill({ contentType: "text/html", body: "Ad platform" }));
  const opened = context.waitForEvent("page");
  await meta.click();
  const tab = await opened;
  await expect(tab).toHaveURL(destination);
  await tab.close();
  await drawer.getByText("24 ad platforms", { exact: true }).click();
  await expect(search).toBeHidden();
  await expect(drawer.getByRole("button", { name: "Mark done" })).toBeVisible();
  await drawer.getByRole("button", { name: "Close" }).click();
  await expect(trigger).toBeFocused();
  await trigger.click();
  await drawer.getByRole("button", { name: "Expand" }).click();
  await expect(page).toHaveURL(/\/plan\/ads$/);
  await page.getByText("24 ad platforms", { exact: true }).click();
  await expect(page.getByRole("region", { name: "Ad platforms" }).getByRole("link")).toHaveCount(24);
});

test("Only mine combines with task filters and individual fixes export as plan tasks", async ({ page }) => {
  await mockApp(page, { viewer: true });
  const template = {
    category: "website", cadence: "once", status: "todo", developer: true, assignee_id: person.id,
    impact: 50, priority: 50, target_urls: [], target_keywords: [], steps: [], suggestions: {}, evidence: [],
  };
  const titles = { fix: "Repair broken links", business: "Publish a favicon", other: "Contact directory editors", done: "Set canonical URLs" };
  await page.route("**/api/brands/mockreal-id/plan", route => route.fulfill({ json: {
    summary: {}, setup: [], strategy: [], routine: [], manual: [], members: [],
    business: [{ ...template, section: "business", code: 315, id: "favicon", title: titles.business }],
    fix: [
      { ...template, section: "fix", code: 309, seq: 42, id: "links", title: titles.fix,
        summary: "Update broken links to point to working pages.", why: "Long explanation of broken links.",
        steps: ["Replace the broken link."], suggestions: { pages: [{ url: "https://mockreal.com/pricing" }],
          verification_urls: ["https://mockreal.com/pricing", "https://mockreal.com/previously-affected"] } },
      { ...template, section: "fix", code: 401, id: "directory", title: titles.other, developer: false, assignee_id: admin.id },
      { ...template, section: "fix", code: 615, id: "canonical", title: titles.done, status: "done" },
    ],
  } }));
  const rows = page.getByRole("table").locator("tbody tr");
  await page.goto("/brand/mockreal/plan");
  await expect(rows).toHaveCount(3);
  const mine = page.getByRole("checkbox", { name: "Only mine", exact: true });
  await mine.check();
  await expect(rows).toHaveText([new RegExp(titles.fix), new RegExp(titles.business)]);
  const taskTrigger = page.getByRole("button", { name: "Filter Task", exact: true });
  await expect(taskTrigger).toHaveAttribute("data-active", "false");
  const taskFilter = await openColumnFilter(page, "Task");
  await expect(taskFilter.getByRole("checkbox")).toHaveCount(0);
  await expect(page.getByRole("checkbox", { name: "Website code fixes", exact: true })).toHaveCount(0);
  const titleSearch = taskFilter.getByPlaceholder("Search tasks or code…");
  await titleSearch.fill("3xx");
  await titleSearch.press("Enter");
  await expect(rows).toHaveCount(2);
  await titleSearch.fill("#309");
  await titleSearch.press("Enter");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("#309");
  await titleSearch.fill("broken links");
  await titleSearch.press("Enter");
  await expect(rows).toHaveText([new RegExp(titles.fix)]);
  await taskFilter.getByRole("button", { name: "Clear filter", exact: true }).click();
  await taskFilter.getByRole("button", { name: "Close", exact: true }).click();
  await expect(mine).toBeChecked();
  await expect(rows).toHaveText([new RegExp(titles.fix), new RegExp(titles.business)]);
  const openFix = rows.getByRole("button", { name: titles.fix, exact: true });
  await openFix.press("Enter");
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByRole("heading", { name: titles.fix, exact: true })).toBeVisible();
  await expect(drawer.getByText("#309", { exact: true })).toBeVisible();
  await expect(drawer.getByText("Update broken links to point to working pages.")).toBeVisible();
  await expect(drawer.getByText("Long explanation of broken links.")).toBeHidden();
  await expect(drawer.getByText("Replace the broken link.")).toBeHidden();
  await drawer.getByText("How to do it (1 step)").click();
  await expect(drawer.getByText("Replace the broken link.")).toBeVisible();
  await expect.poll(() => drawer.evaluate(el => Math.abs(el.getBoundingClientRect().right - window.innerWidth))).toBeLessThan(2);
  await expect(page).toHaveURL(/item=links(?:&|$)/);
  await page.keyboard.press("Escape");
  await expect(drawer).toHaveCount(0);
  await expect(openFix).toBeFocused();
  await expect(mine).toBeChecked();
  await expect(taskTrigger).toHaveAttribute("data-active", "false");
  await expect(rows).toHaveText([new RegExp(titles.fix), new RegExp(titles.business)]);
  const exportCsv = async (count: number) => {
    await page.getByRole("button", { name: "Export CSV", exact: true }).click();
    const download = page.waitForEvent("download");
    await page.getByRole("dialog", { name: "Export CSV" }).getByRole("button", {
      name: `Export ${count} ${count === 1 ? "row" : "rows"}`, exact: true,
    }).click();
    const file = await download;
    expect(file.suggestedFilename()).toBe("growth-plan.csv");
    return readFile((await file.path())!, "utf8");
  };
  const filtered = await exportCsv(2);
  expect(filtered).toContain(titles.fix);
  expect(filtered).toContain('"Code"');
  expect(filtered).toContain('"309"');
  expect(filtered).toContain(titles.business);
  expect(filtered).toContain("https://mockreal.com/pricing");
  expect(filtered).toContain("https://mockreal.com/previously-affected");
  expect(filtered).toContain("Replace the broken link.");
  expect(filtered).not.toContain(titles.other);
  expect(filtered).not.toContain(titles.done);

  await page.getByRole("checkbox", { name: `Select ${titles.business}`, exact: true }).check();
  const selected = await exportCsv(1);
  expect(selected).toContain(titles.business);
  expect(selected).not.toContain(titles.fix);

  await chooseColumnOption(page, "Status", "Completed");
  await expect(rows).toHaveText([new RegExp(titles.done)]);
  await rows.first().click();
  await drawer.getByRole("button", { name: /Expand/ }).click();
  await expect(page).toHaveURL(/\/brand\/mockreal\/plan\/canonical(?:\?|$)/);
  await expect(page.getByRole("heading", { name: titles.done, exact: true })).toBeVisible();
  for (const route of ["/plan/developer-fixes?status=all", "/plan?item=developer-fixes&status=all", "/plan?codeFixes=1&status=all"]) {
    await page.goto(`/brand/mockreal${route}`);
    await expect(page).toHaveURL(/\/brand\/mockreal\/plan\?status=all$/);
    await expect(rows).toHaveCount(4);
    await expect(rows.getByRole("button", { name: titles.other })).toBeVisible();
  }
  await page.goto("/brand/mockreal/plan?codeFixes=1&item=links");
  await expect(page).toHaveURL(/\/brand\/mockreal\/plan\?item=links$/);
  await expect(drawer.getByRole("heading", { name: titles.fix, exact: true })).toBeVisible();
});

test("activity paginates, filters the full history and reloads the selected page", async ({ page }) => {
  await mockApp(page, { viewer: true });
  let revision = 0;
  const events = Array.from({ length: 32 }, (_, n) => ({
    id: String(n), event: n === 31 ? "assigned" : "created", plan_item_id: "item-" + n, code: n === 31 ? 203 : 900,
    title: "Task " + n, task_exists: true, actor: n === 31 ? "Jamie" : "Alex",
    occurred_at: new Date(Date.UTC(2026, 11, 26, 23, 59 - n)).toISOString(),
    details: n === 31 ? { from: "Alex", to: "Jamie", due_date: "2026-12-31T00:00:00Z" } : { cadence: "once" },
  }));
  await page.route("**/api/brands/mockreal-id/plan/activity?*", async route => {
    const params = new URL(route.request().url()).searchParams;
    const offset = Number(params.get("offset"));
    const size = Number(params.get("limit"));
    const matches = events.filter(e => (!params.get("event") || e.event === params.get("event"))
      && (!params.get("code") || String(e.code) === params.get("code"))
      && (!params.get("item_id") || e.plan_item_id === params.get("item_id")));
    const rows = matches.slice(offset, offset + size).map(e => e.id === "25" ? { ...e, title: "Revision " + revision } : e);
    return route.fulfill({ json: { total: matches.length, events: rows } });
  });
  await page.goto("/brand/mockreal/plan/activity");
  const table = page.getByRole("table", { name: "Activity, newest first" });
  await expect(table.getByRole("columnheader")).toHaveText(["Time", "Code", "Task", "Activity", "Actor", "Details"]);
  await expect(table.locator("tbody tr")).toHaveCount(25);
  await expect(page.getByText("1–25 of 32")).toBeVisible();
  await page.getByRole("button", { name: "Next page" }).click();
  await expect(table.locator("tbody tr")).toHaveCount(7);
  await expect(table.getByText("Revision 0")).toBeVisible();
  revision++;
  await page.getByRole("button", { name: "Refresh data", exact: true }).click();
  await expect(table.getByText("Revision 1")).toBeVisible();
  await expect(page.getByText("26–32 of 32")).toBeVisible();
  await page.getByRole("button", { name: "Previous page" }).click();
  await expect(page.getByText("1–25 of 32")).toBeVisible();
  await page.getByLabel("Per page").selectOption("10");
  await expect(page.getByText("1–10 of 32")).toBeVisible();
  await chooseColumnOption(page, "Activity", "Assignment updated");
  await expect(table.locator("tbody tr")).toHaveCount(1);
  await expect(table.getByText("Alex → Jamie")).toBeVisible();
  await table.getByText("Event details").click();
  await expect(table.getByText("Due date")).toBeVisible();
  await page.getByRole("button", { name: "Clear filters" }).click();
  const filter = await openColumnFilter(page, "Code");
  await filter.getByRole("textbox").fill("203");
  await filter.getByRole("textbox").press("Enter");
  await page.keyboard.press("Escape");
  await expect(table.locator("tbody tr")).toHaveCount(1);
  await table.getByRole("link", { name: "#203 · Task 31" }).click();
  await expect(page.getByRole("heading", { name: "Task activity" })).toBeVisible();
  await expect(table.getByRole("columnheader")).toHaveText(["Time", "Activity", "Actor", "Details"]);
  await expect(page.getByRole("link", { name: "Task 31" })).toHaveAttribute("href", "/brand/mockreal/plan/item-31");
  await page.getByRole("button", { name: "Refresh data", exact: true }).click();
  await expect(table.locator("tbody tr")).toHaveCount(1);
});

test("activity uses the permanent task code and keeps UUID links after deletion", async ({ page }) => {
  await mockApp(page);
  await page.route("**/api/brands/mockreal-id/plan/activity?*", route => route.fulfill({ json: {
    events: [{ id: "event", event: "deleted", plan_item_id: "deleted-uuid", code: 900, seq: 13, title: "Custom follow-up",
      task_exists: false, actor: "Owner", occurred_at: "2026-12-12T12:34:56Z", details: {} }], next_cursor: null,
  } }));
  await page.goto("/brand/mockreal/plan/activity");
  const link = page.getByRole("link", { name: "#900 · Custom follow-up" });
  await expect(link).toHaveAttribute("href", "/brand/mockreal/plan/activity?item=deleted-uuid");
  await link.click();
  await expect(page.getByText(/#900 · Custom follow-up · Deleted task/)).toBeVisible();
});

test("submission catalogue search and the Place column filter can be combined", async ({ page }) => {
  await mockApp(page, { viewer: true });
  const task = { id: "listings", title: "Claim business listings", section: "business", source: "business:listings",
    category: "website", cadence: "once", status: "todo", steps: [], suggestions: {} };
  await page.route("**/api/brands/mockreal-id/plan", route => route.fulfill({ json: {
    summary: {}, setup: [], business: [task], strategy: [], fix: [], routine: [], manual: [], members: [],
  } }));
  const audienceMatch = { slug: "creator-network", name: "Creator Network", description: "A workspace", audience: "Editors", type: "directory" };
  const descriptionMatch = { slug: "index", name: "Publication Index", description: "Resources for editors", audience: "Writers", type: "directory" };
  await page.route("**/api/brands/mockreal-id/plan/listings*", route => {
    const searching = new URL(route.request().url()).searchParams.get("q") === "editors";
    return route.fulfill({ json: { available: true, filtered: searching, destinations: searching ? [audienceMatch, descriptionMatch] : [descriptionMatch],
      audiences: ["Editors", "Writers"], reddit: { count: 0, subreddits: [] } } });
  });
  await page.goto("/brand/mockreal/plan/listings");
  await expect(page.getByPlaceholder("Search places…")).toBeHidden();
  await page.getByText("Where to submit", { exact: true }).click();
  const rows = page.getByRole("table").locator("tbody tr");
  await expect(rows).toHaveText([/Publication Index/]);
  const search = page.getByPlaceholder("Search places…");
  await search.fill("editors");
  await search.press("Enter");
  await expect(rows).toHaveText([/Creator Network/, /Publication Index/]);
  const panel = await openColumnFilter(page, "Place");
  const place = panel.getByPlaceholder("Filter place…");
  await place.fill("editors");
  await place.press("Enter");
  await expect(rows).toHaveText([/Publication Index/]);
  await panel.getByRole("button", { name: "Clear filter", exact: true }).click();
  await expect(rows).toHaveText([/Creator Network/, /Publication Index/]);
  await expect(search).toHaveValue("editors");
});

async function exportPlanColumns(page: Page, count: number, columns: string[]) {
  await page.getByRole("button", { name: "Export CSV", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Export CSV" });
  await dialog.getByRole("button", { name: "Clear", exact: true }).click();
  for (const name of columns) await dialog.getByRole("checkbox", { name, exact: true }).check();
  const download = page.waitForEvent("download");
  await dialog.getByRole("button", { name: `Export ${count} rows`, exact: true }).click();
  const csv = await readFile((await (await download).path())!, "utf8");
  return csv.trim().split(/\r?\n/);
}

test("technical SEO tasks use Website codes and remain searchable by the previous code", async ({ page }) => {
  await mockApp(page);
  const task = { section: "strategy", category: "content", status: "todo", cadence: "once", impact: 30 };
  await page.route("**/api/brands/mockreal-id/plan", route => route.fulfill({ json: {
    setup: [], fix: [], routine: [], summary: {}, members: [], strategy: [
      { ...task, id: "discovery", title: "Help crawlers find your content", code: 327, previous_code: 620 },
      { ...task, id: "hub", title: "Build a topic hub", code: 619 },
    ],
  } }));
  await page.goto("/brand/mockreal/plan");
  const rows = page.getByRole("table").locator("tbody tr");
  await expect(rows).toHaveCount(2);
  await expect(rows.first()).toContainText("Website");
  await expect(rows.last().getByText("Content", { exact: true })).toBeVisible();
  for (const column of ["Code", "Task"]) {
    const filter = await openColumnFilter(page, column);
    const search = filter.getByRole("textbox");
    for (const [query, expected] of [["#620", "#327"], ["327", "#327"], ["6xx", "#619"], ["3xx", "#327"]]) {
      await search.fill(query);
      await search.press("Enter");
      await expect(rows).toHaveCount(1);
      await expect(rows.first()).toContainText(expected);
    }
    await filter.getByRole("button", { name: "Clear filter" }).click();
    await page.keyboard.press("Escape");
    await expect(rows).toHaveCount(2);
  }
});

test("plan rows, filters and CSV use one frequency and one category per task", async ({ page }) => {
  await mockApp(page, { viewer: true });
  const cases = [
    // The public category follows the code, independently of section, topic or cadence.
    ["setup", "brand", "once", "One-time", "Setup", 100],
    ["business", "website", "once", "One-time", "Business", 203],
    ["fix", "website", "weekly", "Every week", "Website", 309],
    ["routine", "backlinks", "daily", "Every day", "Backlinks & listings", 400],
    ["routine", "brand", "monthly", "Every month", "Social & community", 504],
    ["strategy", "content", "once", "One-time", "Content", 619],
    ["fix", "ai_visibility", "once", "One-time", "AI visibility", 703],
    ["routine", "competitors", "weekly", "Every week", "Analytics & growth", 806],
    ["manual", "video", "once", "One-time", "Custom", 900],
  ] as const;
  const tasks = cases.map(([section, category, cadence, , , code], index) => ({
    section, category, cadence, code, id: String(index + 1), title: `Task ${index + 1}`,
    status: "todo", impact: 50, priority: 50, steps: [], suggestions: {}, target_urls: [], target_keywords: [],
  }));
  const sections = Object.fromEntries([...new Set(tasks.map(task => task.section))].map(section =>
    [section, tasks.filter(task => task.section === section)]));
  await page.route("**/api/brands/mockreal-id/plan", route => route.fulfill({
    json: { ...sections, summary: {}, members: [] },
  }));
  await page.goto("/brand/mockreal/plan");
  const table = page.getByRole("table");
  const rows = table.locator("tbody tr");
  await expect(rows).toHaveCount(tasks.length);
  const headers = (await table.getByRole("columnheader").allTextContents()).map(header => header.trim());
  for (const name of ["Frequency", "Category"]) expect(headers.filter(header => header === name)).toHaveLength(1);
  for (const [i, task] of tasks.entries()) {
    const cells = rows.filter({ has: page.getByRole("button", { name: task.title, exact: true }) }).getByRole("cell");
    await expect(cells.nth(headers.indexOf("Frequency"))).toHaveText(cases[i][3]);
    await expect(cells.nth(headers.indexOf("Category"))).toHaveText(cases[i][4]);
  }

  expect(await exportPlanColumns(page, tasks.length, ["Title", "Frequency", "Category"])).toEqual([
    '"Title","Frequency","Category"',
    ...tasks.map((task, i) => `"${task.title}","${cases[i][3]}","${cases[i][4]}"`),
  ]);

  const sortButtons = table.getByRole("columnheader").getByRole("button", { name: /^Sort by / });
  await expect(sortButtons).toHaveCount(2);
  await expect(sortButtons.nth(0)).toHaveAccessibleName("Sort by Code");
  await expect(sortButtons.nth(1)).toHaveAccessibleName("Sort by Impact");
  const id = table.getByRole("columnheader", { name: /^Code/ });
  await expect(id.getByRole("button").first()).toHaveAccessibleName("Filter Code");
  for (const column of ["Frequency", "Category", "Status", "Result mode"]) {
    const filter = await openColumnFilter(page, column);
    await expect(filter.getByRole("option", { name: "All", exact: true })).toHaveCount(1);
    await expect(filter.getByRole("option", { name: /^All\s/i })).toHaveCount(0);
    await page.keyboard.press("Escape");
  }
  await expect(table.getByRole("columnheader", { name: /^Result mode/ })).toHaveCSS("white-space", "nowrap");
  await chooseColumnOption(page, "Frequency", "One-time");
  await expect(id).toHaveAttribute("aria-sort", "ascending");
  await expect(rows).toHaveCount(5);
  for (const [i, label] of [[0, "1xx · Setup"], [1, "2xx · Business"], [5, "6xx · Content"], [6, "7xx · AI visibility"]] as const) {
    await chooseColumnOption(page, "Category", label);
    await expect(rows).toHaveCount(1);
    await expect(rows.first()).toContainText(tasks[i].title);
  }
  await chooseColumnOption(page, "Category", "3xx · Website");
  await expect(table).toContainText("No tasks match these filters.");
  await chooseColumnOption(page, "Frequency", "Every week");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText(tasks[2].title);
  await id.getByRole("button", { name: "Sort by Code" }).click();
  await expect(id).toHaveAttribute("aria-sort", "descending");
  await chooseColumnOption(page, "Frequency", "Every day");
  await expect(table).toContainText("No tasks match these filters.");
  const panel = await openColumnFilter(page, "Category");
  await panel.getByRole("button", { name: "Clear filter" }).click();
  await page.keyboard.press("Escape");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText(tasks[3].title);
});

test("each plan status cell has one badge and CSV uses its displayed status", async ({ page }) => {
  await mockApp(page, { viewer: true });
  const checkedAt = "2026-01-12T12:00:00Z";
  const proof = { at: checkedAt, event: "auto_resolved", verified: true, source: "Website audit", evidence: "Both pages have titles." };
  const cases = [
    { title: "Fix missing titles", status: "done", label: "Verified", resolved_at: checkedAt, history: [proof], developer: true },
    { title: "Review an agreement", status: "done", label: "Done", section: "manual", note: "Agreement signed." },
    { title: "Publish a landing page", status: "done", label: "Done", resolved_at: "2026-01-20T12:00:00Z", history: [proof] },
    { title: "Check listings", status: "todo", label: "To do", section: "routine", cadence: "weekly",
      completions: [{ at: checkedAt }], assignee: { name: "Alex", email: "alex@example.com" } },
    { title: "Draft product copy", status: "in_progress", label: "In progress", origin: "ai" },
    { title: "Archive a campaign", status: "skipped", label: "Skipped" },
  ];
  const tasks = cases.map(({ label, ...task }, index) => ({
    section: "fix", category: "website", cadence: "once", target_urls: [], target_keywords: [],
    steps: [], suggestions: {}, evidence: [], impact: 50, priority: 50, ...task,
    id: String(index + 1), key: `test:${index + 1}`, code: index + 1,
  }));
  const measured = tasks[2];
  const url = "https://mockreal.com/landing";
  await page.route("**/api/brands/mockreal-id/plan", route => route.fulfill({ json: {
    summary: {}, members: [], strategy: [], setup: [], business: [],
    fix: tasks.filter(t => t.section === "fix"), routine: tasks.filter(t => t.section === "routine"), manual: tasks.filter(t => t.section === "manual"),
  } }));
  await page.route("**/api/brands/mockreal-id/actions/linked", route => route.fulfill({ json: {
    [measured.id]: { action_id: "landing-change", status: "done", target_urls: [url], target_keywords: [], target_prompt_ids: [], completed_at: measured.resolved_at },
  } }));
  await page.goto("/brand/mockreal/plan?status=all");
  const table = page.getByRole("table");
  const rows = table.locator("tbody tr");
  await expect(rows).toHaveCount(tasks.length);
  const headers = (await table.getByRole("columnheader").allTextContents()).map(header => header.trim());
  const statusColumn = headers.indexOf("Status");
  expect(statusColumn).toBeGreaterThanOrEqual(0);
  const frequency = rows.first().getByRole("cell").nth(headers.indexOf("Frequency"));
  await expect(frequency.locator(".rounded-md.border")).toHaveText("One-time");
  for (const task of cases) {
    const row = rows.filter({ has: page.getByRole("button", { name: task.title, exact: true }) });
    const cell = row.getByRole("cell").nth(statusColumn);
    await expect(cell).toHaveText(task.label);
    await expect(cell.locator(".rounded-md.border")).toHaveCount(1);
  }
  expect(await exportPlanColumns(page, tasks.length, ["Title", "Status"])).toEqual([
    '"Title","Status"', ...cases.map(task => `"${task.title}","${task.label}"`),
  ]);
  await rows.getByRole("button", { name: cases[0].title }).click();
  const results = page.getByRole("dialog").getByRole("region", { name: "Task results" });
  await expect(results).toContainText(proof.evidence);
  await page.keyboard.press("Escape");
  await rows.getByRole("button", { name: measured.title }).click();
  await results.getByText("Measurement targets", { exact: true }).click();
  await expect(results.getByText(url, { exact: true })).toBeVisible();
});

test("plan items show automatic verification and allow a manual result to be recorded", async ({ page }) => {
  await mockApp(page);
  const base = "**/api/brands/mockreal-id/plan";
  const task = { category: "general", section: "manual", cadence: "once", steps: [], target_urls: [], target_keywords: [],
    impact: 50, priority: 0, suggestions: {}, evidence: [], history: [], status: "todo", note: "" };
  const auto = { ...task, id: "title-fix", key: "fix:title", title: "Add missing page titles", section: "fix",
    result_mode: "auto", verification_source: "Website crawl", auto_measurable: true, target_urls: ["https://mockreal.com/"] };
  const manual = { ...task, id: "partner", code: 900, key: "manual:partner", title: "Speak to the partner", result_mode: "manual",
    why: "Record the requirements for the listing. ".repeat(6) + "Keep the closing note." };
  const schedule = { status: "enabled", task_type: "measure_outcomes", interval_minutes: 1440, next_run_at: "2026-12-10T09:00:00Z" };
  await page.route(base, route => route.fulfill({ json: { summary: {}, setup: [], routine: [], members: [], manual: [manual], fix: [auto],
    result_schedules: { verification: schedule, measurement: schedule } } }));
  await page.route(base + "/items/partner/status", route => {
    Object.assign(manual, route.request().postDataJSON());
    return route.fulfill({ json: manual });
  });
  await page.route(base + "/items/partner/manual-result", route => {
    expect(route.request().method()).toBe("PUT");
    manual.note = route.request().postDataJSON().note;
    return route.fulfill({ json: manual });
  });

  await page.goto("/brand/mockreal/plan");
  await chooseColumnOption(page, "Result mode", "Auto");
  await expect(page.getByRole("button", { name: manual.title })).toHaveCount(0);
  await page.getByRole("button", { name: auto.title }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByRole("region", { name: "Task results" })).toContainText("Website crawl");
  await expect(drawer.getByRole("button", { name: "Mark done", exact: true })).toHaveCount(0);
  await page.keyboard.press("Escape");

  await chooseColumnOption(page, "Result mode", "Manual");
  await page.getByRole("button", { name: manual.title }).click();
  await expect(drawer.getByText("#900", { exact: true })).toBeVisible();
  await expect(drawer).not.toContainText("Keep the closing note.");
  await drawer.getByRole("button", { name: "Show more", exact: true }).click();
  await expect(drawer).toContainText("Keep the closing note.");
  await drawer.getByRole("button", { name: "Mark done", exact: true }).click();
  await drawer.getByRole("button", { name: "Add result" }).click();
  await drawer.getByRole("textbox", { name: "Result note", exact: true }).fill("Partner approved the listing");
  await drawer.getByRole("button", { name: "Save result" }).click();
  const edit = drawer.getByRole("button", { name: "Edit result" });
  await expect(edit).toHaveAttribute("aria-expanded", "false");
  await expect(drawer.getByRole("textbox", { name: "Result note" })).toHaveCount(0);
  await edit.click();
  await expect(drawer.getByRole("textbox", { name: "Result note" })).toHaveValue("Partner approved the listing");
});

test("Integrations and System settings have distinct paths and preserve legacy bookmarks and OAuth results", async ({ page }) => {
  await mockApp(page);
  await page.route("**/api/integrations/llm-settings", r => r.fulfill({ json: {
    options: [], analyst: null, chat: null, visibility: [],
  } }));
  const paths = [
    ["AI models", "/system-settings/ai-models"],
    ["Data providers", "/system-settings/data-providers"],
  ];
  await page.goto("/");
  await page.getByRole("link", { name: "Integrations", exact: true }).click();
  await expect(page).toHaveURL("/integrations/website-data-sources");
  await expect(page.getByRole("heading", {name:"Website data sources"})).toBeVisible();
  const sidebar = page.locator("aside").getByRole("button", { name: "System settings" });
  await sidebar.click();
  await expect(page).toHaveURL("/system-settings/data-providers");
  const nav = page.locator("aside").getByRole("group", { name: "System settings" });
  for (const [name, path] of paths) {
    const link = nav.getByRole("link", { name, exact: true });
    await expect(link).toHaveAttribute("href", path);
    await link.click();
    await expect(page).toHaveURL(path);
    await page.reload();
    await expect(link).toHaveAttribute("aria-current", "page");
    await expect(sidebar).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
    await expect(page.locator("main nav")).toHaveCount(0);
    await sidebar.click();
    await expect(nav).toHaveCount(0);
    await sidebar.click();
    await expect(page).toHaveURL(path);
  }
  await page.goBack();
  await expect(page).toHaveURL("/system-settings/ai-models");
  await page.goForward();
  await expect(page).toHaveURL("/system-settings/data-providers");

  for (const [old, target] of [
    ["/connections", "/integrations/website-data-sources"],
    ["/integrations/connections", "/integrations/website-data-sources"],
    ["/integrations/connections?connected=google_analytics_4#google_analytics_4",
      "/integrations/website-data-sources?connected=google_analytics_4#google_analytics_4"],
    ["/connections?tab=settings", "/system-settings/data-providers"],
    ["/connections?tab=models", "/system-settings/ai-models"],
    ["/connections?tab=providers", "/system-settings/data-providers"],
    ["/providers", "/system-settings/data-providers"],
    ["/connections?tab=accounts&connected=google_search_console#google_search_console",
      "/integrations/website-data-sources?connected=google_search_console#google_search_console"],
  ]) {
    await page.goto(old);
    await expect(page).toHaveURL(target);
  }
  await expect(page.getByText("Connected Google Search Console.")).toBeVisible();
});

test("retired integration URLs show page not found in place", async ({ page }) => {
  await mockApp(page);
  for (const path of ["/integrations/configurations", "/configurations"]) {
    await page.goto(path);
    await expect(page.getByText("Page not found", { exact: true })).toBeVisible();
    expect(new URL(page.url()).pathname).toBe(path);
  }
});

test("selecting and switching brands uses the slug and keeps links scoped", async ({ page }, testInfo) => {
  await mockApp(page);
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Open MockReal", exact: true })).toBeVisible();
  const domain = page.getByRole("link", { name: "Open MockReal", exact: true }).getByText("mockreal.com", { exact: true });
  await expect(domain).toHaveCSS("opacity", "0");
  await page.getByRole("link", { name: "Open MockReal", exact: true }).hover();
  await expect(domain).toHaveCSS("opacity", "1");
  await expect(page.getByRole("link", { name: "Settings for MockReal" })).toHaveAttribute("href", "/brand/mockreal/settings");
  await page.screenshot({ path: testInfo.outputPath("brands.png") });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: testInfo.outputPath("brands-mobile.png"), animations: "disabled" });
  await page.setViewportSize({ width: 1280, height: 720 });
  await domain.click();
  await expect(page).toHaveURL(/\/brand\/mockreal\/overview$/);
  await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Team", exact: true })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Full plan", exact: true })).toHaveAttribute("href", "/brand/mockreal/plan");
  await expect(page.getByRole("link", { name: "Settings", exact: true }).first()).toHaveAttribute("href", "/brand/mockreal/settings");
  await page.getByRole("button", { name: "SEO Performance" }).click();
  await expect(page).toHaveURL(/\/brand\/mockreal\/seo\/audit-and-pages$/);
  // Switching brand is a change of subject, not of task: the same report opens under the new brand.
  await page.getByRole("combobox", { name: "Current brand" }).selectOption(hirelala.id);
  await expect(page).toHaveURL(/\/brand\/hirelala\/seo\/audit-and-pages$/);
  await page.getByRole("link", { name: "Back to brands" }).first().click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("link", { name: "Open Hirelala" })).toBeVisible();
});

test("direct links and reload select the URL brand over remembered selection", async ({ page }) => {
  const requests = await mockApp(page);
  await page.goto("/brand/hirelala/overview");
  await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Current brand" })).toHaveValue(hirelala.id);
  expect(requests.some((r) => r.path.startsWith(`/brands/${mockreal.id}/`))).toBe(false);
  await page.reload();
  await expect(page.getByRole("combobox", { name: "Current brand" })).toHaveValue(hirelala.id);
  await page.getByRole("link", { name: "Back to brands" }).first().click();
  await page.goBack();
  await expect(page).toHaveURL(/\/brand\/hirelala\/overview$/);
});

test("unprefixed brand pages stay at their original URL and show a missing page", async ({ page }) => {
  await mockApp(page);
  await page.goto("/mockreal/plan");
  await expect(page.getByText("Page not found")).toBeVisible();
  expect(new URL(page.url()).pathname).toBe("/mockreal/plan");
});

test("unknown brands never open a different brand", async ({ page }) => {
  const requests = await mockApp(page);
  await page.goto("/brand/missing/overview");
  await expect(page.getByText("Brand not found")).toBeVisible();
  expect(requests.some((r) => r.path.endsWith("/overview"))).toBe(false);
  await page.getByRole("link", { name: "Back to brands" }).click();
  await expect(page.getByRole("heading", { name: "Brands", exact: true })).toBeVisible();
});

test("creating a brand opens its overview", async ({ page }) => {
  await mockApp(page, { empty: true });
  await page.goto("/");
  await page.getByRole("button", { name: "Add" }).click();
  await page.getByPlaceholder("Acme Inc", { exact: true }).fill("New Brand");
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await expect(page).toHaveURL(/\/brand\/new-brand\/overview$/);
  await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible();
});

test("Team assigns and removes roles independently per brand", async ({ page }, testInfo) => {
  const requests = await mockApp(page);
  await page.goto("/team");
  const row = page.getByRole("row").filter({ hasText: "alex@example.com" });
  await expect(row).toContainText("MockReal");
  await expect(row).toContainText("Admin");
  await expect(row).toContainText("Hirelala");
  await expect(row).toContainText("Viewer");
  await page.screenshot({ path: testInfo.outputPath("team.png") });
  await row.getByRole("button", { name: "Manage access" }).click();
  await page.getByRole("radiogroup", { name: "MockReal role" }).getByRole("radio", { name: "Editor", exact: true }).click();
  await expect(page.getByRole("radiogroup", { name: "MockReal role" }).getByRole("radio", { name: "Editor", exact: true })).toBeChecked();
  await expect(page.getByRole("radiogroup", { name: "Hirelala role" }).getByRole("radio", { name: "Viewer", exact: true })).toBeChecked();
  await page.getByRole("radiogroup", { name: "Hirelala role" }).getByRole("radio", { name: "No access", exact: true }).click();
  await expect(page.getByRole("radiogroup", { name: "Hirelala role" }).getByRole("radio", { name: "No access", exact: true })).toBeChecked();
  await page.screenshot({ path: testInfo.outputPath("brand-access-radios.png") });
  expect(requests.filter((r) => r.method === "PUT" || r.method === "DELETE")).toEqual([]);
  const backgroundRow = page.getByRole("row", { includeHidden: true }).filter({ hasText: "alex@example.com" });
  await expect(backgroundRow).toContainText("Admin");
  await expect(backgroundRow).toContainText("Viewer");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(row).toContainText("Editor");
  await expect(row).not.toContainText("Hirelala");
  expect(requests.find((r) => r.method === "PUT")?.path).toBe(`/brands/${mockreal.id}/members/${person.id}/role`);
  expect(requests.find((r) => r.method === "DELETE")?.path).toBe(`/brands/${hirelala.id}/members/${person.id}`);
});

test("closing brand access discards unsaved role selections", async ({ page }) => {
  const requests = await mockApp(page);
  await page.goto("/team");
  const manage = page.getByRole("row").filter({ hasText: "alex@example.com" }).getByRole("button", { name: "Manage access" });
  const mockrealRole = page.getByRole("radiogroup", { name: "MockReal role" });
  await manage.click();
  await expect(page.getByRole("button", { name: "Save", exact: true })).toBeDisabled();
  await mockrealRole.getByRole("radio", { name: "Editor", exact: true }).check();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await manage.click();
  await expect(mockrealRole.getByRole("radio", { name: "Admin", exact: true })).toBeChecked();
  await mockrealRole.getByRole("radio", { name: "Viewer", exact: true }).check();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await manage.click();
  await expect(mockrealRole.getByRole("radio", { name: "Admin", exact: true })).toBeChecked();
  expect(requests.filter((r) => r.method === "PUT" || r.method === "DELETE")).toEqual([]);
});

test("failed brand access saves keep drafts and retry only unsaved changes", async ({ page }) => {
  const requests = await mockApp(page);
  let failed = false;
  await page.route(`**/api/brands/${hirelala.id}/members/${person.id}/role`, async (route) => {
    if (!failed) {
      failed = true;
      await route.fulfill({ status: 503, json: { detail: "Please retry" } });
    } else await route.fallback();
  });
  await page.goto("/team");
  await page.getByRole("row").filter({ hasText: "alex@example.com" }).getByRole("button", { name: "Manage access" }).click();
  await page.getByRole("radiogroup", { name: "MockReal role" }).getByRole("radio", { name: "Editor", exact: true }).check();
  await page.getByRole("radiogroup", { name: "Hirelala role" }).getByRole("radio", { name: "Admin", exact: true }).check();
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText(/Could not save Hirelala: Please retry/)).toBeVisible();
  await expect(page.getByText(/Earlier changes were saved/)).toBeVisible();
  await expect(page.getByRole("radiogroup", { name: "Hirelala role" }).getByRole("radio", { name: "Admin", exact: true })).toBeChecked();
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(requests.filter((r) => r.method === "PUT" && r.path.includes(mockreal.id))).toHaveLength(1);
  expect(requests.filter((r) => r.method === "PUT" && r.path.includes(hirelala.id))).toHaveLength(1);
});

test("one invitation form sends independent brand assignments and lists the pending invitation", async ({ page }, testInfo) => {
  const requests = await mockApp(page);
  await page.goto("/team");
  await page.getByRole("button", { name: "Invite", exact: true }).click();
  await expect(page.getByRole("dialog").getByRole("combobox")).toHaveCount(1);
  await expect(page.getByText(/Cloud email|Workspace email|Temporary password/)).toHaveCount(0);
  await page.getByRole("textbox", { name: "Email", exact: true }).fill("new@example.com");
  await page.getByRole("radiogroup", { name: "MockReal role" }).getByRole("radio", { name: "Admin", exact: true }).check();
  await page.getByRole("radiogroup", { name: "Hirelala role" }).getByRole("radio", { name: "Viewer", exact: true }).check();
  await page.screenshot({ path: testInfo.outputPath("add-person-radios.png") });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole("radiogroup", { name: "MockReal role" }).getByRole("radio", { name: "Admin", exact: true })).toBeChecked();
  expect(await page.getByRole("dialog").evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath("add-person-radios-mobile.png") });
  await page.getByRole("dialog").getByRole("button", { name: "Send invitation" }).click();
  const created = requests.find((r) => r.path === "/invitations" && r.method === "POST")!.body;
  expect(created).toEqual({ email: "new@example.com", role: "member", brand_assignments: [{ brand_id: mockreal.id, role: "owner" }, { brand_id: hirelala.id, role: "viewer" }] });
  // Without outgoing email the admin shares the link by hand.
  await expect(page.getByRole("dialog").getByText("No email was sent. Share this link with new@example.com.")).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Invitation link" })).toHaveValue("http://localhost/invite/own/secret-token");
  await page.getByRole("dialog").getByRole("button", { name: "Done" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const pending = page.getByRole("region", { name: "Pending invitations" });
  await expect(pending.getByRole("row").filter({ hasText: "new@example.com" })).toContainText("MockReal: Admin; Hirelala: Viewer");
  expect(requests.some((r) => r.path === "/users" && r.method === "POST")).toBe(false);
  await pending.getByRole("button", { name: "Resend" }).click();
  await expect(pending.getByRole("textbox", { name: "Invitation link" })).toBeVisible();
  page.on("dialog", dialog => dialog.accept());
  await pending.getByRole("button", { name: "Revoke" }).click();
  await expect(pending).toHaveCount(0);
  expect(requests.some((r) => r.path === "/invitations/invite-new@example.com" && r.method === "DELETE")).toBe(true);
});

test("people without admin rights see no Team or workspace pages and cannot open them", async ({ page }) => {
  const requests = await mockApp(page, { viewer: true });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Brands", exact: true })).toBeVisible();
  await expect(page.locator("aside nav").getByRole("link")).toHaveText(["Brands"]);
  for (const path of ["/team", "/workspace"]) {
    await page.goto(path);
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole("heading", { name: "Brands", exact: true })).toBeVisible();
  }
  expect(requests.some((r) => r.path === "/users" || r.path === "/invitations" || r.path === "/workspace")).toBe(false);
});

test("a brand Admin without workspace admin rights keeps Team but not workspace settings", async ({ page }) => {
  await mockApp(page, { role: "owner" });
  await page.goto("/");
  await expect(page.locator("aside nav").getByRole("link")).toHaveText(["Brands", "Team"]);
  await page.getByRole("link", { name: "Team", exact: true }).click();
  await expect(page.getByRole("heading", { name: /^Team/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Invite" })).toHaveCount(0);
  await page.goto("/workspace");
  await expect(page).toHaveURL(/\/$/);
});

test("editors see no Team or workspace pages", async ({ page }) => {
  await mockApp(page, { role: "editor" });
  await page.goto("/team");
  await expect(page).toHaveURL(/\/$/);
  await expect(page.locator("aside nav").getByRole("link")).toHaveText(["Brands"]);
});

test("table header filters fit a narrow workspace across pages and restore keyboard focus", async ({ page }) => {
  await mockApp(page);
  const base = "**/api/brands/mockreal-id";
  await page.route(base + "/domains", route => route.fulfill({ json: [{ id: "site", role: "primary", hostname: "example.com", watch_urls: [] }] }));
  await page.route(base + "/seo/domains/site/performance", route => route.fulfill({ json: [{ id: "measurement", url: "https://example.com", scores: {}, metrics: {}, audits: [] }] }));
  await page.route(base + "/competitors", route => route.fulfill({ json: [{ id: "competitor", name: "Example", aliases: [] }] }));
  await page.route(base + "/geo/visibility", route => route.fulfill({ json: { summary: { competitors: {} } } }));
  await page.route(base + "/geo/observations?**", route => route.fulfill({ json: [{ id: "answer", provider_key: "example", observed_at: admin.created_at, mentions: [], citations: [] }] }));
  await page.route(base + "/plan", route => route.fulfill({ json: { summary: {}, setup: [{ id: "task", title: "Review website", section: "setup", category: "business", impact: 1, status: "todo" }], fix: [], routine: [], members: [] } }));
  await page.setViewportSize({ width: 320, height: 800 });
  for (const path of ["/team", "/brand/mockreal/results", "/brand/mockreal/geo/answers", "/brand/mockreal/competitors", "/brand/mockreal/seo/page-performance", "/brand/mockreal/plan"]) {
    await test.step(path, async () => {
      await page.goto(path);
      const trigger = page.getByRole("columnheader").getByRole("button", { name: /^Filter / }).first();
      await expect(trigger).toBeVisible();
      await expect(page.getByRole("columnheader").getByRole("textbox")).toHaveCount(0);
      await expect(page.getByRole("dialog", { name: /^Filter / })).toHaveCount(0);
      await trigger.click();
      const panel = page.getByRole("dialog", { name: /^Filter / });
      await expect(panel).toBeVisible();
      await expect.poll(() => panel.evaluate(el => {
        const bounds = el.getBoundingClientRect();
        return bounds.width > 0 && bounds.left >= 0 && bounds.right <= window.innerWidth && el.scrollWidth <= el.clientWidth;
      })).toBe(true);
      await page.keyboard.press("Escape");
      await expect(trigger).toBeFocused();
    });
  }
});

async function dragPanelEdge(page: Page, name: string, deltaX: number) {
  const handle = page.getByRole("separator", { name, exact: true });
  await handle.hover();
  const bounds = await handle.boundingBox();
  if (!bounds) throw new Error(`Missing resize handle: ${name}`);
  const x = bounds.x + bounds.width / 2;
  const y = bounds.y + bounds.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + deltaX, y, { steps: 5 });
  await page.mouse.up();
}

function panelWidth(panel: Locator) {
  return panel.evaluate(el => Math.round(el.getBoundingClientRect().width));
}

test("menu and chat widths can be dragged independently and survive a reload", async ({ page }) => {
  await mockApp(page);
  await page.setViewportSize({ width: 1440, height: 880 });
  await page.goto("/brand/mockreal/overview");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  const menu = page.locator("aside");
  const chat = page.getByRole("region", { name: "Brand chat" });
  const menuWidth = await panelWidth(menu);
  const chatWidth = await panelWidth(chat);

  await dragPanelEdge(page, "Resize menu", 60);
  await expect.poll(() => panelWidth(menu)).toBe(menuWidth + 60);
  await dragPanelEdge(page, "Resize chat", -90);
  await expect.poll(() => panelWidth(chat)).toBe(chatWidth + 90);
  await dragPanelEdge(page, "Resize chat", 30);
  await expect.poll(() => panelWidth(chat)).toBe(chatWidth + 60);
  await page.reload();
  await expect.poll(() => panelWidth(menu)).toBe(menuWidth + 60);
  await expect.poll(() => panelWidth(chat)).toBe(chatWidth + 60);

  await page.setViewportSize({ width: 1024, height: 800 });
  await expect.poll(() => panelWidth(page.getByRole("main"))).toBeGreaterThanOrEqual(320);
  await page.setViewportSize({ width: 390, height: 844 });
  const overlay = page.getByRole("dialog", { name: "Brand chat" });
  await expect(overlay).toBeVisible();
  expect(await panelWidth(overlay)).toBeLessThanOrEqual(390);
  await page.setViewportSize({ width: 1440, height: 880 });
  await expect.poll(() => panelWidth(chat)).toBe(chatWidth + 60);
  await expect.poll(() => panelWidth(menu)).toBe(menuWidth + 60);
});

test("detail drawers remember dragged widths after reopening and across viewport changes", async ({ page }) => {
  await mockApp(page, { viewer: true });
  await page.route("**/api/brands/mockreal-id/plan", route => route.fulfill({ json: {
    summary: {}, setup: [], business: [], strategy: [], routine: [], manual: [], members: [],
    fix: [{ id: "links", code: 1, title: "Repair links", section: "fix", category: "website", cadence: "once",
      status: "todo", steps: [], target_urls: [], target_keywords: [], evidence: [], suggestions: {} }],
  } }));
  await page.setViewportSize({ width: 1360, height: 800 });
  await page.goto("/brand/mockreal/plan?item=links");
  const drawer = page.getByRole("dialog", { name: "Repair links" });
  const initial = await panelWidth(drawer);
  await dragPanelEdge(page, "Resize drawer", -80);
  await expect.poll(() => panelWidth(drawer)).toBe(initial + 80);
  await drawer.getByRole("button", { name: "Close", exact: true }).click();
  await expect(drawer).toHaveCount(0);
  await page.getByRole("button", { name: "Repair links", exact: true }).click();
  await expect.poll(() => panelWidth(drawer)).toBe(initial + 80);
  await page.reload();
  await expect.poll(() => panelWidth(drawer)).toBe(initial + 80);
  await page.setViewportSize({ width: 390, height: 800 });
  await expect.poll(() => panelWidth(drawer)).toBeLessThanOrEqual(390);
  await page.setViewportSize({ width: 1360, height: 800 });
  await expect.poll(() => panelWidth(drawer)).toBe(initial + 80);
  const handle = drawer.getByRole("separator", { name: "Resize drawer" });
  await handle.press("ArrowRight");
  await expect.poll(() => panelWidth(drawer)).toBeLessThan(initial + 80);
  await handle.press("ArrowLeft");
  await expect.poll(() => panelWidth(drawer)).toBe(initial + 80);
});

test("overview fits the available workspace on phones and beside an open chat", async ({ page }) => {
  await mockApp(page);
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto("/brand/mockreal/overview");
  await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible();
  const main = page.getByRole("main");
  const fits = () => main.evaluate(el => el.scrollWidth <= el.clientWidth);
  await expect.poll(fits).toBe(true);
  await page.setViewportSize({ width: 1024, height: 800 });
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByRole("region", { name: "Brand chat" })).toBeVisible();
  await expect.poll(fits).toBe(true);
});

test("mobile logo button returns to entry navigation", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockApp(page);
  await page.goto("/brand/mockreal/overview");
  await page.locator("header").getByRole("link", { name: "Back to brands" }).click();
  await expect(page.getByRole("heading", { name: "Brands", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Open menu" }).click();
  await page.getByRole("link", { name: "Team", exact: true }).click();
  await expect(page.getByRole("heading", { name: /^Team/ })).toBeVisible();
  await expect.poll(() => page.locator("aside").evaluate((el) => el.getBoundingClientRect().right)).toBeLessThanOrEqual(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath("mobile.png") });
});

test("switching accounts clears the brand and team visibility from the previous session", async ({ page }) => {
  await mockApp(page);
  await page.goto("/team");
  await expect(page.getByRole("row").filter({ hasText: "gary@example.com" })).toBeVisible();
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await page.locator('input[type="email"]').fill(person.email);
  await page.locator('input[autocomplete="current-password"]').fill("test-password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  // A member without admin rights is sent from Team to the brand list.
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("row").filter({ hasText: "gary@example.com" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "System settings" })).toHaveCount(0);
  await expect(page.locator("aside nav").getByRole("link")).toHaveText(["Brands"]);
  await expect(page.getByRole("link", { name: "Open Hirelala", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Open MockReal", exact: true })).toHaveCount(0);
});

test("brand logos can be uploaded, replaced, displayed in the list and removed", async ({ page }) => {
  await mockApp(page);
  await page.goto("/brand/mockreal/settings");
  await page.getByLabel("Brand logo", { exact: true }).setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: PNG });
  await expect(page.getByRole("img", { name: "MockReal logo", exact: true })).toBeVisible();
  await expect(page.locator("main").getByRole("status")).toHaveText("Logo saved");
  await page.getByLabel("Brand logo", { exact: true }).setInputFiles({ name: "replacement.png", mimeType: "image/png", buffer: PNG });
  await expect(page.locator("main").getByRole("status")).toHaveText("Logo saved");
  await page.getByRole("link", { name: "Back to brands" }).first().click();
  const card = page.getByRole("link", { name: "Open MockReal", exact: true });
  await expect(card.getByRole("img", { name: "MockReal logo" })).toBeVisible();
  await expect(page.getByText("View overview", { exact: true })).toHaveCount(0);
  await page.reload();
  await expect(card.getByRole("img", { name: "MockReal logo" })).toBeVisible();
  await card.click();
  await expect(page).toHaveURL(/\/brand\/mockreal\/overview$/);
  await page.getByRole("link", { name: "Settings", exact: true }).first().click();
  await page.getByRole("button", { name: "Remove logo", exact: true }).click();
  await expect(page.getByRole("button", { name: "Remove logo", exact: true })).toHaveCount(0);
  await page.getByRole("link", { name: "Back to brands" }).first().click();
  await expect(card.getByRole("img", { name: "MockReal logo", exact: true })).toHaveCount(0);
});

test("creating a brand can include a logo", async ({ page }) => {
  const requests = await mockApp(page, { empty: true });
  await page.goto("/setup");
  await page.getByPlaceholder("Acme Inc", { exact: true }).fill("New Brand");
  await page.getByLabel("Brand logo", { exact: true }).setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: PNG });
  await expect(page.getByRole("img", { name: "Logo preview" })).toBeVisible();
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await expect(page).toHaveURL(/\/brand\/new-brand\/overview$/);
  await page.getByRole("link", { name: "Back to brands" }).first().click();
  await expect(page.getByRole("link", { name: "Open New Brand" }).getByRole("img", { name: "New Brand logo" })).toBeVisible();
  expect(requests.filter((r) => r.path === "/brands" && r.method === "POST")).toHaveLength(1);
});

test("invalid logo selection shows an error without sending an upload", async ({ page }) => {
  const requests = await mockApp(page);
  await page.goto("/brand/mockreal/settings");
  await page.getByLabel("Brand logo", { exact: true }).setInputFiles({ name: "logo.svg", mimeType: "image/svg+xml", buffer: Buffer.from("<svg/>") });
  await expect(page.getByText("Choose a valid image.", { exact: false })).toBeVisible();
  expect(requests.some((r) => r.path.endsWith("/logo") && r.method === "PUT")).toBe(false);
});

test("retrying a failed logo upload during setup does not duplicate the brand", async ({ page }) => {
  const requests = await mockApp(page, { empty: true });
  let fail = true;
  await page.route("**/api/brands/new-id/logo", async (route) => {
    if (fail && route.request().method() === "PUT") {
      fail = false;
      await route.fulfill({ status: 400, json: { detail: "Choose a valid PNG, JPG or WebP image." } });
    } else await route.fallback();
  });
  await page.goto("/setup");
  await page.getByPlaceholder("Acme Inc", { exact: true }).fill("New Brand");
  await page.getByLabel("Brand logo", { exact: true }).setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: PNG });
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await expect(page.getByText("Your brand is saved.", { exact: false })).toBeVisible();
  await page.getByRole("button", { name: "Finish setup", exact: true }).click();
  await expect(page).toHaveURL(/\/brand\/new-brand\/overview$/);
  expect(requests.filter((r) => r.path === "/brands" && r.method === "POST")).toHaveLength(1);
});

test("viewers cannot upload or remove a brand logo", async ({ page }) => {
  await mockApp(page, { viewer: true });
  await page.goto("/brand/mockreal/settings");
  await expect(page).toHaveURL(/\/brand\/mockreal\/overview$/);
  await expect(page.getByLabel("Brand logo", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Remove logo", exact: true })).toHaveCount(0);
});

for (const role of ["viewer", "editor", "owner"] as const) {
  test(`${role} sees the brand navigation and actions allowed by their role`, async ({ page }) => {
    const requests = await mockApp(page, { role });
    await page.goto("/brand/mockreal/overview");
    const sidebar = page.locator("aside");
    await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible();
    // Wait for membership to resolve before checking absent controls.
    await expect.poll(() => requests.some((r) => r.path === `/brands/${mockreal.id}/members`)).toBe(true);
    if (role !== "viewer") await expect(sidebar.getByRole("button", { name: "Run", exact: true })).toBeVisible();
    else await expect(sidebar.getByRole("button", { name: "Run", exact: true })).toHaveCount(0);
    await expect(sidebar.getByRole("link", { name: "Jobs", exact: true })).toHaveCount(role === "owner" ? 1 : 0);
    // Settings folds open into its sub-pages, so it is a button like the report sections.
    await expect(sidebar.getByRole("button", { name: "Settings", exact: true })).toHaveCount(role === "owner" ? 1 : 0);
    // Brand permissions never grant system or account settings access.
    await expect(sidebar.getByRole("link", { name: /^(Integrations|Team|Workspace settings)$/ })).toHaveCount(0);
    await expect(sidebar.getByRole("button", { name: "System settings" })).toHaveCount(0);
    for (const [route, heading, button] of [
      ["geo/prompts", "Prompts", "Add"],
      ["competitors", "Competitors", "Add"],
      ["competitors/watched-pages", "Watched pages", "Add"],
      ["seo/keywords", "Keywords", "Add"],
      ["plan", "Your growth plan", "Add task"],
    ]) {
      await page.goto(`/brand/mockreal/${route}`);
      await expect(page.getByRole("heading", { name: new RegExp(`^${heading}`), level: 1 })).toBeVisible();
      const add = page.locator("main").getByRole("button", { name: button, exact: true });
      if (role === "viewer") await expect(add).toHaveCount(0);
      else await expect(add.first()).toBeVisible();
      await expect(page.getByRole("button", { name: /^Suggest prompts$|^Suggest competitors$|^Re-run$/ })).toHaveCount(0);
    }
    await page.goto("/brand/mockreal/competitors/keyword-gap");
    await expect(page.getByRole("heading", { name: /^Keyword gap/, level: 1 })).toBeVisible();
    await expect(page.getByRole("button", { name: "Re-run", exact: true })).toHaveCount(0);
    expect(requests.filter((r) => r.method !== "GET")).toEqual([]);
  });
}

for (const role of ["viewer", "editor"] as const) {
  test(`${role} cannot open admin pages by URL`, async ({ page }) => {
    const requests = await mockApp(page, { role });
    for (const section of ["jobs", "settings"]) {
      await page.goto(`/brand/mockreal/${section}`);
      await expect(page).toHaveURL(/\/brand\/mockreal\/overview$/);
      await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible();
    }
    // Integrations is an account page for administrators; a brand member is sent back to the brand list.
    for (const url of ["/integrations", "/integrations/website-data-sources", "/integrations/provider-settings", "/integrations/ai-models", "/integrations/data-provider-status", "/connections", "/providers"]) {
      await page.goto(url);
      await expect(page).toHaveURL(/\/$/);
    }
    expect(requests.some((r) => r.path.startsWith("/integrations/") || r.path.endsWith("/schedules"))).toBe(false);
  });
}

test("brand switching recalculates permissions and hides Run for a viewer", async ({ page }) => {
  await mockApp(page, { role: "owner" });
  await page.goto("/brand/mockreal/settings");
  await expect(page.getByRole("button", { name: "Run", exact: true })).toBeVisible();
  await page.getByRole("combobox", { name: "Current brand" }).selectOption(hirelala.id);
  await expect(page).toHaveURL(/\/brand\/hirelala\/overview$/);
  await expect(page.getByRole("button", { name: "Run", exact: true })).toHaveCount(0);
  await expect(page.locator("aside").getByRole("button", { name: "Settings", exact: true })).toHaveCount(0);
});

test("The up arrow follows the logo and the Run icon sits at the right of Jobs on desktop and mobile", async ({ page }, testInfo) => {
  await mockApp(page, { role: "editor" });
  await page.goto("/brand/mockreal/overview");
  for (const mobile of [false, true]) {
    if (mobile) {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.getByRole("button", { name: "Open menu" }).click();
    }
    const sidebar = page.locator("aside");
    const home = sidebar.getByRole("link", { name: "Back to brands", exact: true });
    const logo = sidebar.getByRole("link", { name: "Seenmesh", exact: true });
    const run = sidebar.getByRole("button", { name: "Run", exact: true });
    const status = sidebar.getByRole("status", { name: "Worker status" });
    await expect(status).toHaveCount(0);
    await expect(run).toHaveText("");
    await expect(run.locator("svg")).toHaveCount(1);
    await expect(home).toHaveAttribute("href", "/");
    await expect(logo).toHaveAttribute("href", "/");
    await expect.poll(() => sidebar.evaluate(el => el.getBoundingClientRect().left)).toBe(0);
    const [h, l, r] = await Promise.all([home, logo, run].map((el) => el.boundingBox()));
    const leftHome = sidebar.getByRole("link", { name: "Home", exact: true });
    await expect(leftHome).toHaveAttribute("href", "/");
    const left = (await leftHome.boundingBox())!;
    expect(left.x + left.width).toBeLessThanOrEqual(l!.x);
    expect(l!.x + l!.width).toBeLessThanOrEqual(h!.x);
    await expect(home.locator("svg.lucide-arrow-up")).toBeVisible();
    const jobs = (await sidebar.getByText("Jobs", { exact: true }).boundingBox())!;
    const nav = (await sidebar.getByRole("navigation").boundingBox())!;
    expect(jobs.x + jobs.width).toBeLessThanOrEqual(r!.x);
    expect(Math.abs(jobs.y + jobs.height / 2 - (r!.y + r!.height / 2))).toBeLessThan(2);
    expect(nav.x + nav.width - (r!.x + r!.width)).toBeLessThanOrEqual(16);
    await page.screenshot({ path: testInfo.outputPath(mobile ? "sidebar-mobile.png" : "sidebar-desktop.png"), animations: "disabled" });
    await run.click();
    const picker = page.getByRole("dialog", { name: "Run jobs" });
    await expect(picker).toBeVisible();
    await expect(page).toHaveURL(/\/overview$/);
    await picker.getByRole("button", { name: "Cancel" }).click();
  }
});

test("Run button shows the active count", async ({ page }) => {
  await mockApp(page, { role: "editor", active: 27 });
  await page.goto("/brand/mockreal/overview");
  await expect(page.getByRole("button", { name: "Running (27)", exact: true })).toBeVisible();
});

test("Recently deleted opens directly and redirects old bookmarks to the empty list", async ({ page }) => {
  await mockApp(page, { viewer: true });
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Recently deleted", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Add", exact: true })).toHaveCount(0);
  for (const path of ["/brands/recently-deleted", "/#recently-deleted"]) {
    await page.goto(path);
    await expect(page).toHaveURL(/\/brands\/recently-deleted$/);
    await expect(page.getByRole("heading", { name: "Recently deleted", level: 1 })).toBeVisible();
    await expect(page.getByText("No recently deleted brands", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: /^Restore / })).toHaveCount(0);
    await page.getByRole("link", { name: "Back to brands" }).click();
    await expect(page).toHaveURL(/\/$/);
  }
});

test("brand settings supports cancelling, retrying and restoring a deletion", async ({ page }) => {
  const requests = await mockApp(page, { owner: true });
  await page.goto("/brand/mockreal/settings");
  const remove = page.getByRole("button", { name: "Delete brand", exact: true });
  let prompt = "";
  page.once("dialog", async dialog => { prompt = dialog.message(); await dialog.dismiss(); });
  await remove.click();
  expect(prompt).toContain("MockReal");
  expect(prompt).toContain("Jobs pause immediately");
  expect(prompt).toContain("7 days");
  expect(requests.some(r => r.method === "DELETE")).toBe(false);
  await page.route("**/api/brands/mockreal-id", route => route.fulfill({ status: 503, json: { detail: "Please retry deletion." } }), { times: 1 });
  page.on("dialog", dialog => dialog.accept());
  await remove.click();
  await expect(page.getByRole("alert")).toContainText("Please retry deletion.");
  await expect(page).toHaveURL(/\/brand\/mockreal\/settings$/);
  await remove.click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("link", { name: "Open MockReal" })).toHaveCount(0);
  const status = page.getByRole("status").filter({ hasText: "MockReal moved to Recently deleted" });
  await expect(status).toBeVisible();
  await expect(status.getByRole("link")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^Restore / })).toHaveCount(0);
  await page.getByRole("link", { name: "Recently deleted", exact: true }).click();
  await expect(page).toHaveURL(/\/brands\/recently-deleted$/);
  await expect(page.getByText(/Jobs are paused/)).toBeVisible();
  const dates = page.locator("main time");
  await expect(dates).toHaveCount(2);
  const times = await dates.evaluateAll(nodes => nodes.map(node => Date.parse(node.getAttribute("datetime")!)));
  expect(times[1] - times[0]).toBe(7 * 86400_000);
  const restore = page.getByRole("button", { name: "Restore MockReal" });
  await page.route("**/api/brands/mockreal-id/restore", route => route.fulfill({ status: 409, json: { detail: "Active brand limit reached." } }), { times: 1 });
  await restore.click();
  await expect(page.getByRole("alert")).toContainText("Active brand limit reached.");
  await restore.click();
  await expect(page.getByRole("status").filter({ hasText: "MockReal restored." })).toBeVisible();
  await expect(page).toHaveURL(/\/brands\/recently-deleted$/);
  await expect(page.getByText("No recently deleted brands", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Back to brands" }).click();
  await expect(page.getByRole("link", { name: "Open MockReal" })).toBeVisible();
});

test("batch brand deletion retries only failed selections and restores the last brand", async ({ page }) => {
  await mockApp(page);
  const deleted: string[] = [];
  await page.route("**/api/brands/*-id", async route => {
    if (route.request().method() !== "DELETE") return route.fallback();
    const id = route.request().url().split("/").pop()!;
    deleted.push(id);
    if (id === hirelala.id && deleted.length === 2) {
      await route.fulfill({ status: 503, json: { detail: "Try again" } });
    } else await route.fallback();
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Add", exact: true }).press("Tab");
  const recent = page.getByRole("link", { name: "Recently deleted", exact: true });
  await expect(recent).toBeFocused();
  await page.getByRole("checkbox", { name: "Select all matching rows" }).check();
  const prompts: string[] = [];
  page.on("dialog", async dialog => { prompts.push(dialog.message()); await dialog.accept(); });
  const remove = page.getByRole("button", { name: "Delete selected brands" });
  await remove.click();
  await expect(page.getByRole("alert")).toContainText("1 failed");
  expect(prompts[0]).toContain("2 selected brands");
  expect(prompts[0]).toContain("7 days");
  await expect(page.getByRole("button", { name: "Restore MockReal" })).toHaveCount(0);
  await remove.click();
  await expect(remove).toHaveCount(0);
  expect(deleted).toEqual([mockreal.id, hirelala.id, hirelala.id]);
  await expect(page.getByText("No active brands")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Restore / })).toHaveCount(0);
  await recent.click();
  await expect(page).toHaveURL(/\/brands\/recently-deleted$/);
  await expect(page.getByRole("button", { name: /^Restore / })).toHaveCount(2);
  await page.reload();
  await page.getByRole("button", { name: "Restore Hirelala" }).click();
  await expect(page.getByRole("button", { name: "Restore Hirelala" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Restore MockReal" })).toBeVisible();
  await page.getByRole("link", { name: "Back to brands" }).click();
  await expect(page.getByRole("link", { name: "Open Hirelala" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Open MockReal" })).toHaveCount(0);
});

test("team batch selection excludes the current account from deletion and exports a subset", async ({ page }) => {
  await mockApp(page);
  await page.goto("/team");
  const header = page.getByRole("columnheader").getByRole("checkbox", { name: "Select all matching rows" });
  await page.getByRole("button", { name: "Export CSV" }).click();
  await expect(page.getByRole("button", { name: "Export 2 rows" })).toBeVisible();
  await page.keyboard.press("Escape");
  await header.check();
  await page.getByLabel("Batch action", { exact: true }).selectOption("Delete");
  await expect(page.getByRole("button", { name: "Delete", exact: true }).first()).toBeDisabled();
  await page.getByRole("row").getByRole("checkbox", { name: "Select gary@example.com" }).uncheck();
  await expect(header).toHaveJSProperty("indeterminate", true);
  await expect(page.getByRole("checkbox", { name: "Select alex@example.com" })).toBeChecked();
  await page.getByRole("button", { name: "Export CSV" }).click();
  const download = page.waitForEvent("download");
  await page.getByRole("dialog", { name: "Export CSV" }).getByRole("button", { name: "Export 1 row" }).click();
  const csv = await readFile((await (await download).path())!, "utf8");
  expect(csv).toContain(person.email);
  expect(csv).not.toContain(admin.email);
});

test("header selects matching accounts across pages and filters drop hidden selections", async ({ page }) => {
  await mockApp(page);
  const accounts = Array.from({ length: 30 }, (_, i) => ({
    ...person, id: `person-${i}`, name: `Member ${i}`, email: `member-${i}@example.com`,
  }));
  await page.route("**/api/users", route => route.fulfill({ json: accounts }));
  await page.goto("/team");
  const header = page.getByRole("columnheader").getByRole("checkbox");
  await header.check();
  await page.getByRole("button", { name: "Next page" }).click();
  const visible = page.getByRole("row").getByRole("checkbox", { name: /^Select member-/ });
  await expect(visible.first()).toBeChecked();
  await visible.first().uncheck();
  await expect(header).toHaveJSProperty("indeterminate", true);
  const panel = await openColumnFilter(page, "Person");
  await panel.getByPlaceholder("Filter person…").fill("member-1@example.com");
  await panel.getByPlaceholder("Filter person…").press("Enter");
  await page.keyboard.press("Escape");
  await expect(page.getByText("1 selected", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Export CSV" }).click();
  await expect(page.getByRole("button", { name: "Export 1 row" })).toBeVisible();
});

test("Team toolbar searches brand assignments and the Person header searches names and emails", async ({ page }) => {
  await mockApp(page);
  await page.goto("/team");
  const search = page.getByPlaceholder("Filter people or brands…");
  await search.fill("Hirelala");
  await search.press("Enter");
  await expect(page.getByRole("row").filter({ hasText: person.email })).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: admin.email })).toHaveCount(0);
  const panel = await openColumnFilter(page, "Person");
  const personSearch = panel.getByPlaceholder("Filter person…");
  await personSearch.fill("Hirelala");
  await personSearch.press("Enter");
  await expect(page.getByText("No matching people.")).toBeVisible();
  await panel.getByRole("button", { name: "Clear filter" }).click();
  await page.keyboard.press("Escape");
  await expect(search).toHaveValue("Hirelala");
  await page.getByRole("button", { name: "Export CSV" }).click();
  await expect(page.getByRole("button", { name: "Export 1 row" })).toBeVisible();
});

test("RSS URLs and Google News belong to each brand while article limits stay in System settings", async ({ page }) => {
  const requests = await mockApp(page);
  const rss = { key: "rss", vendor: "RSS", vendor_url: "", display_name: "RSS feed", category: "brand",
    description: "Collect feed entries", scope: "account", requires_connection: false, credential_fields: [],
    config_fields: [{ key: "fetch_full_text", label: "Read the full article", type: "boolean", default: true },
      { key: "max_article_fetches", label: "Articles to read per run", type: "number", default: 25 }], features: [] };
  const bing = { ...rss, key: "bing_webmaster", vendor: "Microsoft", display_name: "Bing Webmaster", requires_connection: true };
  await page.route("**/api/integrations/providers", route => route.fulfill({ json: {
    categories: { brand: "Brand" }, planned: [], providers: [rss, bing],
  } }));
  await page.goto("/brand/mockreal/settings/data-sources");
  await expect(page.getByRole("heading", { name: "Data sources", exact: true })).toBeVisible();
  await expect(page.getByText("Website data sources", { exact: true })).toBeVisible();
  await expect(page.getByText("AI analyst", { exact: true })).toHaveCount(0);
  const urls = page.getByLabel("RSS / Atom feed URLs");
  const googleNews = page.getByLabel("Include Google News searches");
  await expect(urls).toHaveValue("");
  await expect(googleNews).not.toBeChecked();
  await page.getByRole("button", { name: /Import previous account feeds/ }).click();
  await expect(urls).toHaveValue("https://example.org/legacy");
  expect(requests.some(r => r.path.endsWith("/rss") && r.method === "PUT")).toBe(false);
  await urls.fill(" https://example.org/blog  \nhttps://example.org/blog\n");
  await googleNews.check();
  await expect(page.getByText("MockReal · Rival")).toBeVisible();
  await page.getByRole("button", { name: "Save feeds" }).click();
  await expect(page.getByText("Feeds saved")).toBeVisible();
  expect(requests.find(r => r.path === "/brands/mockreal-id/rss" && r.method === "PUT")?.body)
    .toEqual({ feeds: ["https://example.org/blog"], google_news: true });
  await page.goto("/brand/hirelala/settings/data-sources");
  await expect(urls).toHaveValue("");
  await expect(googleNews).not.toBeChecked();
  await page.goto("/brand/mockreal/settings/data-sources");
  await expect(urls).toHaveValue("https://example.org/blog");
  await expect(googleNews).toBeChecked();
  expect(requests.some(r => r.path === "/integrations/connections")).toBe(false);

  await page.route("**/api/integrations/provider-status", route => {
    const editable = { id: "rss", name: "RSS feed", provider_keys: ["rss"] };
    return route.fulfill({ json: [{ ...editable, editable, configured: true, environment_variables: [], environment: [], checks: [] }] });
  });
  await page.goto("/integrations/provider-settings");
  await page.getByRole("button", { name: "Configure RSS feed" }).click();
  const dialog = page.getByRole("dialog", { name: "Configure RSS feed" });
  await expect(dialog.locator("textarea")).toHaveCount(0);
  await expect(dialog.getByLabel("Read the full article")).toBeChecked();
  await dialog.getByLabel("Articles to read per run").fill("10");
  await expect(dialog.getByText("Display name", { exact: true })).toHaveCount(0);
  await expect(dialog.getByText("Used by", { exact: true })).toHaveCount(0);
  await dialog.getByRole("button", { name: "Save", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  const saved = requests.find(r => r.path === "/integrations/configurations" && r.method === "PUT");
  expect(saved?.body).toEqual([{ provider_key: "rss", config: { fetch_full_text: true, max_article_fetches: 10 } }]);
  await page.getByRole("link", { name: "Integrations", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Bing Webmaster" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Add", exact: true })).toHaveCount(0);
});

test("inviting a workspace administrator skips individual brand assignments", async ({ page }) => {
  const requests = await mockApp(page, { mail: true });
  await page.goto("/team");
  await page.getByRole("button", { name: "Invite", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Invite a person" });
  await dialog.getByLabel("Email", { exact: true }).fill("admin2@example.com");
  await dialog.getByRole("radiogroup", { name: "MockReal role" }).getByRole("radio", { name: "Editor" }).check();
  await dialog.getByRole("combobox", { name: "Workspace role" }).selectOption("admin");
  await expect(dialog.getByRole("group", { name: "Brand access" })).toHaveCount(0);
  await dialog.getByRole("button", { name: "Send invitation" }).click();
  await expect(dialog.getByText("Invitation sent to admin2@example.com.", { exact: false })).toBeVisible();
  expect(requests.find(r => r.path === "/invitations" && r.method === "POST")?.body)
    .toEqual({ email: "admin2@example.com", role: "admin", brand_assignments: [] });
  await dialog.getByRole("button", { name: "Done" }).click();
  await expect(page.getByRole("region", { name: "Pending invitations" }).getByRole("row").filter({ hasText: "admin2@example.com" }))
    .toContainText("All brands · Workspace administrator");
});

test("brand rows highlight configured sources and warn only for GA4 and GSC", async ({ page }) => {
  const requests = await mockApp(page);
  const configured = { google_analytics_4: "ready", google_search_console: "ready", bing_webmaster: "missing" };
  await page.route("**/api/brands", route => route.fulfill({ json: [
    { ...mockreal, website_sources: { ...configured, google_search_console: "check", bing_webmaster: "ready" } },
    { ...hirelala, website_sources: configured },
  ] }));
  await page.route("**/api/brands/mockreal-id/domains", route => route.fulfill({ json: [
    { id: "site-1", hostname: "mockreal.com", base_url: "https://mockreal.com", role: "primary", is_active: true },
  ] }));
  await page.route("**/api/integrations/property-bindings?domain_id=site-1", route => route.fulfill({ json: {
    domains: [{ id: "site-1", hostname: "mockreal.com" }], providers: {},
  } }));
  await page.route("**/api/brands/mockreal-id/scorecard", r => r.fulfill({ json: {
    economics: {}, revenue: { inputs: {}, currency: "USD", formula: "", caveats: [] },
  } }));
  await page.goto("/");
  const brands = page.getByRole("list", { name: "Brands" });
  await expect(brands.getByRole("alert")).toHaveCount(1);
  await expect(brands.getByRole("img", { name: "Google Analytics 4 · Configured" })).toHaveCount(2);
  await expect(brands.getByRole("img", { name: "Google Search Console · Needs attention" })).toHaveClass(/grayscale/);
  await expect(brands.getByRole("img", { name: "Bing Webmaster Tools · Configured" })).not.toHaveClass(/grayscale/);
  expect(requests.some(r => r.path.startsWith("/integrations/"))).toBe(false);
  await brands.getByRole("link", { name: "Check GSC for MockReal" }).click();
  await expect(page).toHaveURL(/mockreal\/settings\/data-sources$/);
  const card = page.locator("#website-sources");
  await expect(card.getByRole("link", { name: /Connect GSC/ })).toHaveAttribute("href", "/integrations/website-data-sources#google_search_console");
  await expect(card.getByRole("link", { name: /Connect GA4/ })).toBeVisible();
  await expect(card.getByRole("link", { name: /Connect Bing/ })).toBeVisible();
  const headings = page.getByRole("heading", { name: /Website data sources|Brand monitoring/ });
  await expect(headings).toHaveText(["Website data sources", "Brand monitoring"]);
});

test("administrators manage website logins separately from the shared analyst", async ({ page }) => {
  await mockApp(page);
  const modelOptions = ["openai", "gemini"].map(id => ({
    id, provider: id, label: id, available: true, can_analyze: true, model: id + "-visibility", analysis_model: id + "-analysis",
  }));
  let models = { analyst: { source: "openai", model: "openai-analysis" }, visibility: [{ source: "openai", model: "openai-visibility" }] };
  let grant = "grant-one";
  const options = ["grant-one", "grant-two"].map(id => ({
    connection_id: id, connection_name: id === "grant-one" ? "Google Search Console" : "Agency account", value: "sc-domain:mockreal.com", label: "mockreal.com", detail: "",
  }));
  await page.route("**/api/integrations/provider-status", route => route.fulfill({ json: [
    { id: "Gemini", name: "Gemini", provider_keys: ["gemini"], configured: true, environment: [], environment_variables: [] },
  ] }));
  await page.route("**/api/integrations/llm-settings", route => {
    if (route.request().method() === "PUT") {
      models = route.request().postDataJSON();
      return route.fulfill({ status: 204 });
    }
    return route.fulfill({ json: { ...models, options: modelOptions } });
  });
  let catalogRefreshes = 0;
  let catalogReads = 0;
  await page.route("**/api/integrations/llm-settings/models?*", route => {
    if (new URL(route.request().url()).searchParams.has("refresh")) catalogRefreshes++;
    else catalogReads++;
    return route.fulfill({ json: catalogRefreshes ? ["custom-analysis", "second-model"] : ["second-model"] });
  });
  let reloads = 0;
  await page.route("**/api/integrations/property-bindings/refresh", route => {
    reloads++;
    return route.fulfill({ json: { errors: [] } });
  });
  await page.route("**/api/brands/mockreal-id/domains", route => route.fulfill({ json: [
    { id: "site-1", hostname: "mockreal.com", base_url: "https://mockreal.com", role: "primary", is_active: true },
  ] }));
  await page.route("**/api/integrations/property-bindings?domain_id=site-1", route => route.fulfill({ json: {
    domains: [{ id: "site-1", brand_name: "MockReal", hostname: "mockreal.com", base_url: "https://mockreal.com",
      gsc_property: options[0].value, gsc_connection_id: grant, ga4_property: "123", ga4_connection_id: "ga-grant", bing_site_url: null }],
    providers: { google_search_console: { connected: true, error: null, options }, google_analytics_4: { connected: true, error: null, options: [
      { connection_id: "ga-grant", connection_name: "Google Analytics 4", account_id: "456", value: "123", label: "MockReal (123)", detail: "Hireland · mockreal.com" },
    ] } },
  } }));
  await page.route("**/api/integrations/property-bindings/site-1", route => {
    const body = route.request().postDataJSON();
    expect(body).toMatchObject({ field: "gsc_property", value: options[0].value, connection_id: "grant-two" });
    grant = body.connection_id;
    return route.fulfill({ status: 204 });
  });
  await page.goto("/workspace");
  await expect(page.getByText("AI analyst", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "LLM settings" })).toHaveCount(0);
  await page.getByRole("button", { name: "System settings", exact: true }).click();
  await page.getByRole("link", { name: "AI models" }).click();
  const form = page.getByRole("form", { name: "AI models" });
  const selector = form.getByLabel("Analysis provider");
  await selector.selectOption("gemini");
  await form.getByRole("button", { name: "Refresh analysis models" }).click();
  await form.getByLabel("Analysis model", { exact: true }).fill("custom-an");
  await expect(form.getByRole("option", { name: "second-model" })).toHaveCount(0);
  await form.getByRole("option", { name: "custom-analysis", exact: true }).click();
  expect(catalogRefreshes).toBe(1);
  await expect(form.getByLabel("Chat provider")).toHaveValue("");
  await form.getByLabel("Chat provider").selectOption("openai");
  await form.getByLabel("Chat model", { exact: true }).fill("chat-only");
  await form.getByRole("option", { name: "Use “chat-only”" }).click();
  await form.getByRole("button", { name: "Add source" }).click();
  await form.getByLabel("Visibility provider").last().selectOption("openai");
  await form.getByLabel("Visibility model", { exact: true }).last().fill("second");
  await form.getByRole("option", { name: "second-model", exact: true }).click();
  await form.getByRole("button", { name: "Save" }).click();
  await expect(form.getByText("Saved", { exact: true })).toBeVisible();
  expect(models.visibility).toHaveLength(2);
  const previousReads = catalogReads;
  await page.getByRole("link", { name: "Data providers" }).click();
  await page.getByRole("link", { name: "AI models" }).click();
  await expect(form.getByText("custom-analysis", { exact: true })).toBeVisible();
  expect(catalogReads).toBe(previousReads);
  expect(catalogRefreshes).toBe(1);
  await selector.selectOption("openai");
  await form.getByRole("button", { name: "Reset" }).click();
  await expect(selector).toHaveValue("gemini");
  await page.route("**/api/integrations/google/status", r => r.fulfill({ json: { configured: true } }));
  await page.route("**/api/integrations/bing/status", r => r.fulfill({ json: { configured: true } }));
  await page.route("**/api/integrations/connections", route => route.fulfill({ json: [{ id: "ga-grant", provider_key: "google_analytics_4", provider_account_id: "118000000000415", display_name: "Google Analytics 4",
    is_enabled: true, status: "healthy", config: { auth_mode: "oauth" }, credential_preview: {} }, ...options.map(o => ({
    id: o.connection_id, provider_key: "google_search_console", display_name: o.connection_name, provider_account_id: o.connection_id === "grant-one" ? "118000000000415" : "987654321012345",
    is_enabled: true, status: "healthy", config: { auth_mode: o.connection_id === "grant-one" ? "oauth" : "service_account" }, credential_preview: {},
  }))] }));
  await page.goto("/integrations/website-data-sources");
  const analyticsLogins = page.getByRole("list", { name: "Google Search Console connections" });
  const loginId = analyticsLogins.getByText("11800...00415", { exact: true });
  await loginId.hover();
  await expect(page.getByRole("tooltip")).toHaveText("118000000000415");
  await loginId.focus();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("tooltip")).toHaveCount(0);
  await expect(analyticsLogins).not.toContainText("456");
  await expect(page.getByRole("table")).toHaveCount(0);
  await expect(page.getByRole("combobox")).toHaveCount(0);
  const property = page.getByRole("combobox", { name: "Search Console property for mockreal.com" });
  await expect(page.getByRole("region").getByRole("heading", { level: 2 })).toHaveText(["Google Search Console", "Google Analytics 4", "Bing Webmaster Tools"]);
  for (const heading of await page.getByRole("region").getByRole("heading", { level: 2 }).all()) {
    await expect(heading.locator("img")).toHaveAttribute("src", /^\/assets\/logos\/dashboard-icons\/(google-search-console|google-analytics|microsoft-bing)\.svg$/);
    await expect.poll(() => heading.locator("img").evaluate(img => (img as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
    const fillsHeading = await heading.evaluate(el => Math.abs(el.firstElementChild!.getBoundingClientRect().width - el.clientWidth) < 1);
    expect(fillsHeading).toBe(true);
  }
  for (const [name, link] of [["Google Search Console", "Search Console API"], ["Google Analytics 4", "Analytics Admin API"], ["Bing Webmaster Tools", "Bing Webmaster Tools"]]) {
    const help = page.getByRole("button", { name: `${name} setup steps` });
    const popup = page.getByRole("dialog", { name: `${name} setup steps` });
    const setupLink = popup.getByRole("link", { name: link, exact: true });
    await expect(help).toHaveAttribute("aria-expanded", "false");
    await help.click();
    await expect(setupLink).toBeVisible();
    await setupLink.focus();
    await expect(setupLink).toBeFocused();
    await setupLink.press("Escape");
    await expect(popup).toBeHidden();
    await expect(help).toBeFocused();
  }
  const accounts = page.getByRole("region", { name: "Google Search Console" });
  await expect(accounts.getByRole("listitem").first()).toContainText("11800...00415");
  await expect(accounts).toContainText("98765...12345");
  await expect(accounts.getByText("OAuth", { exact: true })).toBeVisible();
  await expect(accounts.getByText("Service Account", { exact: true })).toBeVisible();
  await expect(accounts.getByRole("button", { name: "Edit" })).toHaveCount(0);
  await page.route("**/api/integrations/connections/grant-one/check", r => r.fulfill({ json: { ok: true, message: "Grant verified" } }));
  await accounts.getByRole("button", { name: /Actions for/ }).first().click();
  const actions = page.getByRole("dialog", { name: /Actions for Google Search Console/ });
  await expect(actions.getByRole("button", { name: "Reconnect" })).toBeVisible();
  await expect(actions.getByRole("button", { name: "Remove" })).toBeVisible();
  await actions.getByRole("button", { name: "Test connection" }).click();
  await expect(actions).toBeHidden();
  await expect(accounts.getByText("Grant verified")).toBeVisible();
  await expect(accounts.getByRole("listitem").first()).not.toContainText("GSC");
  await expect(page.getByText("Hireland · mockreal.com", { exact: true })).toHaveCount(0);
  await expect(accounts.getByRole("button", { name: "Add", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "System settings", exact: true }).click();
  await page.getByRole("link", { name: "AI models" }).click();
  await expect(selector).toHaveValue("gemini");
  await expect(form.getByLabel("Chat provider")).toHaveValue("openai");
  await expect(form.getByText("chat-only", { exact: true })).toBeVisible();
  await expect(form.getByText("custom-analysis", { exact: true })).toBeVisible();
  await expect(form.getByText("second-model", { exact: true })).toBeVisible();
  await page.goto("/brand/mockreal/settings/data-sources");
  const sources = page.locator("#website-sources");
  await expect(sources.getByRole("combobox").first()).toHaveAccessibleName("Analytics property for mockreal.com");
  const ga4 = page.getByRole("combobox", { name: "Analytics property for mockreal.com" });
  await ga4.click();
  await expect(sources.getByText("Google Analytics 4", { exact: true })).toBeVisible();
  await expect(page.getByRole("option", { name: "MockReal 456 / 123" })).toBeVisible();
  await ga4.press("Escape");
  await property.click();
  await expect(sources.getByText("Google Search Console", { exact: true })).toBeVisible();
  await expect(page.getByRole("option", { name: "mockreal.com grant-on", exact: true })).toBeVisible();
  await page.getByRole("option", { name: "mockreal.com grant-tw", exact: true }).click();
  await expect.poll(() => grant).toBe("grant-two");
  await page.goto("/brand/mockreal/settings/data-sources");
  await expect(sources).toContainText("grant-tw");
  expect(reloads).toBe(0);
  await page.getByRole("button", { name: "Reload properties" }).click();
  await expect.poll(() => reloads).toBe(1);
  await expect(sources).toContainText("grant-tw");
});

test("brand chat answers follow-ups, keeps the conversation when collapsed and resets on brand switch", async ({ page }) => {
  await mockApp(page);
  const messages: {question: string; conversation_id: string; request_id: string}[] = [];
  await page.route("**/api/brands/mockreal-id/chat", route => {
    messages.push(route.request().postDataJSON());
    return route.fulfill({ json: { answer: "Organic sessions fell by 18.", conversation_id: "saved-chat", sources: [{ label: "Monthly website traffic", path: "/overview" }] } });
  });
  await page.route("**/api/brands/mockreal-id/chat/conversations/saved-chat", route => route.fulfill({ json: {
    id: "saved-chat", exchanges: [{ question: messages[0].question, answer: "Organic sessions fell by 18.",
      request_id: messages[0].request_id, status: "complete", sources: [{ label: "Monthly website traffic", path: "/overview" }] }],
  } }));
  await page.goto("/brand/mockreal/overview");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await page.getByRole("button", { name: "Why did traffic change last month?" }).click();
  await expect(page.getByText("Organic sessions fell by 18.", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Monthly website traffic" })).toHaveAttribute("href", "/brand/mockreal/overview");
  await page.getByRole("button", { name: "Collapse brand chat" }).click();
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await page.reload();
  await expect(page.getByText("Organic sessions fell by 18.", { exact: true })).toBeVisible();
  await page.getByRole("textbox", { name: "Question about this brand" }).fill("Which landing page?");
  await page.getByRole("button", { name: "Send question" }).click();
  await expect.poll(() => messages.length).toBe(2);
  expect(messages[0].conversation_id).toBeNull();
  expect(messages[1].conversation_id).toBe("saved-chat");
  expect(messages[1].request_id).not.toBe(messages[0].request_id);
  await page.getByLabel("Current brand").selectOption(hirelala.id);
  await expect(page.getByRole("textbox", { name: "Question about this brand" })).toBeVisible();
  await expect(page.getByText("Organic sessions fell by 18.", { exact: true })).toHaveCount(0);
  await page.goto("/workspace");
  await expect(page.getByRole("heading", { name: /^Workspace/, level: 1 })).toBeVisible();
  await expect(page.getByRole("button", { name: "Ask", exact: true })).toHaveCount(0);
});

test("brand chat uses the latest workspace position and sends Markdown for page questions", async ({ page }) => {
  await mockApp(page);
  await page.setViewportSize({ width: 1360, height: 720 });
  const snapshots: { url: string; title: string; section: string; scroll_percent: number; markdown?: string }[] = [];
  const taskTitle = "Repair canonical links";
  await page.route("**/api/brands/mockreal-id/plan", route => route.fulfill({ json: {
    summary: {}, setup: [], business: [], strategy: [], routine: [], manual: [], members: [],
    fix: [{ id: "links", code: 7, title: taskTitle, section: "fix", category: "website", cadence: "once", status: "done" }],
  } }));
  await page.route("**/api/brands/mockreal-id/chat", route => {
    snapshots.push(route.request().postDataJSON().page_context);
    return route.fulfill({ json: { answer: `Chat reply ${snapshots.length}`, conversation_id: "saved-chat", sources: [] } });
  });
  await page.goto("/brand/mockreal/overview?access_token=test-only-secret");
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  const question = page.getByRole("textbox", { name: "Question about this brand" });
  await expect(page.getByRole("region", { name: "Brand chat" }).locator("form")).toHaveCSS("border-top-width", "0px");
  async function ask(text: string) {
    const count = snapshots.length + 1;
    await question.fill(text);
    await question.press("Enter");
    await expect(page.getByText(`Chat reply ${count}`, { exact: true })).toBeVisible();
    return snapshots[count - 1];
  }

  const general = await ask("Write a birthday greeting for my cousin.");
  expect(general).toMatchObject({ url: "/brand/mockreal/overview", title: "Overview", scroll_percent: 0 });
  expect(general.markdown).toBeUndefined();

  const main = page.getByRole("main");
  await main.evaluate(el => { el.scrollTop = el.scrollHeight; });
  const report = await ask("Explain the section I am looking at.");
  expect(report.scroll_percent).toBe(100);
  expect(report.section).toBeTruthy();
  expect(report.markdown).toMatch(/^## Traditional search/m);
  expect(report.markdown).not.toContain("Chat reply 1");

  await page.getByRole("navigation").getByRole("link", { name: "Growth Plan" }).click();
  await expect(page.getByRole("heading", { name: "Your growth plan" })).toBeVisible();
  await main.getByText("Total", { exact: true }).click();
  await expect(main.getByRole("button", { name: taskTitle })).toBeVisible();
  const plan = await ask("Why repair canonical links?");
  expect(plan.url).toBe("/brand/mockreal/plan?status=all");
  expect(plan.markdown).toContain("# Your growth plan");
  expect(plan.markdown).toContain(taskTitle);
  expect(plan.markdown).not.toContain("## Traditional search");
});

test("mobile brand chat keeps a failed question available to retry", async ({ page }) => {
  await mockApp(page, { viewer: true });
  await page.setViewportSize({ width: 390, height: 844 });
  const attempts: { request_id: string; page_context: { markdown?: string } }[] = [];
  await page.route("**/api/brands/mockreal-id/chat", route => {
    attempts.push(route.request().postDataJSON());
    return attempts.length === 1
      ? route.fulfill({ status: 502, json: { detail: "The analyst is unavailable." } })
      : route.fulfill({ json: { answer: "Review plan item 3.", sources: [{ label: "Growth Plan", path: "/plan" }] } });
  });
  await page.goto("/brand/mockreal/overview");
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  const drawer = page.getByRole("dialog", { name: "Brand chat" });
  await drawer.getByRole("textbox").fill("Summarize this page.");
  await drawer.getByRole("button", { name: "Send question" }).click();
  await expect(drawer.getByRole("alert")).toHaveText("The analyst is unavailable.");
  await expect(drawer.getByRole("textbox")).toHaveValue("Summarize this page.");
  await drawer.getByRole("button", { name: "Send question" }).click();
  await expect(drawer.getByText("Review plan item 3.")).toBeVisible();
  expect(attempts[0].page_context.markdown).toContain("# Overview");
  expect(attempts[1].request_id).toBe(attempts[0].request_id);
  await drawer.getByRole("button", { name: "Collapse brand chat" }).click();
  await expect(drawer).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("button", { name: "Ask", exact: true })).toBeVisible();
});

test("brand chat renders Markdown while streaming and when the response finishes", async ({ page }) => {
  await mockApp(page);
  await page.addInitScript(() => {
    const fetch = window.fetch.bind(window);
    window.fetch = (url, init) => {
      if (!String(url).endsWith("/chat")) return fetch(url, init);
      const encoder = new TextEncoder();
      const body = new ReadableStream({
        start(controller) {
          controller.enqueue(encoder.encode('data: {"type":"report","label":"Growth Plan"}\n\n'));
          (window as any).sendChatChunk = (chunk: string) => controller.enqueue(encoder.encode(chunk));
        },
      });
      return Promise.resolve(new Response(body, { headers: { "Content-Type": "text/event-stream" } }));
    };
  });
  await page.goto("/brand/mockreal/overview");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await page.getByRole("button", { name: "What should I work on first?" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Checking Growth Plan" })).toBeVisible();
  await page.evaluate(() => (window as any).sendChatChunk('data: {"type":"te'));
  await page.evaluate(() => (window as any).sendChatChunk('xt","text":"## Next steps\\n\\n- **Review"}\n\n'));
  const log = page.getByRole("log");
  await expect(log.getByRole("heading", { name: "Next steps", level: 2 })).toBeVisible();
  await page.evaluate(() => (window as any).sendChatChunk('data: {"type":"text","text":" the plan**"}\n\n'));
  await expect(log.getByRole("listitem").locator("strong")).toHaveText("Review the plan");
  await expect(page.getByRole("textbox", { name: "Question about this brand" })).toHaveAttribute("readonly", "");
  const answer = [
    "## Next steps", "- **Review the plan**", "Compare [traffic](https://example.com/traffic) with `visits`.",
    "| Channel | Visits |\n| --- | ---: |\n| Organic | 18 |",
    '<input aria-label="Embedded control">', "[Unsupported link](data:text/plain,example)",
  ].join("\n\n");
  await page.evaluate(answer => (window as any).sendChatChunk("data: " + JSON.stringify({
    type: "done", conversation_id: "saved-chat", answer, sources: [{ label: "Growth Plan", path: "/plan" }],
  }) + "\n\n"), answer);
  await expect(log.getByRole("link", { name: "Growth Plan" })).toBeVisible();
  await expect(log.getByRole("link", { name: "traffic" })).toHaveAttribute("href", "https://example.com/traffic");
  await expect(log.locator("code")).toHaveText("visits");
  await expect(log.getByRole("table").getByRole("cell", { name: "18" })).toBeVisible();
  await expect(log.locator("input, a[href^='data:']")).toHaveCount(0);
});

test("brand chat history survives reload and supports reopening, creating and deleting chats", async ({ page }) => {
  await mockApp(page);
  const base = "/api/brands/mockreal-id/chat/conversations";
  const old = { id: "old-chat", title: "Traffic last month", updated_at: admin.created_at };
  const fresh = { ...old, id: "new-chat", title: "New chat" };
  let history = [old];
  await page.route("**" + base, route => {
    if (route.request().method() === "POST") {
      history = [fresh, ...history];
      return route.fulfill({ json: fresh });
    }
    return route.fulfill({ json: history });
  });
  await page.route("**" + base + "/old-chat", route => {
    if (route.request().method() === "DELETE") {
      history = history.filter(c => c.id !== old.id);
      return route.fulfill({ status: 204 });
    }
    return route.fulfill({ json: { ...old, exchanges: [{ question: old.title, answer: "**Organic traffic rose.**",
      sources: [{ label: "Website analytics", path: "/overview" }], status: "complete", request_id: "first" }] } });
  });
  await page.goto("/brand/mockreal/overview");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByText("Organic traffic rose.")).toBeVisible();
  await page.getByRole("button", { name: "New chat", exact: true }).click();
  const question = page.getByRole("textbox", { name: "Question about this brand" });
  await question.fill("Unsent question");
  await page.getByRole("button", { name: "History", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Chat history" })).toBeVisible();
  expect(history).toEqual([old]);
  await page.reload();
  await expect(page.getByRole("button", { name: "Why did traffic change last month?" })).toBeVisible();
  await expect(page.getByText("Organic traffic rose.")).toHaveCount(0);
  await page.getByRole("button", { name: "History", exact: true }).click();
  await page.getByRole("button", { name: /^Traffic last month/ }).click();
  await expect(page.getByText("Organic traffic rose.")).toBeVisible();
  await page.reload();
  await expect(page.getByRole("log").locator("strong")).toHaveText("Organic traffic rose.");
  await expect(page.getByRole("log").getByRole("link", { name: "Website analytics" })).toBeVisible();
  await page.getByRole("button", { name: "History", exact: true }).click();
  page.once("dialog", dialog => dialog.accept());
  await page.getByRole("button", { name: "Delete Traffic last month" }).click();
  await expect(page.getByRole("button", { name: /^Traffic last month/ })).toHaveCount(0);
  expect(history).toEqual([]);
});

test("switching accounts shows only that account's brands and survives refresh", async ({ page }) => {
  await mockApp(page);
  const own = { id: "own", name: "Gary", email: admin.email, is_own: true, role: "admin" };
  const client = { id: "client", name: "Client", email: "client@example.com", is_own: false, role: "member" };
  let joined = true;
  await page.route("**/api/auth/workspaces", route => {
    const accounts = joined ? [own, client] : [own];
    const preferred = route.request().headers()["x-preferred-account-id"];
    const selected = accounts.find(a => a.id === preferred) ?? own;
    return route.fulfill({ json: accounts.map(a => ({ ...a, is_selected: a.id === selected.id })) });
  });
  await page.route("**/api/auth/login", route => route.fulfill({ json: { token: "new-login", user: admin } }));
  await page.route("**/api/auth/workspaces/client/membership", route => {
    expect(route.request().method()).toBe("DELETE");
    joined = false;
    return route.fulfill({ status: 204 });
  });
  await page.route("**/api/brands", route => route.fulfill({
    json: route.request().headers()["x-account-id"] === client.id ? [hirelala] : [mockreal],
  }));
  for (const path of ["/providers", "/team", "/workspace"]) {
    await page.goto(path);
    await expect(page.locator("aside").getByRole("button", { name: "Switch workspace" })).toBeVisible();
  }
  await page.getByLabel("Workspace name").fill("Agency");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  await expect(page.getByText("Current password")).toHaveCount(0);
  await page.locator('aside a[href="/profile"]').click();
  await expect(page.getByRole("heading", { name: "Profile", exact: true })).toBeVisible();
  await expect(page.getByText("Current password")).toBeVisible();
  await expect(page.locator("aside").getByRole("button", { name: "Switch workspace" })).toBeVisible();
  await page.goto("/brand/mockreal/overview");
  await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Switch workspace", includeHidden: true })).toHaveCount(0);
  await page.locator("aside").getByRole("link", { name: "Back to brands" }).click();
  const switcher = page.locator("aside").getByRole("button", { name: "Switch workspace" });
  await switcher.hover();
  await expect(page.getByRole("tooltip")).toHaveText("Switch workspace");
  await switcher.click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("button", { name: /Your workspace/ })).toHaveAttribute("aria-current", "true");
  await dialog.getByRole("button", { name: /^Client.*client@example.com/ }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("link", { name: "Open Hirelala" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Open MockReal" })).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("link", { name: "Open Hirelala" })).toBeVisible();
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await page.getByLabel("Email", { exact: true }).fill(admin.email);
  await page.getByLabel("Password", { exact: true }).fill("example password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("link", { name: "Open Hirelala" })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  const mobileSwitcher = page.locator("header").getByRole("button", { name: "Switch workspace" });
  await expect(page.locator("header").getByText("Client", { exact: true })).toBeVisible();
  await mobileSwitcher.focus();
  await expect(page.getByRole("tooltip")).toHaveText("Switch workspace");
  await mobileSwitcher.press("Escape");
  await expect(page.getByRole("tooltip")).toHaveCount(0);
  await mobileSwitcher.click();
  await expect(dialog.getByRole("button", { name: /^Client.*client@example.com/ })).toHaveAttribute("aria-current", "true");
  const leave = dialog.getByRole("button", { name: "Leave workspace client@example.com" });
  await expect(dialog.getByRole("button", { name: `Leave workspace ${admin.email}` })).toHaveCount(0);
  page.once("dialog", d => d.dismiss());
  await leave.click();
  await expect(leave).toBeVisible();
  page.once("dialog", d => d.accept());
  await leave.click();
  await expect(page.getByRole("link", { name: "Open MockReal" })).toBeVisible();
  await expect(mobileSwitcher).toHaveCount(0);
});

test("SerpApi configuration only shows non-visibility products", async ({ page }) => {
  await mockApp(page);
  const provider = { key: "serpapi_ai", display_name: "SerpApi AI surfaces (AI Overview / AI Mode / Gemini / Copilot)",
    vendor: "SerpApi", category: "ai", features: [], requires_connection: true, credential_fields: [],
    config_fields: [{ key: "surface", type: "select", label: "Surface", default: "google_ai_overview", options: ["google_ai_overview", "bing_copilot", "google_gemini"] }] };
  await page.route("**/api/integrations/providers", r => r.fulfill({ json: { providers: [provider,
    { ...provider, key: "serpapi_youtube", config_fields: [], category: "brand", display_name: "YouTube search (SerpApi)" }], categories: {}, planned: [] } }));
  const base = { provider_key: provider.key, status: "healthy", is_enabled: true };
  await page.route("**/api/integrations/system-connections", r => r.fulfill({ json: [
    { ...base, id: "a", display_name: "SerpApi AI surfaces (AI Overview / AI Mode / Copilot)", config: { surface: "bing_copilot" } },
    { ...base, id: "b", display_name: "SerpApi — Google Gemini", config: { surface: "google_gemini" } },
    { ...base, id: "c", provider_key: "serpapi_youtube", display_name: "Campaign (SerpApi)", config: {} },
  ] }));
  await page.route("**/api/integrations/provider-status", route => {
    const editable = { id: "SerpApi", name: "SerpApi", provider_keys: ["serpapi_youtube"] };
    return route.fulfill({ json: [{ ...editable, editable, configured: true, environment_variables: [], environment: [], checks: [] }] });
  });
  await page.goto("/integrations/provider-settings");
  await page.getByRole("button", { name: "Configure SerpApi" }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByRole("heading", { name: /AI surfaces/ })).toHaveCount(0);
  await expect(drawer.getByRole("button", { name: "Add surface" })).toHaveCount(0);
  await expect(drawer.getByRole("heading", { name: /YouTube search/ })).toBeVisible();
});

test("the notification bell opens the paginated feed and updates its unread count", async ({ page }) => {
  await mockApp(page);
  const items = Array.from({ length: 31 }, (_, i) => ({
    id: String(i), title: `Alert ${i + 1}`, severity: "info", body: null, created_at: admin.created_at,
    read_at: null as string | null, brand_id: mockreal.id, link: "/jobs",
  }));
  await page.route(/\/api\/notifications(?:[/?].*)?$/, async route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/read-all")) {
      items.forEach(n => { n.read_at = admin.created_at; });
      return route.fulfill({ json: { updated: items.length } });
    }
    if (url.pathname.endsWith("/read")) {
      const item = items.find(n => n.id === url.pathname.split("/").at(-2))!;
      item.read_at = admin.created_at;
      return route.fulfill({ json: item });
    }
    const offset = Number(url.searchParams.get("offset"));
    const limit = Number(url.searchParams.get("limit"));
    return route.fulfill({ json: { unread: items.filter(n => !n.read_at).length, total: items.length, items: items.slice(offset, offset + limit) } });
  });
  await page.goto("/");
  await page.getByRole("link", { name: "Notifications (31 unread)" }).click();
  await expect(page.getByRole("heading", { name: "Notifications" })).toBeVisible();
  await expect(page.getByText("1–25 of 31")).toBeVisible();
  await page.getByRole("button", { name: "Next page" }).click();
  await expect(page.getByText("26–31 of 31")).toBeVisible();
  await expect(page.getByRole("link", { name: "Alert 31" })).toHaveAttribute("href", "/brand/mockreal/jobs");
  await page.getByRole("button", { name: "Mark read", exact: true }).first().click();
  await expect(page.getByRole("link", { name: "Notifications (30 unread)" })).toBeVisible();
  await page.getByLabel("Per page").selectOption("10");
  await expect(page.getByText("1–10 of 31")).toBeVisible();
  await page.getByRole("button", { name: "Mark all read" }).click();
  await expect(page.getByRole("link", { name: "Notifications", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Mark read", exact: true })).toHaveCount(0);
});

test("personal account ownership alone does not expose provider status", async ({ page }) => {
  const requests = await mockApp(page);
  await page.route("**/api/auth/workspaces", r => r.fulfill({ json: [
    { id: "own", role: "admin", is_own: true, can_manage_system_settings: false },
  ] }));
  await page.goto("/integrations/data-provider-status");
  await expect(page).toHaveURL(/\/integrations\/website-data-sources$/);
  await expect(page.getByRole("heading", {name: "Website data sources"})).toBeVisible();
  await expect(page.getByRole("button", { name: "System settings" })).toHaveCount(0);
  await expect(page.getByRole("link", {name: /Data providers|AI models/})).toHaveCount(0);
  await page.goto("/system-settings/ai-models");
  await expect(page).toHaveURL("/integrations/website-data-sources");
  expect(requests.some(r => r.path === "/integrations/provider-status")).toBe(false);
});

test("Data provider status lets admins test credentials without editing them", async ({ page }) => {
  await mockApp(page);
  await page.route("**/api/integrations/provider-status", route => route.fulfill({ json: [
    { id: "OpenAI", name: "OpenAI", provider_keys: ["openai"], configured: true,
      service: "OpenAI", paired: false, checks: [{ position: 1, status: "untested" }],
      environment: ["OPENAI_API_KEY"], environment_variables: ["OPENAI_API_KEY"] },
    { id: "OpenRouter", name: "OpenRouter", provider_keys: ["openrouter"], configured: false,
      paired: false, checks: [], environment: [], environment_variables: ["OPENROUTER_API_KEY"] },
    { id: "Google", name: "Google", provider_keys: ["crux"], configured: false,
      service: "CrUX", paired: false, checks: [], environment: [], environment_variables: ["GOOGLE_API_KEY"] },
  ] }));
  let finishTest!: () => void;
  const pending = new Promise<void>(resolve => { finishTest = resolve; });
  let attempts = 0;
  await page.route("**/api/integrations/provider-status/openai/1/test", async route => {
    await pending;
    if (++attempts === 2) return route.fulfill({ status: 503, json: { detail: "Unavailable" } });
    expect(route.request().method()).toBe("POST");
    return route.fulfill({ json: { position: 1, status: "passed", checked_at: "2026-12-23T13:01:00Z", elapsed_ms: 87 } });
  });
  await page.goto("/integrations/data-provider-status");
  await expect(page.getByRole("heading", { name: "Data providers", level: 1 })).toBeVisible();
  await expect(page.locator("aside").getByRole("group", { name: "System settings" }).getByRole("link")).toHaveText([
    "Data providers", "AI models",
  ]);
  const table = page.getByRole("table");
  await expect(table.getByText("OPENAI_API_KEY")).toBeVisible();
  await expect(table.getByText("GOOGLE_API_KEY")).toBeVisible();
  // Status is shown by the icon before each key name, with the wording in its tooltip.
  await expect(table.getByRole("columnheader")).toHaveText(["Provider", "Environment", "Key checks"]);
  await expect(table.locator("td").getByText(/Configured|Environment|Saved here/)).toHaveCount(0);
  await expect(table.getByRole("img", { name: "Configured", exact: true })).toHaveCount(1);
  await expect(table.getByRole("img", { name: "Not configured" })).toHaveCount(2);
  await expect(table.locator("[data-tooltip='Not configured']")).toHaveCount(2);
  await expect(table.getByRole("rowgroup", { name: "LLM" }).locator("td:first-child")).toHaveText(["OpenRouter", "OpenAI"]);
  await expect(table.locator("input")).toHaveCount(0);
  await expect(table.getByRole("button")).toHaveCount(1);
  const testConnection = table.getByRole("button", { name: "Test connection for OpenAI Key 1" });
  await expect(testConnection).toHaveAttribute("data-tooltip", "Test connection");
  await expect(testConnection.locator("svg.lucide-bug-play")).toHaveCount(1);
  const status = table.getByRole("status");
  await testConnection.click();
  await expect(status).toHaveText("Testing…");
  await expect(testConnection).toBeDisabled();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  finishTest();
  await expect(status).toHaveText("Passed");
  await expect(status).toHaveAttribute("data-tooltip", /87 ms/);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await testConnection.click();
  await expect(status).toHaveText("Test error");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await testConnection.click();
  await expect(status).toHaveText("Passed");
  await page.getByRole("link", { name: "Integrations", exact: true }).click();
  await expect(page.getByRole("link", { name: "Integrations" })).toHaveAttribute("aria-current", "page");
});

test("Data providers adds several API keys after the one from .env and removes only those", async ({ page }) => {
  await mockApp(page);
  const saved = { serpapi_serp: 0, openai: 0, openai_compatible: 0 };
  const entries = (environment: number, count: number) => Array.from({ length: environment + count }, (_, index) =>
    ({ position: index + 1, status: "untested", source: index < environment ? "environment" : "saved" }));
  const origins = (environment: number, count: number) => [...(environment ? ["environment"] : []), ...(count ? ["saved"] : [])];
  await page.route("**/api/integrations/provider-status", route => route.fulfill({ json: [
    { id: "SerpApi", name: "SerpApi", provider_keys: ["serpapi_serp"], configured: saved.serpapi_serp > 0, paired: false,
      checks: entries(0, saved.serpapi_serp), environment: saved.serpapi_serp ? ["SERPAPI_API_KEY"] : [],
      origins: { SERPAPI_API_KEY: origins(0, saved.serpapi_serp) },
      environment_variables: ["SERPAPI_API_KEY"], editable_variables: ["SERPAPI_API_KEY"] },
    { id: "OpenAI", name: "OpenAI", provider_keys: ["openai"], configured: true, paired: false, checks: entries(1, saved.openai),
      environment: ["OPENAI_API_KEY"], origins: { OPENAI_API_KEY: origins(1, saved.openai) },
      environment_variables: ["OPENAI_API_KEY"], editable_variables: ["OPENAI_API_KEY"] },
    { id: "OpenAI-compatible API", name: "OpenAI-compatible API", provider_keys: ["openai_compatible"], paired: true,
      configured: saved.openai_compatible > 0, checks: entries(0, saved.openai_compatible),
      environment: saved.openai_compatible ? ["OPENAI_COMPATIBLE_BASE_URL", "OPENAI_COMPATIBLE_API_KEY"] : [],
      environment_variables: ["OPENAI_COMPATIBLE_BASE_URL", "OPENAI_COMPATIBLE_API_KEY"],
      editable_variables: ["OPENAI_COMPATIBLE_BASE_URL", "OPENAI_COMPATIBLE_API_KEY"] },
  ] }));
  const saves: { provider_key: keyof typeof saved; add: unknown[]; remove: number[] }[] = [];
  await page.route("**/api/integrations/credentials", route => {
    const body = route.request().postDataJSON();
    saves.push(body);
    saved[body.provider_key as keyof typeof saved] += body.add.length - body.remove.length;
    return route.fulfill({ status: 204 });
  });
  await page.goto("/integrations/data-provider-status");
  const table = page.getByRole("table");
  const row = (name: string) => table.getByRole("row").filter({ hasText: name });
  const icon = (name: string) => row(name).locator("td").nth(1).getByRole("img");
  await expect(icon("OPENAI_API_KEY")).toHaveAccessibleName("Configured · set in core/.env");
  await expect(icon("SERPAPI_API_KEY")).toHaveAccessibleName("Not configured");
  await expect(row("OPENAI_API_KEY").locator("td").nth(1)).toHaveText("OPENAI_API_KEY");

  // Several keys are added in one go. Blank rows are ignored.
  await page.getByRole("button", { name: "Edit API keys for SerpApi" }).click();
  const dialog = page.getByRole("dialog", { name: "API keys for SerpApi" });
  await expect(dialog.getByRole("list")).toHaveCount(0);
  const first = dialog.getByRole("region", { name: "New key 1" }).getByLabel("SERPAPI_API_KEY");
  await expect(first).toHaveAttribute("type", "password");
  await first.fill(" first-key ");
  await dialog.getByRole("button", { name: "Add another key" }).click();
  await dialog.getByRole("region", { name: "New key 2" }).getByLabel("SERPAPI_API_KEY").fill("second-key");
  await dialog.getByRole("button", { name: "Add another key" }).click();
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(icon("SERPAPI_API_KEY")).toHaveAccessibleName("Configured · added here");
  await expect(row("SERPAPI_API_KEY").getByRole("status")).toHaveCount(2);

  // Saved keys are listed without their values. Saving with no change sends nothing.
  await page.getByRole("button", { name: "Edit API keys for SerpApi" }).click();
  await expect(dialog.getByRole("listitem")).toHaveText(["Key 1Added here", "Key 2Added here"]);
  await expect(dialog.locator("input")).toHaveCount(0);
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(dialog).toHaveCount(0);
  await page.getByRole("button", { name: "Edit API keys for SerpApi" }).click();
  await dialog.getByRole("button", { name: "Remove Key 2" }).click();
  await dialog.getByRole("button", { name: "Remove Key 1" }).click();
  await expect(dialog.getByRole("listitem")).toHaveText(["Key 1Will be removed", "Key 2Will be removed"]);
  await dialog.getByRole("button", { name: "Keep Key 1" }).click();
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(row("SERPAPI_API_KEY").getByRole("status")).toHaveCount(1);

  // The key from .env is key 1 and can't be removed here. More keys follow it.
  await page.getByRole("button", { name: "Edit API keys for OpenAI", exact: true }).click();
  const openai = page.getByRole("dialog", { name: "API keys for OpenAI", exact: true });
  await expect(openai.getByRole("listitem")).toHaveText(["Key 1Set in core/.env"]);
  await expect(openai.getByRole("listitem").getByRole("button")).toHaveCount(0);
  await openai.getByRole("button", { name: "Add another key" }).click();
  await openai.getByLabel("OPENAI_API_KEY").fill("extra-key");
  await openai.getByRole("button", { name: "Save" }).click();
  await expect(openai).toHaveCount(0);
  await expect(icon("OPENAI_API_KEY")).toHaveAccessibleName("Configured · set in core/.env and added here");
  await expect(row("OPENAI_API_KEY").getByRole("status")).toHaveCount(2);

  // An OpenAI-compatible key is entered together with its endpoint.
  await page.getByRole("button", { name: "Edit API keys for OpenAI-compatible API" }).click();
  const pair = page.getByRole("dialog", { name: "API keys for OpenAI-compatible API" });
  await expect(pair.getByLabel("OPENAI_COMPATIBLE_BASE_URL")).toHaveAttribute("type", "text");
  await pair.getByLabel("OPENAI_COMPATIBLE_BASE_URL").fill("https://llm.example/v1");
  await pair.getByLabel("OPENAI_COMPATIBLE_API_KEY").fill("pair-key");
  await pair.getByRole("button", { name: "Add another pair" }).click();
  await pair.getByRole("button", { name: "Discard new pair 2" }).click();
  await pair.getByRole("button", { name: "Save" }).click();
  await expect(row("OPENAI_COMPATIBLE_API_KEY").getByRole("status")).toHaveCount(1);
  expect(saves).toEqual([
    { provider_key: "serpapi_serp", add: [{ SERPAPI_API_KEY: "first-key" }, { SERPAPI_API_KEY: "second-key" }], remove: [] },
    { provider_key: "serpapi_serp", add: [], remove: [2] },
    { provider_key: "openai", add: [{ OPENAI_API_KEY: "extra-key" }], remove: [] },
    { provider_key: "openai_compatible", remove: [],
      add: [{ OPENAI_COMPATIBLE_BASE_URL: "https://llm.example/v1", OPENAI_COMPATIBLE_API_KEY: "pair-key" }] },
  ]);
});

test("Data providers Test checks eligible keys and pairs once and continues after errors", async ({ page }) => {
  await mockApp(page);
  const rows = [
    { id: "OpenRouter", provider_keys: ["openrouter"], checks: ["passed", "duplicate", "untested", "failed"] },
    { id: "DataForSEO", provider_keys: ["dataforseo_labs", "dataforseo_backlinks"], checks: ["incomplete", "untested"] },
    { id: "Ollama", provider_keys: ["ollama"], checks: ["blocked"] },
    { id: "RSS", provider_keys: ["rss"], checks: [] },
  ].map(row => ({ ...row, name: row.id, paired: row.id === "DataForSEO", configured: true,
    environment: [], environment_variables: [], checks: row.checks.map((status, i) => ({ position: i + 1, status })) }));
  await page.route("**/api/integrations/provider-status", route => route.fulfill({ json: rows }));
  const calls: string[] = [];
  let finish!: () => void;
  const pending = new Promise<void>(resolve => { finish = resolve; });
  await page.route("**/api/integrations/provider-status/*/*/test", async route => {
    const [key, position] = new URL(route.request().url()).pathname.split("/").slice(-3);
    calls.push(key + "/" + position);
    await pending;
    if (position === "1") return route.fulfill({ status: 503, json: { detail: "Unavailable" } });
    return route.fulfill({ json: { position: Number(position), status: position === "3" ? "failed" : "passed" } });
  });
  await page.goto("/system-settings/data-providers");
  const all = page.getByRole("button", { name: "Test", exact: true });
  const refresh = page.getByRole("button", { name: "Refresh data" });
  await expect(all).toBeEnabled();
  await refresh.click();
  await expect(all).toBeEnabled();
  expect(calls).toEqual([]);
  await all.click();
  await expect(page.getByRole("button", { name: "Testing… 0/4" })).toBeDisabled();
  await expect(refresh).toBeDisabled();
  await expect(page.getByRole("button", { name: "Test connection for OpenRouter Key 4" })).toBeDisabled();
  await expect(page.getByText("Testing…", { exact: true })).toHaveCount(2);
  finish();
  await expect(all).toBeEnabled();
  expect(calls.sort()).toEqual(["dataforseo_labs/2", "openrouter/1", "openrouter/3", "openrouter/4"]);
  const table = page.getByRole("table", { name: "Data providers" });
  await expect(table.getByRole("row", { name: /OpenRouter/ }).getByRole("status"))
    .toHaveText(["Test error", "Duplicate", "Failed", "Passed"]);
  await expect(table.getByRole("row", { name: /DataForSEO/ }).getByRole("status")).toHaveText(["Incomplete", "Passed"]);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await refresh.click();
  await expect(table.getByText("Test error")).toHaveCount(0);
  expect(calls).toHaveLength(4);
});

test("Ahrefs drawer saves both services together and preserves edits on failure", async ({ page }) => {
  await mockApp(page);
  const providers = [
    { key: "ahrefs_backlinks", display_name: "Ahrefs API v3", field: "limit", label: "Referring domains per sync" },
    { key: "ahrefs_keywords", display_name: "Ahrefs Keywords & Site Explorer", field: "ranked_limit", label: "Ranked keywords per host" },
  ].map(p => ({ ...p, vendor: "Ahrefs", credential_fields: [],
    config_fields: [{ key: p.field, label: p.label, type: "number", default: 500, options: [] }] }));
  const connections: { id: string; provider_key: string; config: Record<string, number> }[] = [{ id: "backlinks", provider_key: providers[0].key, config: { limit: 100 } }];
  await page.route("**/api/integrations/provider-status", route => {
    const editable = { id: "Ahrefs", name: "Ahrefs", provider_keys: providers.map(p => p.key) };
    return route.fulfill({ json: [{ ...editable, editable, configured: true, environment_variables: [], environment: [], checks: [] }] });
  });
  await page.route("**/api/integrations/providers", route => route.fulfill({ json: { providers } }));
  await page.route("**/api/integrations/system-connections", route => route.fulfill({ json: connections }));
  let attempts = 0;
  await page.route("**/api/integrations/configurations", route => {
    const changes = route.request().postDataJSON();
    expect(changes).toEqual([
      { provider_key: providers[0].key, connection_id: "backlinks", config: { limit: 50 } },
      { provider_key: providers[1].key, config: { ranked_limit: 250 } },
    ]);
    if (++attempts === 1) return route.fulfill({ status: 409, json: { detail: "Conflict saving settings" } });
    connections[0].config = changes[0].config;
    connections.push({ id: "keywords", provider_key: providers[1].key, config: changes[1].config });
    return route.fulfill({ status: 204 });
  });
  await page.goto("/integrations/provider-settings");
  const configure = page.getByRole("button", { name: "Configure Ahrefs" });
  await configure.click();
  const drawer = page.getByRole("dialog", { name: "Configure Ahrefs" });
  await expect(drawer.getByRole("heading", { name: "API v3", exact: true })).toBeVisible();
  await expect(drawer.getByRole("heading", { name: "Keywords & Site Explorer" })).toBeVisible();
  const limit = drawer.getByLabel("Referring domains per sync");
  const keywords = drawer.getByLabel("Ranked keywords per host");
  await expect(limit).toHaveValue("100");
  await keywords.fill("250");
  await limit.fill("50");
  const save = drawer.getByRole("button", { name: "Save", exact: true });
  await expect(save).toHaveCount(1);
  await save.click();
  await expect(drawer.getByText("Conflict saving settings")).toBeVisible();
  await expect(keywords).toHaveValue("250");
  await save.click();
  await expect(drawer).toHaveCount(0);
  await configure.click();
  await expect(limit).toHaveValue("50");
  await expect(keywords).toHaveValue("250");
});

test("scrolling the configurations table keeps the sidebar anchored to the viewport", async ({ page }) => {
  await mockApp(page);
  await page.setViewportSize({ width: 1440, height: 800 });
  await page.route("**/api/integrations/provider-status", route => route.fulfill({ json:
    Array.from({ length: 45 }, (_, i) => ({ id: String(i), name: "Provider " + i, provider_keys: [],
      fields: [], entries: [], environment: [], environment_variables: [] })) }));
  await page.goto("/integrations/data-provider-status");
  await expect(page.getByText("Provider 44", { exact: true })).toBeAttached();
  await expect(page.getByRole("rowgroup", { name: "Built in" }).locator("th")).toHaveText("Built in");
  const main = page.getByRole("main");
  await expect(main).toHaveCSS("overscroll-behavior-y", "contain");
  await expect(page.locator("html")).toHaveCSS("overscroll-behavior-y", "none");
  await main.evaluate(el => { el.scrollTop = el.scrollHeight; });
  await main.hover();
  await page.mouse.wheel(0, 1600);
  await page.mouse.wheel(0, 1600);
  await page.mouse.wheel(0, -300);
  await page.mouse.wheel(0, -300);
  await expect.poll(() => main.evaluate(el => el.scrollTop + el.clientHeight < el.scrollHeight)).toBe(true);
  await expect.poll(() => page.locator("aside").evaluate(el =>
    [el.getBoundingClientRect().top, el.getBoundingClientRect().bottom - innerHeight, window.scrollY,
      document.documentElement.scrollHeight - innerHeight])).toEqual([0, 0, 0, 0]);
});

test("search providers follow the configured order and LinkedIn search can use Apify defaults", async ({ page }) => {
  await mockApp(page);
  const names = ["Google", "SerpApi", "DataForSEO", "Ahrefs", "Semrush", "Apify"];
  const providers = [
    { key: "apify_linkedin_posts", display_name: "LinkedIn post search" },
    { key: "apify_semrush_backlinks", display_name: "Backlinks" },
  ].map(p => ({ ...p, vendor: "Apify", credential_fields: [{ key: "apify_token" }],
    config_fields: [{ key: "max_posts", type: "number", label: "Maximum posts", default: 25 }] }));
  await page.route("**/api/integrations/providers", r => r.fulfill({ json: { providers } }));
  await page.route("**/api/integrations/provider-status", r => r.fulfill({ json: [...names].reverse().map(name => ({
    editable: name === "Apify" ? { id: name, name, provider_keys: providers.map(p => p.key) } : undefined,
    id: name, name, provider_keys: name === "Apify" ? providers.map(p => p.key) : [], configured: true, environment_variables: [], environment: [],
  })) }));

  let saved: unknown;
  await page.route("**/api/integrations/configurations", r => {
    saved = r.request().postDataJSON();
    return r.fulfill({ status: 204 });
  });
  await page.goto("/integrations/data-provider-status");
  const group = page.getByRole("rowgroup", { name: "Search and web data" });
  await expect(group.locator("td:first-child")).toHaveText(names);
  await page.goto("/integrations/provider-settings");
  await page.getByRole("button", { name: "Configure Apify" }).click();
  await page.getByLabel("Enable LinkedIn post search").check();
  await page.getByRole("dialog").getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(saved).toEqual([{ provider_key: "apify_linkedin_posts", config: { max_posts: 25 } }]);
});

test("Website data sources routes each New Connect button to the right Google consent flow", async ({ page, context }) => {
  const requests = await mockApp(page);
  await page.route("**/api/integrations/google/status", r => r.fulfill({ json: { configured: true } }));
  await page.route("**/api/integrations/bing/status", r => r.fulfill({ json: { configured: false } }));
  await page.route("**/api/integrations/google/connect?*", r => {
    const key = new URL(r.request().url()).searchParams.get("provider_key");
    return r.fulfill({ json: { auth_url: `https://consent.example/${key}` } });
  });
  await context.route("https://consent.example/**", r => r.fulfill({ body: "Consent" }));
  await page.goto("/integrations/website-data-sources");
  await expect(page.getByRole("button", { name: "New Connect", exact: true })).toHaveCount(3);
  await expect(page.getByText("No connected accounts")).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Bing Webmaster Tools" }).getByRole("button", { name: "New Connect", exact: true })).toBeDisabled();
  await expect(page.getByText(/Setup required/)).toBeVisible();
  expect(requests.some(r => r.path === "/integrations/providers")).toBe(false);
  await page.setViewportSize({ width: 360, height: 780 });
  for (const [name, key] of [["Google Search Console", "google_search_console"], ["Google Analytics 4", "google_analytics_4"]]) {
    const button = page.getByRole("region", { name }).getByRole("button", { name: "New Connect", exact: true });
    await expect(button).toHaveText("New Connect");
    await expect(button).toBeInViewport();
    const popup = context.waitForEvent("page");
    await button.click();
    const consent = await popup;
    await expect(consent).toHaveURL("https://consent.example/" + key);
    await consent.close();
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("Account actions reconnect the selected login and confirm removal", async ({ page, context }) => {
  await mockApp(page);
  let removed = false;
  await page.route("**/api/integrations/connections", r => r.fulfill({ json: removed ? [] : [{
    id: "ga-login", provider_key: "google_analytics_4", provider_account_id: "123456789123456", config: { auth_mode: "oauth" },
    is_enabled: true, status: "error",
  }] }));
  await page.route("**/api/integrations/connections/ga-login/google/oauth/start", r =>
    r.fulfill({ json: { auth_url: "https://consent.example/reconnect" } }));
  await context.route("https://consent.example/**", r => r.fulfill({ body: "Consent" }));
  await page.route("**/api/integrations/connections/ga-login", r => {
    expect(r.request().method()).toBe("DELETE");
    removed = true;
    return r.fulfill({ status: 204 });
  });
  await page.goto("/integrations/website-data-sources");
  const region = page.getByRole("region", { name: "Google Analytics 4" });
  await expect(region.getByText("Needs attention")).toBeVisible();
  const actions = region.getByRole("button", { name: /Actions for/ });
  await actions.click();
  const popup = context.waitForEvent("page");
  await page.getByRole("button", { name: "Reconnect", exact: true }).click();
  const consent = await popup;
  await expect(consent).toHaveURL("https://consent.example/reconnect");
  await consent.close();
  await page.keyboard.press("Escape");
  for (const confirm of [false, true]) {
    await actions.click();
    page.once("dialog", dialog => confirm ? dialog.accept() : dialog.dismiss());
    await page.getByRole("button", { name: "Remove", exact: true }).click();
    if (!confirm) expect(removed).toBe(false);
  }
  await expect(region.getByRole("list")).toHaveCount(0);
  expect(removed).toBe(true);
});

test("Bing supports separate accounts and opens OAuth in a new tab", async ({ page, context }) => {
  await mockApp(page);
  const name = "Bing Webmaster Tools";
  const accounts = ["first-bing", "second-bing"].map(id => ({
    id, provider_key: "bing_webmaster", display_name: name, is_enabled: true, status: "healthy",
    config: {}, credential_preview: { api_key: "masked" },
  }));
  await page.route("**/api/integrations/connections", r => r.fulfill({ json: accounts }));
  await page.route("**/api/integrations/bing/status", r => r.fulfill({ json: { configured: true } }));
  await page.route("**/api/integrations/bing/connect", r => r.fulfill({ json: { auth_url: "https://www.bing.com/webmasters/oauth/authorize" } }));
  await context.route("https://www.bing.com/webmasters/oauth/authorize", r => r.fulfill({ body: "Consent" }));
  let bound = "";
  await page.route("**/api/brands/mockreal-id/domains", r => r.fulfill({ json: [
    { id: "example", hostname: "example.com", base_url: "https://example.com", role: "primary", is_active: true },
  ] }));
  await page.route("**/api/integrations/property-bindings?domain_id=example", r => r.fulfill({ json: {
    domains: [{ id: "example", hostname: "example.com", brand_name: "Example", base_url: "https://example.com", bing_connection_id: bound, bing_site_url: bound ? "https://example.com/" : null }],
    providers: { bing_webmaster: { connected: true, options: accounts.map(c => ({
      connection_id: c.id, connection_name: c.display_name, label: "https://example.com/", value: "https://example.com/", detail: "",
    })) } },
  } }));
  await page.route("**/api/integrations/property-bindings/example", r => {
    const body = r.request().postDataJSON();
    expect(body).toMatchObject({ field: "bing_site_url", value: "https://example.com/", connection_id: "second-bing" });
    bound = body.connection_id;
    return r.fulfill({ status: 204 });
  });
  await page.goto("/integrations/website-data-sources");
  const logins = page.getByRole("list", { name: "Bing Webmaster Tools connections" });
  await expect(logins.getByRole("listitem").first()).toContainText("Login ID unavailable");
  await expect(logins).not.toContainText("https://example.com/");
  await expect(page.getByRole("table")).toHaveCount(0);
  await page.goto("/brand/mockreal/settings/data-sources");
  await expect(page.locator("#website-sources")).toContainText("Not set");
  await page.getByRole("combobox", { name: "Bing site for example.com" }).click();
  await page.getByRole("option", { name: "example.com second-b", exact: true }).click();
  await expect.poll(() => bound).toBe("second-bing");
  await page.goto("/integrations/website-data-sources");
  await expect(page.getByRole("button", { name: "Add", exact: true })).toHaveCount(0);
  const popup = context.waitForEvent("page");
  await page.getByRole("region", { name }).getByRole("button", { name: "New Connect", exact: true }).click();
  const tab = await popup;
  await expect(tab).toHaveURL("https://www.bing.com/webmasters/oauth/authorize");
  expect(await tab.evaluate(() => window.opener)).toBeNull();
  await expect(page).toHaveURL(/\/integrations\/website-data-sources$/);
  await mockApp(tab);
  const closed = tab.waitForEvent("close");
  const refreshed = page.waitForRequest(req => req.url().endsWith("/api/integrations/connections"));
  await tab.goto(new URL("/integrations/website-data-sources?connected=bing_webmaster", page.url()).href, { waitUntil: "commit" });
  await Promise.all([closed, refreshed]);
  await expect(page.getByText("Connected Bing Webmaster Tools.")).toBeVisible();
});

test("audit score header filters and sorts independently and recovers from no matches", async ({ page }) => {
  await mockApp(page, { role: "editor" });
  await page.route("**/api/brands/mockreal-id/seo/crawls?**", route => route.fulfill({ json: [
    { id: "crawl", finished_at: "2026-01-01T12:00:00Z", quality_scores: {} },
  ] }));
  await page.route("**/api/brands/mockreal-id/seo/crawls/crawl/pages?**", route => route.fulfill({ json: [
    { id: "first", path: "/first", url: "https://mockreal.com/first", seo_score: 50, findings: 1, response_time_ms: 100 },
    { id: "missing", path: "/missing", url: "https://mockreal.com/missing", seo_score: null, findings: 0, response_time_ms: null },
    { id: "second", path: "/second", url: "https://mockreal.com/second", seo_score: 95, findings: 0, response_time_ms: 9 },
  ] }));
  await page.goto("/brand/mockreal/seo/audit-and-pages/pages");
  const rows = page.locator("tbody tr");
  const score = page.getByRole("columnheader", { name: /^Score/ });
  await expect(rows).toHaveCount(3);
  const filter = await openColumnFilter(page, "Score");
  await filter.getByPlaceholder("Min score").fill("99");
  await expect(rows).toHaveCount(0);
  await expect(score).toHaveAttribute("aria-sort", "ascending");
  await filter.getByRole("button", { name: "Clear filter", exact: true }).click();
  await filter.getByRole("button", { name: "Close", exact: true }).click();
  await expect(rows).toHaveCount(3);
  await score.getByRole("button", { name: "Sort by Score" }).click();
  await expect(score).toHaveAttribute("aria-sort", "descending");
  const paths = rows.getByRole("link");
  await expect(paths).toHaveText(["/second", "/first", "/missing"]);
  const time = page.getByRole("columnheader", { name: /^Time/ });
  await expect(time.getByRole("button").first()).toHaveAccessibleName("Filter Time");
  await time.getByRole("button", { name: "Sort by Time" }).click();
  await expect(time).toHaveAttribute("aria-sort", "ascending");
  await expect(paths).toHaveText(["/second", "/first", "/missing"]);
  await time.getByRole("button", { name: "Sort by Time" }).click();
  await expect(paths).toHaveText(["/first", "/second", "/missing"]);
});

test("rankings filter position and change separately and can clear an empty engine", async ({ page }) => {
  await mockApp(page, { role: "editor" });
  const rank = { id: "query", text: "job interview", position: 3, url: null, change: null, serp_features: [] };
  let returnBing: () => void = () => {};
  const bingResponse = new Promise<void>(resolve => { returnBing = resolve; });
  await page.route("**/api/brands/mockreal-id/seo/domains/website-id/rankings*", async route => {
    const engine = new URL(route.request().url()).searchParams.get("provider_key");
    if (engine === "bing") await bingResponse;
    return route.fulfill({ json: engine === "bing" ? { available: false, providers: [] } : {
      available: true, provider: "google", providers: ["google", "bing"], observed_on: "2026-01-01",
      totals: { ranking: 1, checked: 1, absent: 0, top_10: 1, avg_position: 3 },
      keywords: [{ ...rank, engine: "google", is_new: true }, { ...rank, engine: "bing", lost: true, position: null }],
    } });
  });
  await page.goto("/brand/mockreal/seo/rankings");
  const rows = page.locator("tbody tr");
  await expect(rows).toHaveCount(2);
  const position = await openColumnFilter(page, "Position");
  await expect(position.locator("option")).toHaveText(["All", "Ranking", "Absent", "Top 10"]);
  await position.getByRole("combobox").selectOption("top10");
  await expect(rows).toHaveCount(1);
  await position.getByRole("button", { name: "Close" }).click();
  const change = await openColumnFilter(page, "Change");
  await change.getByRole("combobox").selectOption("lost");
  await expect(rows).toHaveCount(0);
  await change.getByRole("combobox").selectOption("new");
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText("google");
  await change.getByRole("button", { name: "Clear filter" }).click();
  await change.getByRole("button", { name: "Close" }).click();
  await openColumnFilter(page, "Position");
  await position.getByRole("button", { name: "Clear filter" }).click();
  await position.getByRole("button", { name: "Close" }).click();
  const panel = await openColumnFilter(page, "Engine");
  await panel.getByRole("combobox", { name: "Search engine" }).selectOption("bing");
  await expect(page.getByRole("status", { name: "" }).filter({ hasText: "Loading rankings…" })).toBeVisible();
  await expect(panel.getByRole("combobox")).toBeFocused();
  await expect(rows).toHaveCount(0);
  returnBing();
  await expect(page.getByText("No rankings available for bing.")).toBeVisible();
  await panel.getByRole("button", { name: "Clear filter" }).click();
  await expect(rows).toHaveCount(2);
});

test("backlinks preserve search bookmarks and filter the linking page independently of anchor text", async ({ page }) => {
  await mockApp(page, { role: "editor" });
  const totals = { links: 1, referring_domains: 1, dofollow: 1, distinct_anchors: 1 };
  await page.route("**/api/brands/mockreal-id/seo/domains/website-id/backlinks", route => route.fulfill({
    json: { available: true, totals: { ...totals, gained: 0, lost: 0, backlinks: 1, dofollow_share: 1 } },
  }));
  let release: () => void = () => {};
  const matchingLinks = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/brands/mockreal-id/seo/domains/website-id/backlinks/links*", async route => {
    const search = new URL(route.request().url()).searchParams.get("q");
    if (search === "no-matches") await matchingLinks;
    await route.fulfill({ json: { available: true, totals, links: search === "no-matches" ? [] : [
      { referring_domain: "partner.example", url_from: "https://partner.example/story", page_title: "Partner story", anchor: "Newsletter", url_to: "https://mockreal.com/", dofollow: true },
    ] } });
  });
  await page.goto("/brand/mockreal/seo/backlinks/links?q=newsletter");
  const rows = page.locator("tbody tr");
  await expect(rows).toHaveCount(1);
  const input = page.getByPlaceholder("Filter by domain, anchor or URL…");
  await expect(input).toHaveValue("newsletter");
  const panel = await openColumnFilter(page, "Linking page");
  const columnInput = panel.getByPlaceholder("Filter linking page…");
  await columnInput.fill("newsletter");
  await columnInput.press("Enter");
  await expect(rows).toHaveCount(0);
  await columnInput.fill("Partner story");
  await columnInput.press("Enter");
  await expect(rows).toHaveCount(1);
  await panel.getByRole("button", { name: "Clear filter" }).click();
  await panel.getByRole("button", { name: "Close" }).click();
  await expect(page).toHaveURL(/\?q=newsletter$/);
  await input.fill("no-matches");
  await input.press("Enter");
  await expect(page.getByText("Loading matching links…")).toBeVisible();
  await expect(input).toBeFocused();
  await expect(rows).toHaveCount(0);
  await expect(page.getByRole("checkbox", { name: "Select all matching rows" })).toBeDisabled();
  release();
  await expect(page.getByText("Loading matching links…")).toHaveCount(0);
  await expect(page).toHaveURL(/\?q=no-matches$/);
  await page.getByRole("button", { name: "Clear search" }).click();
  await expect(rows).toHaveCount(1);
  await expect(page).toHaveURL(/\/backlinks\/links$/);
});

test("crawl history searches both dates in the bar and only the finish date in the Crawl column", async ({ page }) => {
  await mockApp(page, { role: "editor" });
  await page.route("**/api/brands/mockreal-id/seo/crawls?**", route => route.fulfill({ json: [{
    id: "overnight", started_at: "2026-03-02T23:59:00Z", finished_at: "2026-03-03T00:01:00Z",
    total_urls: 10, html_pages: 8, quality_scores: {}, findings_count: {},
  }] }));
  await page.goto("/brand/mockreal/seo/history");
  const rows = page.locator("tbody tr");
  const search = page.getByPlaceholder("Search crawl start or finish…");
  await search.fill("2026-03-02");
  await search.press("Enter");
  await expect(rows).toHaveCount(1);
  const crawl = await openColumnFilter(page, "Crawl");
  const finish = crawl.getByPlaceholder("Filter crawl…");
  await finish.fill("2026-03-02");
  await finish.press("Enter");
  await expect(rows).toHaveCount(0);
  await finish.fill("2026-03-03");
  await finish.press("Enter");
  await expect(rows).toHaveCount(1);
});

test("each visibility selection has independent sampling controls only when supported", async ({ page }) => {
  await mockApp(page);
  const keys = ["gemini", "openai", "claude", "openrouter", "perplexity", "ollama", "openai_compatible"];
  const options = keys.map(id => ({ id, provider: id, label: id, available: true, can_analyze: true,
    model: "test", analysis_model: "test", sampling: { grounding: true }, search_models: id === "gemini" ? ["first", "second"] : id === "openai" ? ["third"] : [] }));
  await page.route("**/api/integrations/provider-status", r => r.fulfill({ json: options.map(o => ({
    id: o.id, name: o.label, configured: true, provider_keys: [o.id], environment_variables: [], environment: [],
  })) }));
  await page.route("**/api/integrations/providers", r => r.fulfill({ json: { providers: keys.map(key => ({
    key, requires_connection: true, credential_fields: [], config_fields: [{ key: "temperature" }],
  })) } }));
  let visibility = [
    { source: "gemini", model: "first" }, { source: "gemini", model: "second" },
    { source: "openai", model: "third" }, { source: "openrouter", model: "fourth" },
  ];
  await page.route("**/api/integrations/llm-settings/models?*", r => r.fulfill({ json: ["first", "second", "new"] }));
  await page.route("**/api/integrations/llm-settings", r => {
    if (r.request().method() === "PUT") {
      const body = r.request().postDataJSON();
      expect(body.sampling).toBeUndefined();
      visibility = body.visibility;
      return r.fulfill({ status: 204 });
    }
    return r.fulfill({ json: { options, analyst: null, chat: null, visibility } });
  });
  await page.goto("/integrations/provider-settings");
  await expect(page.getByRole("button", {name: "Configure gemini"})).toHaveCount(0);
  await page.getByRole("link", { name: "Data providers" }).click();
  await expect(page.getByRole("table").getByText("gemini", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "AI models" }).click();
  await expect(page.getByRole("heading", { name: "AI visibility sources" })).toBeVisible();
  await expect(page.getByText(/temperature/i)).toHaveCount(0);
  await expect(page.getByText("80 checks per run")).toBeVisible();
  await page.getByLabel("Example active prompts").fill("5");
  await page.getByLabel("Example samples per prompt").fill("2");
  await expect(page.getByText("40 checks per run")).toBeVisible();
  await expect(page.getByText("AI visibility sampling", { exact: true })).toHaveCount(0);
  const first = page.getByRole("group", { name: "Visibility model 1" });
  const second = page.getByRole("group", { name: "Visibility model 2" });
  await first.getByLabel("Google Search").uncheck();
  await expect(second.getByLabel("Google Search")).toBeChecked();
  await expect(page.getByLabel("Web search", { exact: true })).toBeChecked();
  await expect(page.getByRole("group", { name: "Visibility model 4" }).getByRole("checkbox")).toHaveCount(0);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(visibility).toEqual([
    { source: "gemini", model: "first", sampling: { grounding: false } },
    { source: "gemini", model: "second" },
    { source: "openai", model: "third" }, { source: "openrouter", model: "fourth" },
  ]);
  await page.reload();
  await expect(first.getByLabel("Google Search")).not.toBeChecked();
  await expect(second.getByLabel("Google Search")).toBeChecked();
  await first.getByLabel("Visibility model", { exact: true }).fill("new");
  await first.getByRole("option", { name: "new", exact: true }).click();
  await expect(first.getByRole("checkbox")).toHaveCount(0);
  await page.getByLabel("Remove visibility source 1").click();
  await expect(first.getByLabel("Google Search")).toBeChecked();
  await expect(page.getByText("60 checks per run")).toBeVisible();
  await page.getByRole("button", { name: "Reset" }).click();
  await expect(first.getByLabel("Google Search")).not.toBeChecked();
});

test("retired installation links open Data providers and account names remain editable", async ({ page }) => {
  const requests = await mockApp(page);
  await page.goto("/system-settings/installation");
  await expect(page).toHaveURL("/system-settings/data-providers");
  await expect(page.locator("aside").getByRole("group", { name: "System settings" }).getByRole("link")).toHaveText([
    "Data providers", "AI models",
  ]);
  await expect(page.getByLabel("Installation name")).toHaveCount(0);
  await page.getByRole("link", { name: "Workspace settings", exact: true }).click();
  const account = page.getByLabel("Workspace name");
  await expect(account).toHaveValue("Test account");
  await account.fill("Updated workspace");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  await page.reload();
  await expect(account).toHaveValue("Updated workspace");
  expect(requests.some(r => r.path === "/organization")).toBe(false);
});

test("account administrators without system access cannot open installation settings", async ({ page }) => {
  const requests = await mockApp(page);
  await page.route("**/api/auth/workspaces", route => route.fulfill({ json: [
    { id: "own", is_own: true, role: "admin", name: admin.name, can_manage_system_settings: false },
  ] }));
  await page.goto("/system-settings/installation");
  await expect(page).toHaveURL("/integrations/website-data-sources");
  await expect(page.getByRole("button", { name: "System settings" })).toHaveCount(0);
  expect(requests.some(r => r.path === "/organization")).toBe(false);
});

test("on mobile System settings expands before selecting a page", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockApp(page);
  await page.route("**/api/integrations/llm-settings", r => r.fulfill({ json: {
    options: [], analyst: null, chat: null, visibility: [],
  } }));
  await page.goto("/");
  const menu = page.getByRole("button", { name: "Open menu" });
  await menu.click();
  const sidebar = page.locator("aside");
  await sidebar.getByRole("button", { name: "System settings" }).click();
  await expect(page).toHaveURL("/");
  await expect(menu).toHaveAttribute("aria-expanded", "true");
  await sidebar.getByRole("link", { name: "AI models" }).click();
  await expect(page).toHaveURL("/system-settings/ai-models");
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByRole("heading", { name: "AI models", level: 1 })).toBeVisible();
  await menu.click();
  await expect(sidebar.getByRole("link", { name: "AI models" })).toHaveAttribute("aria-current", "page");
  await sidebar.getByRole("link", { name: "Data providers" }).click();
  await expect(page).toHaveURL("/system-settings/data-providers");
  await expect(menu).toHaveAttribute("aria-expanded", "false");
});

test("AI visibility selects SerpApi and disables duplicate pairs in the shared model picker", async ({ page }) => {
  await mockApp(page);
  const fixed_models = { google_ai_overview: "Google AI Overview", google_ai_mode: "Google AI Mode",
    google_gemini: "Google Gemini", bing_copilot: "Bing Copilot" };
  const router = { source: "router", model: "perplexity/sonar" };
  const serp = { source: "serpapi_ai", model: "google_gemini" };
  let visibility = [router, serp];
  const catalogs: string[] = [];
  await page.route("**/api/integrations/llm-settings/models?*", r => {
    catalogs.push(new URL(r.request().url()).searchParams.get("source")!);
    return r.fulfill({ json: [router.model, "another-model"] });
  });
  await page.route("**/api/integrations/llm-settings", r => {
    if (r.request().method() === "PUT") {
      const body = r.request().postDataJSON();
      expect(body.manage_serpapi).toBe(true);
      expect(body.sampling).toBeUndefined();
      visibility = body.visibility;
      return r.fulfill({ status: 204 });
    }
    return r.fulfill({ json: { analyst: null, chat: null, visibility, options: [
      { id: "router", provider: "openrouter", label: "OpenRouter", model: router.model, available: true },
      { id: serp.source, provider: serp.source, label: "SerpApi", model: "", available: true, can_analyze: false, fixed_models },
    ] } });
  });
  await page.goto("/system-settings/ai-models");
  const form = page.getByRole("form", { name: "AI models" });
  await expect(form.getByText("Google Gemini", { exact: true })).toBeVisible();
  await expect(form.getByText("40 checks per run")).toBeVisible();
  await expect(form.getByRole("group", { name: "Visibility model 2" }).getByRole("spinbutton")).toHaveCount(0);
  await expect(form.getByRole("checkbox")).toHaveCount(0);
  await expect(form.getByLabel("Analysis provider").getByText("SerpApi")).toHaveCount(0);
  await expect(form.getByLabel("Chat provider").getByText("SerpApi")).toHaveCount(0);
  await form.getByRole("button", { name: "Add source" }).click();
  const provider = form.getByLabel("Visibility provider").last();
  const model = form.getByLabel("Visibility model", { exact: true }).last();
  await provider.selectOption("router");
  await model.click();
  await expect(form.getByRole("option", { name: router.model })).toHaveAttribute("aria-disabled", "true");
  await model.press("Escape");
  await provider.selectOption(serp.source);
  await expect(form.getByText("40 checks per run")).toBeVisible();
  await model.click();
  await expect(form.getByRole("listbox").getByRole("option")).toHaveText(["Google AI Overview", "Google AI Mode", "Google Gemini (already selected)", "Bing Copilot"]);
  await expect(form.getByRole("option", { name: "Google Gemini" })).toHaveAttribute("aria-disabled", "true");
  await model.fill("unknown");
  await expect(form.getByRole("listbox").getByRole("option")).toHaveCount(0);
  await model.fill("Mode");
  await form.getByRole("option", { name: "Google AI Mode" }).click();
  await form.getByRole("button", { name: "Save", exact: true }).click();
  await expect(form.getByText("Saved", { exact: true })).toBeVisible();
  expect(visibility).toEqual([router, serp, { source: serp.source, model: "google_ai_mode" }]);
  await form.getByLabel("Remove visibility source 3").click();
  await form.getByLabel("Remove visibility source 2").click();
  await form.getByRole("button", { name: "Save", exact: true }).click();
  await expect(form.getByText("Saved", { exact: true })).toBeVisible();
  expect(visibility).toEqual([router]);
  expect(catalogs).toEqual(["router"]);
});

test("new prompts start at one sample and visibility separates rolling rates from the latest run", async ({ page }) => {
  await mockApp(page);
  await page.goto("/brand/mockreal/geo/prompts");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  const samples = page.getByRole("dialog").getByRole("spinbutton");
  await expect(samples).toHaveValue("1");
  await samples.fill("4");
  await expect(samples).toHaveValue("4");
  const current = { date: "2026-01-02", runs: 2, days: 2, samples: 4, brand_mention_rate: .5, own_domain_cited_rate: .25, competitors: {} };
  await page.route("**/api/brands/mockreal-id/geo/visibility", route => route.fulfill({ json: {
    summary: { run_id: "latest", samples: 1, prompts: 1, providers: ["openai"], observed_at: admin.created_at, brand_mention_rate: 0, competitors: {} },
    trend: { current, previous: null, history: [{ ...current, date: "2026-01-01", brand_mention_rate: 1 }, current] },
    previous: null, by_prompt: [], methodology: {},
  } }));
  await page.goto("/brand/mockreal/geo/visibility");
  await expect(page.getByText("Brand mentions · 4 weeks", { exact: true })).toBeVisible();
  await expect(page.locator(".workspace-metrics").getByText("50%", { exact: true })).toBeVisible();
  await expect(page.getByText("Mention rate · 4-week moving average")).toBeVisible();
  await expect(page.getByText("By prompt and provider · latest run")).toBeVisible();
});

test("the mention rate chart opens on the top five competitors and expands on request", async ({ page }) => {
  await mockApp(page);
  const competitors = Object.fromEntries(Array.from({ length: 8 }, (_, i) => [`Rival ${i + 1}`, (i + 1) / 10]));
  const current = { date: "2026-01-02", runs: 2, days: 2, samples: 4, brand_mention_rate: .5, own_domain_cited_rate: .25, competitors };
  await page.route("**/api/brands/mockreal-id/geo/visibility", route => route.fulfill({ json: {
    summary: { run_id: "latest", samples: 1, prompts: 1, providers: ["openai"], observed_at: admin.created_at, brand_mention_rate: 0, competitors: {} },
    trend: { current, previous: null, history: [{ ...current, date: "2026-01-01" }, current] },
    previous: null, by_prompt: [], methodology: {},
  } }));
  await page.goto("/brand/mockreal/geo/visibility");
  const legend = page.getByRole("group", { name: "Chart series" });
  await expect(legend.getByRole("button", { pressed: true })).toHaveCount(6);
  await expect(legend.getByRole("button", { name: "Rival 8" })).toBeVisible();
  await expect(legend.getByRole("button", { name: "Rival 3" })).toHaveCount(0);
  await legend.getByRole("button", { name: "+3 more" }).click();
  await expect(legend.getByRole("button", { pressed: true })).toHaveCount(9);
  await legend.getByRole("button", { name: "Show less" }).click();
  await expect(legend.getByRole("button", { pressed: true })).toHaveCount(6);
});

test("editors see frequencies without requesting owner schedule details", async ({ page }) => {
  const requests = await mockApp(page, { role: "editor" });
  await page.route("**/jobs/catalog", route => route.fulfill({ json: [
    { task_type: "run_ai_visibility", cost: "paid", scope: "brand", default: false, schedule_minutes: [10080] },
  ] }));
  await page.goto("/brand/mockreal/overview");
  await page.getByRole("button", { name: "Run", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Weekly", { exact: true })).toBeVisible();
  await expect(dialog.getByRole("combobox")).toHaveCount(0);
  expect(requests.some(r => r.path.endsWith("/schedules"))).toBe(false);
});

test.describe("personal time zone", () => {
  test.use({ timezoneId: "America/Los_Angeles", locale: "en-US" });

  test("profile changes format instants across reloads and can revert to the device zone", async ({ page }, testInfo) => {
    await mockApp(page);
    let timezone: string | null = null;
    await page.route("**/api/auth/me", route => {
      if (route.request().method() === "PATCH") timezone = route.request().postDataJSON().timezone;
      return route.fulfill({ json: { ...admin, timezone, last_login_at: "2026-01-01T00:00:00Z" } });
    });
    await page.goto("/profile");
    const picker = page.getByRole("combobox", { name: "Time zone", exact: true });
    const save = page.getByRole("button", { name: "Save time zone" });
    const registered = page.locator("main time[datetime='2026-01-01T00:00:00Z']");
    const signedIn = page.locator("main time[data-tooltip]");
    await expect(registered).toHaveText("12/31/2025");
    await expect(signedIn).toHaveAttribute("data-tooltip", /December 31.*4:00:00 PM/);
    await picker.selectOption("Asia/Dubai");
    await expect(registered).toHaveText("12/31/2025");
    await save.click();
    await expect(page.getByText("Time zone saved.")).toBeVisible();
    await expect(registered).toHaveText("1/1/2026");
    await expect(signedIn).toHaveAttribute("data-tooltip", /January 1.*4:00:00 AM/);
    await page.reload();
    await expect(picker).toHaveValue("Asia/Dubai");
    await expect(registered).toHaveText("1/1/2026");
    await page.screenshot({ path: testInfo.outputPath("profile-zone.png") });
    await picker.selectOption("");
    await save.click();
    await expect(registered).toHaveText("12/31/2025");
    expect(timezone).toBeNull();
  });
});

test("copy site findings and re-check one plan item from the drawer and full page", async ({ page }) => {
  await mockApp(page);
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  const base = "**/api/brands/mockreal-id/plan";
  const coverage = [
    { area: "Pricing", stage: "Decide", found: true, examples: ["https://mockreal.com/pricing", "https://mockreal.com/plans"] },
    { area: "Contact", stage: "Support", found: false, examples: [] as string[], why: "Customers need help." },
  ];
  const checklist = ["offer", "purchase", "delivery", "support", "feedback"].map(id => ({ id, label: "Check " + id, checked: false }));
  const loop = { id: "loop", code: 203, seq: 19, key: "business:closed_loop", title: "Check your customer journey end to end",
    category: "business", section: "business", cadence: "once", status: "todo", result_mode: "manual",
    suggestions: { coverage, checklist, audit_at: "2026-12-26T10:30:00Z",
      audit_job: null as null | { id: string; status: string; progress: number; applied: boolean } } };
  await page.route(base + "/items/loop/checks/*", async route => {
    expect(route.request().method()).toBe("PUT");
    const key = route.request().url().split("/").at(-1);
    const step = checklist.find(c => c.id === key)!;
    if (key === "delivery") return route.fulfill({ status: 503, json: { detail: "Unable to save" } });
    step.checked = route.request().postDataJSON().checked;
    return route.fulfill({ status: 204 });
  });
  const other = { ...loop, id: "call", key: "manual:call", title: "Call a customer", section: "manual", suggestions: {} };
  await page.route(base, route => route.fulfill({ json: {
    summary: {}, setup: [], routine: [], fix: [], members: [], business: [loop], manual: [other], merged_items: { gaps: "loop" },
  } }));
  const requests: string[] = [];
  await page.route(base + "/items/*/recheck", async route => {
    expect(route.request().method()).toBe("POST");
    requests.push(new URL(route.request().url()).pathname);
    if (requests.length === 1) return route.fulfill({ status: 503, json: { detail: "Check unavailable" } });
    if (route.request().url().endsWith("/loop/recheck")) {
      const id = "audit-" + requests.length;
      loop.suggestions.audit_job = { id, status: "running", progress: 45, applied: false };
      return route.fulfill({ status: 202, json: { audit_job_id: id } });
    }
    return route.fulfill({ json: { refreshed: false } });
  });
  await page.goto("/brand/mockreal/plan?item=gaps");
  const drawer = page.getByRole("dialog");
  const panel = drawer.getByRole("region", { name: "Website coverage" });
  await expect(drawer.getByText("#203", { exact: true })).toBeVisible();
  await expect(panel.getByText("1/2 found")).toBeVisible();
  await expect(panel.getByText(/Publish missing pages/)).toBeVisible();
  await expect(panel.getByText(/Last audit/)).toBeVisible();
  await expect(panel.locator("tbody tr").first()).toContainText("Contact");
  await expect(drawer.getByRole("heading", { name: "Results" })).toHaveCount(0);
  await expect(drawer.getByRole("checkbox")).toHaveCount(5);
  await drawer.getByRole("checkbox", { name: "Check offer" }).check();
  await expect(drawer.getByText("1/5", { exact: true })).toBeVisible();
  await drawer.getByRole("checkbox", { name: "Check delivery" }).click();
  await expect(drawer.getByText("Unable to save")).toBeVisible();
  await expect(drawer.getByRole("checkbox", { name: "Check delivery" })).not.toBeChecked();
  const copy = drawer.getByRole("button", { name: "Copy site findings" });
  await copy.click();
  await expect(drawer.getByRole("button", { name: "Site findings copied" })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
    "Contact (Support) · Not found — Customers need help.\nPricing (Decide) · Found · https://mockreal.com/pricing · https://mockreal.com/plans");
  const recheck = page.getByRole("button", { name: "Re-check", exact: true });
  await recheck.click();
  await expect(drawer.getByText("Check unavailable")).toBeVisible();
  await recheck.click();
  await expect(drawer.getByText("Checking website… 45%")).toBeVisible();
  await expect(drawer.getByRole("group", { name: "Task status" }).getByRole("button", { name: "Checking…" })).toBeDisabled();
  await expect(panel.getByText("1/2 found")).toBeVisible();
  loop.suggestions.audit_job!.status = "failed";
  await expect(drawer.getByText("Website audit failed. Previous findings kept.")).toBeVisible();
  await recheck.click();
  await expect(drawer.getByText("Checking website… 45%")).toBeVisible();
  coverage[1] = { ...coverage[1], found: true, examples: ["https://mockreal.com/contact"] };
  loop.suggestions.audit_at = "2026-12-27T10:30:00Z";
  Object.assign(loop.suggestions.audit_job!, { status: "succeeded", progress: 100, applied: true });
  await expect(drawer.getByText("Coverage refreshed.")).toBeVisible();
  await expect(panel.locator("time")).toHaveAttribute("datetime", loop.suggestions.audit_at);
  await expect(panel.getByText("2/2 found")).toBeVisible();
  await expect(drawer.getByRole("checkbox", { name: "Check offer" })).toBeChecked();
  await expect(drawer.locator('a[href="https://mockreal.com/contact"]')).toBeVisible();
  await expect(drawer.getByRole("button", { name: "Mark done", exact: true })).toBeVisible();
  await drawer.getByRole("button", { name: "Expand", exact: true }).click();
  await page.reload();
  const offer = page.getByRole("checkbox", { name: "Check offer" });
  await expect(offer).toBeChecked();
  await offer.uncheck();
  await expect(page.getByText("0/5", { exact: true })).toBeVisible();
  await page.goto("/brand/mockreal/plan/call");
  await recheck.click();
  await expect(page.getByText(/This task needs manual review/)).toBeVisible();
  expect(requests).toEqual(["loop", "loop", "loop", "call"].map(id => `/api/brands/mockreal-id/plan/items/${id}/recheck`));
});

test("a viewer can copy site findings but cannot re-check or change the task", async ({ page }) => {
  await mockApp(page, { viewer: true });
  await page.route("**/api/brands/mockreal-id/plan", route => route.fulfill({ json: {
    summary: {}, setup: [], routine: [], fix: [], members: [], business: [
      { id: "loop", key: "business:closed_loop", title: "Check the customer journey", category: "business",
        section: "business", cadence: "once", status: "todo", suggestions: { coverage: [{ area: "Pricing", stage: "Decide", found: false }], checklist: [{ id: "offer", label: "Pricing is clear.", checked: true }] } },
    ],
  } }));
  await page.goto("/brand/mockreal/plan/loop");
  await expect(page.getByRole("button", { name: "Copy site findings" })).toBeVisible();
  await expect(page.getByRole("checkbox", { name: "Pricing is clear." })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Re-check", exact: true })).toHaveCount(0);
});

test("email signup shows a compact task with optional evidence and a searchable #207 code", async ({ page }) => {
  await mockApp(page);
  const task = {
    id: "signup", code: 207, key: "business:email_capture", title: "Add an email signup form",
    category: "conversion", section: "business", cadence: "once", status: "todo", impact: 60,
    summary: "Offer a guide, checklist or newsletter in return for an email address.",
    original_title: "Add a way to capture emails from visitors who are not ready to buy",
    why: "An email list lets you follow up later.", steps: ["Full signup instructions."],
    quick_steps: ["Add an email field and signup button to your homepage.", "Sign up to test the welcome email."],
    suggestions: { page: "https://seenmesh.com/" }, result_mode: "auto", verification_source: "Website audit",
    auto_measurable: true, target_urls: [], target_keywords: [], evidence: [],
  };
  await page.route("**/api/brands/mockreal-id/plan", route => route.fulfill({ json: {
    summary: {}, setup: [], fix: [], routine: [], members: [], business: [task],
    result_schedules: { verification: { status: "enabled", task_type: "build_growth_plan", next_run_at: "2030-01-01T09:00:00Z" } },
  } }));
  await page.goto("/brand/mockreal/plan");
  const filter = await openColumnFilter(page, "Code");
  await filter.getByRole("textbox").fill("#207");
  await filter.getByRole("textbox").press("Enter");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("table").getByText("#207", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: task.title, exact: true }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByText("#207", { exact: true })).toBeVisible();
  await expect(drawer.getByText(task.summary)).toBeVisible();
  await expect(drawer.getByRole("link", { name: task.suggestions.page })).toBeVisible();
  await expect(drawer.getByText(/Next check/)).toBeVisible();
  await expect(drawer.getByRole("button", { name: "Re-check" })).toBeVisible();
  await expect(drawer.getByText(/Before-and-after tracking/)).toHaveCount(0);
  await expect(drawer.getByRole("heading", { name: "How to do it (2 steps)" })).toBeVisible();
  await expect(drawer.getByText(task.quick_steps[0])).toBeVisible();
  await expect(drawer.getByText(task.quick_steps[1])).toBeVisible();
  await expect(drawer.getByText(task.why)).toBeHidden();
  await expect(drawer.getByText(task.steps[0])).toBeHidden();
  const stepsY = (await drawer.getByRole("heading", { name: "How to do it (2 steps)" }).boundingBox())!.y;
  expect(stepsY).toBeLessThan((await drawer.getByText(/Next check/).boundingBox())!.y);
  await drawer.getByText("Background and evidence").click();
  await expect(drawer.getByText(task.steps[0])).toBeVisible();
  await drawer.getByRole("button", { name: "Expand", exact: true }).click();
  await expect(page.getByText("#207", { exact: true })).toBeVisible();
  await expect(page.getByText(task.why)).toBeHidden();
});

test("Growth Plan renders Markdown without linking URLs or page names inside commands", async ({ page }) => {
  await mockApp(page);
  const command = "curl -sI https://your-domain.com | grep -iE 'content-security|strict-transport|x-frame|x-content-type|referrer-policy|permissions-policy'";
  const item = {
    id: "headers", key: "fix:headers", title: "Review security headers", category: "website",
    section: "fix", cadence: "once", status: "todo", summary: "Check the response headers.",
    why: "Review **missing headers** first.", quick_steps: ["Open SEO Performance and check `HSTS`."],
    steps: ["Check `" + command + "`. See [the guide](https://example.org/guide).",
      "Under Settings use `Settings` or visit https://example.org/test.",
      "Add <link rel=\"icon\">.\n\n```nginx\nadd_header X-Frame-Options SAMEORIGIN;\n```"],
    suggestions: { success_criteria: ["**All pages** pass."], measurement: "Review `X-Frame-Options`." },
    evidence: [{ summary: "Found *one* issue. ![remote](https://example.org/image) [unsafe](data:text/plain,example)" }],
  };
  await page.route("**/api/brands/mockreal-id/plan", route => route.fulfill({ json: {
    summary: {}, setup: [], business: [], routine: [], members: [], fix: [item],
  } }));
  await page.goto("/brand/mockreal/plan");
  await page.getByRole("button", { name: item.title, exact: true }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByRole("heading", { name: "How to do it (1 step)" })).toBeVisible();
  await expect(drawer.getByRole("link", { name: "SEO Performance" })).toHaveAttribute("href", "/brand/mockreal/seo/audit-and-pages");
  await expect(drawer.locator("code").first()).toHaveText("HSTS");
  await drawer.getByText("Background and evidence").click();
  const details = drawer.locator("details").filter({ hasText: "Background and evidence" });
  await expect(details.locator("strong")).toHaveText(["missing headers", "All pages"]);
  await expect(details.locator("em")).toHaveText("one");
  const inline = details.locator("code").first();
  await expect(inline).toHaveText(command);
  for (const code of [drawer.locator("code").first(), inline]) {
    const ratio = await code.evaluate(el =>
      parseFloat(getComputedStyle(el).fontSize) / parseFloat(getComputedStyle(el.parentElement!).fontSize));
    expect(ratio).toBeLessThan(1);
    expect(ratio).toBeGreaterThan(0.8);
  }
  await expect(inline).toHaveCSS("box-decoration-break", "clone");
  await expect(inline).toHaveCSS("border-top-style", "solid");
  await expect(inline).toHaveCSS("border-top-width", "1px");
  await expect(details.locator("pre code")).toHaveCSS("border-top-width", "0px");
  const light = await inline.evaluate(el => getComputedStyle(el).backgroundColor);
  await page.evaluate(() => document.documentElement.classList.add("dark"));
  await expect(inline).not.toHaveCSS("background-color", light);
  await expect(details.locator("pre code")).toHaveText("add_header X-Frame-Options SAMEORIGIN;");
  await expect(details.getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/brand/mockreal/settings");
  await expect(details.getByRole("link", { name: "the guide" })).toHaveAttribute("href", "https://example.org/guide");
  await expect(details.getByRole("link", { name: "https://example.org/test" })).toHaveAttribute("target", "_blank");
  await expect(details).toContainText('<link rel="icon">');
  await expect(details.locator("code a, a code, img, link, a[href^='data:']")).toHaveCount(0);
  await expect(details).not.toContainText("`");
  await page.setViewportSize({ width: 375, height: 812 });
  await expect.poll(() => drawer.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
});

test("task status and Re-check sit immediately left of impact in the drawer and full page", async ({ page }) => {
  await mockApp(page);
  const base = "**/api/brands/mockreal-id/plan";
  const task = {
    id: "headers", code: 310, key: "fix:headers", title: "Add missing security headers", category: "website",
    section: "fix", cadence: "once", status: "in_progress", impact: 31, result_mode: "manual",
    priority: 22, confidence: 0.8, score_breakdown: { effort_factor: 0.9 },
    summary: "Check which headers are absent before changing your site’s policy.",
    quick_steps: ["Review response headers on the affected pages.", "Test policy changes before enforcing them.", "Rerun the audit."],
    steps: ["Check `X-Frame-Options`."], suggestions: {}, evidence: [],
    history: [{ event: "updated", at: "2026-12-24T12:00:00Z" }],
  };
  await page.route(base, route => route.fulfill({ json: {
    summary: {}, setup: [], routine: [], fix: [task], members: [],
  } }));
  await page.route(base + "/items/headers/recheck", route => {
    task.status = "done";
    return route.fulfill({ json: { refreshed: true } });
  });
  await page.goto("/brand/mockreal/plan?item=headers");
  const drawer = page.getByRole("dialog");
  const group = page.getByRole("group", { name: "Task status" });
  const check = group.getByRole("button", { name: "Re-check" });
  const overview = page.getByRole("region", { name: "Task overview" });
  const impact = overview.getByRole("button", { name: "Impact score 31 out of 100" });
  const expectStatusBesideImpact = async () => {
    const status = (await group.boundingBox())!;
    const score = (await impact.boundingBox())!;
    const gap = score.x - status.x - status.width;
    expect(gap).toBeGreaterThan(0);
    expect(gap).toBeLessThanOrEqual(16);
    expect(Math.abs(status.y + status.height / 2 - score.y - score.height / 2)).toBeLessThan(2);
    expect(await overview.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  };
  await expect(group.getByText("In progress")).toBeVisible();
  await expectStatusBesideImpact();
  await expect(impact).toHaveText("31");
  await expect(impact.locator("svg")).toHaveCount(0);
  await expect(overview.getByText("impact", { exact: true })).toHaveCount(0);
  await impact.hover();
  const hint = page.getByRole("tooltip").filter({ hasText: "Impact score" });
  await expect(hint).toContainText("Impact score · 31/100");
  await expect(hint).toContainText("Priority 22");
  await group.hover();
  await expect(hint).toHaveCount(0);
  await expect(drawer.getByText("#310", { exact: true })).toHaveCSS("font-size", "12px");
  await expect(check).toBeVisible();
  await expect(drawer.getByText(task.quick_steps[0])).toBeVisible();
  await expect(drawer.getByText("Manual review")).toHaveCount(0);
  await expect(drawer.locator("details details")).toHaveCount(0);
  await expect(drawer.getByText("History", { exact: true })).toHaveCount(0);
  const activity = overview.getByRole("link", { name: "Task activity" });
  await expect(activity).toHaveAttribute("href", "/brand/mockreal/plan/activity?item=headers");
  await expect(drawer.getByText("X-Frame-Options")).toBeHidden();
  await page.setViewportSize({ width: 320, height: 780 });
  await expectStatusBesideImpact();
  await page.setViewportSize({ width: 1280, height: 800 });
  await drawer.getByRole("button", { name: "Expand", exact: true }).click();
  await expect(page.getByRole("heading", { name: task.title })).toBeVisible();
  await expect(page.getByRole("button", { name: "Re-check" })).toHaveCount(1);
  await expect(activity).toBeVisible();
  await expectStatusBesideImpact();
  await check.focus();
  await page.keyboard.press("Tab");
  await expect(impact).toBeFocused();
  await expect(hint).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(hint).toHaveCount(0);
  await page.setViewportSize({ width: 360, height: 780 });
  await expect(check).toBeInViewport();
  await expectStatusBesideImpact();
  await check.click();
  await expect(group.getByText("Done", { exact: true })).toBeVisible();
  await expect(page.getByText(/Completion was recorded manually/)).toBeVisible();
});

test("task actions fit one row and keep optional notes collapsed until requested", async ({ page }) => {
  await mockApp(page);
  const base = "**/api/brands/mockreal-id/plan";
  const task = {
    id: "partner", code: 900, key: "manual:partner", title: "Contact partner", section: "manual",
    category: "general", cadence: "once", status: "todo", result_mode: "manual", suggestions: {},
    assignee_id: null, note: null, steps: [], evidence: [], history: [],
  };
  await page.route(base, route => route.fulfill({ json: {
    summary: {}, setup: [], fix: [], business: [], routine: [], members: [person], manual: [task],
  } }));
  await page.route(base + "/items/partner/assign", route => {
    task.assignee_id = route.request().postDataJSON().user_id;
    return route.fulfill({ json: task });
  });
  await page.route(base + "/items/partner/status", route => {
    Object.assign(task, route.request().postDataJSON());
    return route.fulfill({ json: task });
  });
  await page.goto("/brand/mockreal/plan?item=partner");
  const bar = page.getByRole("group", { name: "Task actions" });
  const assignee = bar.getByRole("combobox", { name: "Assigned to" });
  await expect(assignee.locator("option:checked")).toHaveText("Assigned to");
  await assignee.selectOption(person.id);
  await expect(assignee).toHaveValue(person.id);
  await assignee.selectOption("");
  await expect(assignee).toHaveValue("");
  const note = bar.getByRole("button", { name: "Result note" });
  const field = page.getByRole("textbox", { name: "Result note (optional)" });
  await expect(field).toHaveCount(0);
  await note.click();
  await field.fill("Sent the proposal");
  await note.click();
  await expect(field).toHaveCount(0);
  await note.click();
  await expect(field).toHaveValue("Sent the proposal");
  const fits = () => bar.evaluate(el => el.scrollWidth <= el.clientWidth && el.clientHeight <= 34);
  await expect.poll(fits).toBe(true);
  await page.setViewportSize({ width: 360, height: 780 });
  await expect.poll(fits).toBe(true);
  await bar.getByRole("button", { name: "More task actions" }).click();
  await expect(page.getByRole("button", { name: "Start task" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Remove task" })).toBeVisible();
  await page.keyboard.press("Escape");
  await bar.getByRole("button", { name: "Mark done" }).click();
  await expect(bar.getByRole("button", { name: "Edit result" })).toHaveAttribute("aria-expanded", "false");
  await bar.getByRole("button", { name: "Edit result" }).click();
  await expect(page.getByRole("textbox", { name: "Result note" })).toHaveValue("Sent the proposal");
});

async function mockGrowthPlan(page: Page, viewer = false) {
  await mockApp(page, viewer ? { viewer: true } : {});
  const base = { section: "fix", category: "content", cadence: "once", status: "todo", steps: [], summary: "Check the evidence.",
    evidence: [], impact: 70, effort: 2, origin: "rule", assignee_id: null, target_keywords: [], target_urls: [], affects: [], history: [], completions: [] };
  const fix = [
    { ...base, id: "comparisons", title: "Create comparison pages", key: "fix:comparison_pages", code: 615,
      suggestions: { pages_to_write: ["TestCo", "MockPro"].map(name => ({ title: "MockReal vs " + name, outline: ["Pricing", "Who each tool helps"], url_suggestion: "/compare/" + name.toLowerCase() })) } },
    { ...base, id: "citations", title: "Review third-party AI citations", key: "fix:ai_third_party_citations", code: 705, category: "ai_visibility",
      suggestions: { prompts: [{ prompt: "How can I practice interviews?", provider: "example", models: ["Writer"], samples: 5, mentioned: 0.8, own_cited: 0.2,
        cited_instead: [["forum.test", 3]], examples: { "forum.test": "https://forum.test/topic" } }] } },
    { ...base, id: "conversions", title: "Improve low-converting pages", key: "fix:low_conversion", code: 804, category: "conversion",
      suggestions: { site_median_conversion_rate: 0.05, pages: [{ landing_page: "https://mockreal.com/plans", sessions: 500, conversions: 0, conversion_rate: 0 }] } },
    { ...base, id: "directory", title: "Claim profiles", key: "business:listings", source: "business:listings", category: "business", code: 401,
      suggestions: { listings: [{ name: "G2", domain: "g2.com", for: "B2B software" }] } },
    { ...base, id: "mentions", title: "Reply to brand mentions", key: "routine:respond", code: 503, category: "brand", suggestions: {} },
    { ...base, id: "tracking", title: "Track a conversion event", key: "fix:no_conversion_event", code: 803, category: "conversion", suggestions: {} },
    { ...base, id: "launch", title: "Plan a product launch", key: "strategy:launch", code: 808, category: "growth", suggestions: {} },
    { ...base, id: "profile", title: "Complete your marketing profile", key: "setup:marketing_profile", code: 108, category: "setup", suggestions: {} },
  ];
  await page.route("**/api/brands/mockreal-id/plan", route => route.fulfill({ json: {
    summary: { total: fix.length }, setup: [], business: [], strategy: [], fix, routine: [], manual: [], members: [],
  } }));
  await page.route("**/api/brands/mockreal-id/content/writers", route => route.fulfill({ json: { writers: [{ provider_key: "example", display_name: "Writer" }] } }));
}

test("plan evidence opens the selected comparison, distinguishes citations and shows zero conversions", async ({ page }) => {
  await mockGrowthPlan(page);
  await page.goto("/brand/mockreal/plan/comparisons");
  await page.getByRole("button", { name: "Prepare comparison for MockReal vs MockPro" }).click();
  await expect(page.getByLabel("Topic or goal")).toHaveValue("MockReal vs MockPro");
  await expect(page.getByLabel("Draft type")).toHaveValue("article");
  await page.goto("/brand/mockreal/plan/citations");
  await expect(page.getByText(/Brand mentioned in 80.0%/)).toContainText("Site cited in 20.0%");
  await expect(page.getByRole("link", { name: "forum.test" })).toHaveAttribute("href", "https://forum.test/topic");
  await expect(page.getByText(/Missed AI mentions/)).toHaveCount(0);
  await page.goto("/brand/mockreal/plan/conversions");
  await expect(page.getByText(/Site median 5.00%/)).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: "mockreal.com/plans" }).getByRole("cell")).toHaveText(["https://mockreal.com/plans", "500", "0", "0.00%", "Draft copy"]);
  await page.getByRole("button", { name: "Draft page copy for /plans" }).click();
  await expect(page.getByLabel("Draft type")).toHaveValue("page_copy");
  await expect(page.getByLabel("Topic or goal")).toHaveValue("Clearer offer and call to action for /plans");
});

test("the marketing profile keeps entered facts, and a research task reuses a customer question", async ({ page }) => {
  await mockGrowthPlan(page);
  let approved: any;
  await page.route("**/api/brands/mockreal-id/marketing/profile", async route => {
    if (route.request().method() === "PUT") approved = route.request().postDataJSON();
    await route.fulfill({ json: { fields: approved ?? {}, kit: {}, suggestions: { tagline: "Suggested headline", benefits: "Practice interviews" },
      approved_at: approved ? "2026-12-01T12:00:00Z" : null } });
  });
  await page.route("**/api/brands/mockreal-id/marketing/research", route => route.fulfill({ json: {
    groups: [{ about: "competitors", topic: "Pricing", intent: "complaint", count: 3,
      examples: [{ text: "Too expensive for a small team", url: "https://forum.test/a", at: "2026-12-01T12:00:00Z", entity: "MockPro" }] }],
    questions: [{ query: "How do I practice interviews?", impressions: 120, page: "https://mockreal.com" }],
  } }));
  await page.goto("/brand/mockreal/plan/profile");
  await page.getByRole("link", { name: "Open the marketing profile" }).click();
  await expect(page).toHaveURL(/\/brand\/mockreal\/settings\/marketing-profile$/);
  await expect(page.getByRole("heading", { name: "Marketing profile", level: 1 })).toBeVisible();
  await expect(page.getByRole("button", { name: "Delete brand" })).toHaveCount(0);
  await page.getByText("Set up profile", { exact: true }).click();
  await page.getByLabel("Tagline").fill("My own headline");
  await page.getByText("Suggest from website").click();
  await expect(page.getByLabel("Benefits")).toHaveValue("Practice interviews");
  await expect(page.getByLabel("Tagline")).toHaveValue("My own headline");
  expect(approved).toBeUndefined();
  await page.getByRole("button", { name: "Approve and save" }).click();
  await expect(page.getByRole("button", { name: "Edit profile" })).toBeVisible();
  expect(approved).toEqual({ tagline: "My own headline", benefits: "Practice interviews" });
  // The approved profile is readable without opening the form.
  await expect(page.getByRole("definition").filter({ hasText: "Practice interviews" })).toBeVisible();
  await page.goto("/brand/mockreal/plan");
  await expect(page.getByRole("link", { name: "Drafts", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Plan tools" })).toHaveCount(0);
  await page.goto("/brand/mockreal/plan/mentions");
  await page.getByText("Customer research", { exact: true }).click();
  await expect(page.getByRole("heading", { name: "What people say about competitors" })).toBeVisible();
  await page.getByText("Pricing · complaint").click();
  await expect(page.getByText("MockPro ·")).toBeVisible();
  await page.getByRole("button", { name: "Prepare resource" }).click();
  await expect(page.getByLabel("Draft type")).toHaveValue("lead_magnet");
  await expect(page.getByLabel("Topic or goal")).toHaveValue("How do I practice interviews?");
});

test("the listings task shows per-brand directory decisions and requires an explicit public link check", async ({ page }) => {
  await mockGrowthPlan(page);
  const placements: any[] = [];
  let checks = 0;
  await page.route("**/api/brands/mockreal-id/plan/listings*", route => route.fulfill({ json: {
    available: true, total: 1, audiences: [], reddit: { subreddits: [], count: 0 }, destinations: [{
      name: "Test Directory", key: "listing:directory.test", slug: "directory", type: "directory", website_url: "https://directory.test",
      submission_url: "https://directory.test/submit", pricing: "conditional", pricing_note: "Free placement requires a homepage link.",
      catalog: "marketingskills", route: "submit", citations: 4, audience: "Software",
    }],
  } }));
  await page.route("**/api/brands/mockreal-id/marketing/placements", async route => {
    if (route.request().method() === "PUT") placements.push({ ...route.request().postDataJSON(), id: "row", key: "listing:directory.test", evidence: {} });
    await route.fulfill({ json: { placements, opportunities: [] } });
  });
  await page.route("**/api/brands/mockreal-id/marketing/placements/row/check", async route => {
    checks += 1;
    placements[0].evidence = { profile: true, linked: true, link: { rel: ["nofollow"] } };
    await route.fulfill({ json: placements[0].evidence });
  });
  await page.goto("/brand/mockreal/plan/directory");
  await page.getByText("Where to submit").click();
  await expect(page.getByText("Free placement requires a homepage link.", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole("button", { name: "Track Test Directory" })).toBeInViewport();
  await expect(page.getByText("conditional · Free placement requires a homepage link.", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 840 });
  await page.getByRole("button", { name: "Track Test Directory" }).click();
  await page.getByLabel("Placement status").selectOption("submitted");
  await page.getByLabel("Public URL").fill("https://directory.test/product");
  await page.getByRole("button", { name: "Save placement" }).click();
  await expect(page.getByText("Profile · Unconfirmed")).toBeVisible();
  expect(placements[0].monitor).toBe(false);
  expect(checks).toBe(0);
  await page.getByRole("button", { name: "Check · 1 crawl URL" }).click();
  await expect(page.getByText("Direct link · Verified")).toBeVisible();
  await expect(page.getByText("nofollow")).toBeVisible();
  expect(checks).toBe(1);
});

test("the Drafts page reviews a draft without applying or publishing changes automatically", async ({ page }) => {
  await mockGrowthPlan(page);
  let draft = { id: "draft", kind: "copy_review", title: "Suggested edits", topic: "Homepage", channel: "homepage", body: "Try this thing today.",
    created_at: "2026-12-01T12:00:00Z", status: "draft", assets: { edits: [{ original: "this thing", replacement: "MockReal", reason: "Say which product." }] } };
  await page.route("**/api/brands/mockreal-id/content", route => route.fulfill({ json: [draft] }));
  await page.route("**/api/brands/mockreal-id/content/draft", async route => {
    draft = { ...draft, ...route.request().postDataJSON() };
    await route.fulfill({ json: draft });
  });
  await page.goto("/brand/mockreal/plan");
  await page.getByRole("link", { name: "Drafts", exact: true }).click();
  await expect(page).toHaveURL(/\/brand\/mockreal\/plan\/drafts$/);
  const dialog = page.locator("main");
  await dialog.getByRole("button", { name: "Suggested edits" }).click();
  await expect(dialog.getByLabel("Draft text")).toHaveValue("Try this thing today.");
  await dialog.getByRole("button", { name: "Accept" }).click();
  await expect(dialog.getByLabel("Draft text")).toHaveValue("Try MockReal today.");
  expect(draft.body).toBe("Try this thing today.");
  await dialog.getByRole("button", { name: "Save", exact: true }).click();
  await expect.poll(() => draft.body).toBe("Try MockReal today.");
  expect(draft.status).toBe("draft");
  await page.goto("/brand/mockreal/plan/tracking");
  await page.getByText("Conversion tracking and results", { exact: true }).click();
  await expect(dialog.getByText(/No analytics rows yet/)).toBeVisible();
  await dialog.getByText("Campaign link", { exact: true }).click();
  await dialog.getByLabel("Landing page URL").fill("https://mockreal.com/pricing?ref=spring");
  for (const [field, value] of [["source", "directory.test"], ["medium", "referral"], ["campaign", "spring"]]) {
    await dialog.getByLabel("utm_" + field).fill(value);
  }
  await expect(dialog.getByText(/ref=spring&utm_source=directory.test/)).toBeVisible();
});

test("Settings opens as sub-pages and old card links land on the right one", async ({ page }) => {
  const requests = await mockApp(page, { owner: true });
  await page.goto("/brand/mockreal/settings");
  const menu = page.locator("aside").getByRole("group", { name: "Settings" });
  await expect(menu.getByRole("link")).toHaveText(["Brand", "Marketing profile", "Data sources", "Revenue model"]);
  await expect(page.getByRole("button", { name: "Delete brand", exact: true })).toBeVisible();
  await expect(page.getByText("Website data sources", { exact: true })).toHaveCount(0);
  await expect(page.getByLabel("Monthly brand token budget")).toHaveCount(0);
  const summary = page.getByLabel("Email members a weekly summary (Mondays)");
  await expect(summary).toBeChecked();
  await summary.click();
  await expect.poll(() => requests.find(r => r.method === "PATCH" && r.path === "/brands/mockreal-id")?.body?.settings?.digest_enabled).toBe(false);
  await menu.getByRole("link", { name: "Revenue model" }).click();
  await expect(page).toHaveURL(/\/brand\/mockreal\/settings\/revenue$/);
  await expect(page.getByRole("button", { name: "Delete brand", exact: true })).toHaveCount(0);
  await page.goto("/brand/mockreal/settings/usage");
  await expect(page).toHaveURL(/\/brand\/mockreal\/settings$/);
  await expect(summary).toBeVisible();
  await page.goto("/brand/mockreal/settings#website-sources");
  await expect(page).toHaveURL(/\/brand\/mockreal\/settings\/data-sources$/);
  await expect(page.getByText("Website data sources", { exact: true })).toBeVisible();
  await page.goto("/brand/mockreal/settings#marketing-profile");
  await expect(page).toHaveURL(/\/brand\/mockreal\/settings\/marketing-profile$/);
});

test("the launch checklist lives in its task and links each step to where the work is done", async ({ page }) => {
  await mockGrowthPlan(page);
  let launch: any = null;
  await page.route("**/api/brands/mockreal-id/marketing/launch", async route => {
    if (route.request().method() === "PUT") {
      const body = route.request().postDataJSON();
      launch = { ...body, steps: [{ key: "destinations", task: "Choose directories and check their launch rules", due: "2026-12-08" },
        { key: "posts", task: "Prepare channel drafts and tracking links", due: "2026-12-13" }] };
    }
    await route.fulfill({ json: launch });
  });
  await page.route("**/api/brands/mockreal-id/marketing/results/launch", route => route.fulfill({ json: { ready: false, available_on: "2026-12-25" } }));
  await page.goto("/brand/mockreal/plan/launch");
  await page.getByLabel("Launch name").fill("Version 2");
  await page.getByLabel("Launch date").fill("2026-12-15");
  await page.getByRole("button", { name: "Create checklist" }).click();
  await expect(page.getByText("Choose directories and check their launch rules")).toBeVisible();
  await expect(page.getByRole("link", { name: "Drafts", exact: true })).toHaveAttribute("href", "/brand/mockreal/plan/drafts");
  await page.getByText("Results since launch").click();
  await expect(page.getByText(/First comparison available/)).toBeVisible();
  await page.getByRole("link", { name: "Directories" }).click();
  // A task code in the URL opens that task.
  await expect(page).toHaveURL(/\/brand\/mockreal\/plan\?item=directory$/);
});

/** Replace the mocked plan with the given tasks. Later routes take precedence over the fixture's. */
async function planWith(page: Page, tasks: Record<string, unknown>[]) {
  const base = { section: "fix", category: "content", cadence: "once", status: "todo", steps: [], summary: "Check the evidence.",
    evidence: [], impact: 70, effort: 2, origin: "rule", assignee_id: null, target_keywords: [], target_urls: [], affects: [], history: [], completions: [],
    suggestions: {} };
  const fix = tasks.map(task => ({ ...base, ...task }));
  await page.route("**/api/brands/mockreal-id/plan", route => route.fulfill({ json: {
    summary: { total: fix.length }, setup: [], business: [], strategy: [], fix, routine: [], manual: [], members: [],
  } }));
}

test("an AI profile draft fills only empty fields and saves nothing until the owner approves", async ({ page }) => {
  await mockGrowthPlan(page);
  let approved: any;
  let drafts = 0;
  await page.route("**/api/brands/mockreal-id/marketing/profile", async route => {
    if (route.request().method() === "PUT") approved = route.request().postDataJSON();
    await route.fulfill({ json: { fields: approved ?? {}, kit: {}, suggestions: {}, approved_at: approved ? "2026-12-01T12:00:00Z" : null } });
  });
  await page.route("**/api/brands/mockreal-id/marketing/profile/draft", async route => {
    drafts += 1;
    await route.fulfill({ json: { fields: { tagline: "AI headline", audience: "Job seekers", features: "Mock interviews",
      goals: "Win interview practice searches", avoid: "guaranteed job offers", conversion_event: "sign_up",
      proof_urls: "https://mockreal.com/customers\nhttps://mockreal.com/pricing" },
      pages: ["https://mockreal.com/"], model: "writer" } });
  });
  await page.goto("/brand/mockreal/settings/marketing-profile");
  await page.getByText("Set up profile", { exact: true }).click();
  await page.getByLabel("Tagline").fill("My own headline");
  await page.getByRole("button", { name: "Draft with AI" }).click();
  await expect(page.getByLabel("Who you serve")).toHaveValue("Job seekers");
  await expect(page.getByLabel("Key features")).toHaveValue("Mock interviews");
  await expect(page.getByLabel("Tagline")).toHaveValue("My own headline");
  await expect(page.getByLabel("Proof URLs")).toHaveValue("https://mockreal.com/customers\nhttps://mockreal.com/pricing");
  await expect(page.getByLabel("Marketing goals")).toHaveValue("Win interview practice searches");
  await expect(page.getByLabel("Claims and terms to avoid")).toHaveValue("guaranteed job offers");
  await expect(page.getByLabel("GA4 conversion event")).toHaveValue("sign_up");
  await expect(page.getByRole("status")).toHaveText("Drafted 6 fields from your website. Check each one before approving.");
  await expect(page.getByText("Who you serve · Suggested")).toBeVisible();
  await expect(page.getByText("Marketing goals · Suggested")).toBeVisible();
  expect(drafts).toBe(1);
  expect(approved).toBeUndefined();
  await page.getByRole("button", { name: "Approve and save" }).click();
  await expect(page.getByRole("button", { name: "Edit profile" })).toBeVisible();
  expect(approved).toEqual({ tagline: "My own headline", audience: "Job seekers", features: "Mock interviews",
    goals: "Win interview practice searches", avoid: "guaranteed job offers", conversion_event: "sign_up",
    proof_urls: "https://mockreal.com/customers\nhttps://mockreal.com/pricing" });
});

test("the backlinks task lists mentions without a link and drafts an outreach email for the chosen site", async ({ page }) => {
  await mockGrowthPlan(page);
  await planWith(page, [{ id: "backlinks", title: "Earn two relevant backlinks", key: "business:backlinks", code: 400, category: "backlinks" }]);
  const saved: any[] = [];
  let requested: any;
  await page.route("**/api/brands/mockreal-id/marketing/placements", async route => {
    if (route.request().method() === "PUT") saved.push(route.request().postDataJSON());
    await route.fulfill({ json: { placements: [], has_referrals: true,
      opportunities: [{ name: "forum.test", site_url: "https://forum.test", citations: 3, referring: false }],
      mentions: [{ name: "news.test", site_url: "https://news.test", url: "https://news.test/review", title: "MockReal reviewed", at: "2026-12-01T12:00:00Z", mentions: 2 }] } });
  });
  await page.route("**/api/brands/mockreal-id/content?plan_item_id=backlinks", route => route.fulfill({ json: [] }));
  await page.route("**/api/brands/mockreal-id/content/generate", async route => {
    requested = route.request().postDataJSON();
    await route.fulfill({ status: 202, json: { id: "job-1", status: "queued" } });
  });
  await page.route("**/api/brands/mockreal-id/content/jobs/job-1", route => route.fulfill({ json: { status: "succeeded", error: null } }));
  await page.goto("/brand/mockreal/plan/backlinks");
  await page.getByText("Track links and outreach", { exact: true }).click();
  await page.getByText("Mentions without a link · 1", { exact: true }).click();
  await expect(page.getByRole("link", { name: "MockReal reviewed" })).toHaveAttribute("href", "https://news.test/review");
  await expect(page.getByText(/news\.test · .* · 2 mentions/)).toBeVisible();
  // Tracking a mention keeps its page, so the existing check can look for a link there.
  await page.getByRole("button", { name: "Track news.test" }).click();
  await expect(page.getByLabel("Public URL")).toHaveValue("https://news.test/review");
  await page.getByRole("button", { name: "Save placement" }).click();
  await expect.poll(() => saved[0]?.public_url).toBe("https://news.test/review");
  expect(saved[0]).toMatchObject({ kind: "outreach", status: "planned", site_url: "https://news.test" });
  await page.getByRole("button", { name: "Draft an outreach email to news.test" }).click();
  await expect(page.getByLabel("Draft type")).toHaveValue("pitch");
  await expect(page.getByLabel("Channel")).toHaveValue("email");
  await expect(page.getByLabel("Topic or goal")).toHaveValue("Outreach to news.test");
  await expect(page.getByLabel("Website or page to contact")).toHaveValue("https://news.test/review");
  await expect(page.getByText(/Nothing is sent\./)).toBeVisible();
  expect(requested).toBeUndefined();
  await page.getByRole("button", { name: /Generate draft/ }).click();
  await expect(page.getByText("Draft ready")).toBeVisible();
  expect(requested).toMatchObject({ kind: "pitch", channel: "email", topic: "Outreach to news.test", target_url: "https://news.test/review",
    plan_item_id: "backlinks", source_text: null });
  // A cited site without a mention is contacted at its home page.
  await page.getByText("Link opportunities · 1", { exact: true }).click();
  await page.getByRole("button", { name: "Draft an outreach email to forum.test" }).click();
  await expect(page.getByLabel("Website or page to contact")).toHaveValue("https://forum.test");
  // Other draft types never send a contact page.
  await page.getByLabel("Draft type").selectOption("article");
  await expect(page.getByLabel("Website or page to contact")).toHaveCount(0);
  await page.getByRole("button", { name: /Generate draft/ }).click();
  await expect.poll(() => requested.kind).toBe("article");
  expect(requested.target_url).toBeNull();
});

test("an outreach email draft is sent by the owner and offers no publication steps", async ({ page }) => {
  await mockGrowthPlan(page);
  await page.route("**/api/brands/mockreal-id/content", route => route.fulfill({ json: [{ id: "pitch", kind: "pitch", channel: "email",
    title: "A correction for your roundup", topic: "Outreach to news.test", body: "Hi [name],", status: "approved", created_at: "2026-12-01T12:00:00Z",
    assets: { target_url: "https://news.test/review", angle: "AI answers cite this page.", checks: ["Editor name"] } }] }));
  await page.goto("/brand/mockreal/plan/drafts");
  const main = page.locator("main");
  await expect(main.getByText("Outreach email", { exact: true }).last()).toBeVisible();
  await main.getByRole("button", { name: "A correction for your roundup" }).click();
  await expect(main.getByText("Send it yourself from your own mailbox. Seenmesh does not send email.")).toBeVisible();
  await expect(main.getByRole("link", { name: "https://news.test/review" })).toBeVisible();
  await expect(main.getByText("Why this site:")).toBeVisible();
  await expect(main.getByText("Check before sending · Editor name")).toBeVisible();
  await expect(main.getByText("Record publication")).toHaveCount(0);
  await expect(main.getByRole("button", { name: "Adapt for social" })).toHaveCount(0);
});

test("structured data suggestions list several types per page and name the facts still to add", async ({ page }) => {
  await mockGrowthPlan(page);
  await planWith(page, [{ id: "schema", title: "Add structured data", key: "fix:structured_data", code: 324, category: "website" }]);
  const pricing = "https://mockreal.com/pricing";
  await page.route("**/api/brands/mockreal-id/marketing/website", route => route.fulfill({ json: {
    observed_at: "2026-12-01T12:00:00Z", audited: 4, hubs: 0, links: [], pages: [
      { url: pricing, title: "Pricing", kind: "Product", why: "No product or offer markup detected on this pricing page.", found: ["BreadcrumbList"],
        needs: ["Price and currency for each plan"], jsonld: { "@context": "https://schema.org", "@type": "Product", name: "MockReal", url: pricing } },
      { url: pricing, title: "Pricing", kind: "FAQPage", why: "No FAQ markup detected. 3 question headings found.", found: ["BreadcrumbList"],
        needs: ["The answer shown on the page for each question"], jsonld: { "@context": "https://schema.org", "@type": "FAQPage", mainEntity: [] } },
      { url: "https://mockreal.com/", title: "MockReal", kind: "WebSite", why: "No WebSite markup detected.", found: [], needs: [],
        jsonld: { "@context": "https://schema.org", "@type": "WebSite", name: "MockReal", url: "https://mockreal.com/" } },
    ] } }));
  await page.goto("/brand/mockreal/plan/schema");
  await page.getByText("Structured data and internal links", { exact: true }).click();
  await expect(page.getByRole("heading", { name: "Structured data to add · 3 suggestions" })).toBeVisible();
  const choice = page.getByLabel("Structured data suggestion");
  await expect(choice.getByRole("option")).toHaveText(["Product · " + pricing, "FAQPage · " + pricing, "WebSite · https://mockreal.com/"]);
  await expect(page.getByRole("note")).toContainText("Before publishing, add: Price and currency for each plan.");
  await choice.selectOption({ label: "FAQPage · " + pricing });
  await expect(page.getByRole("note")).toContainText("The answer shown on the page for each question");
  await expect(page.getByText("No FAQ markup detected. 3 question headings found.")).toBeVisible();
  await choice.selectOption({ label: "WebSite · https://mockreal.com/" });
  await expect(page.getByRole("note")).toHaveCount(0);
});

test("repeating search patterns list their searches and draft a page only for uncovered ones", async ({ page }) => {
  await mockGrowthPlan(page);
  await planWith(page, [{ id: "patterns", title: "Create pages for repeated search patterns", key: "strategy:page_sets", code: 623,
    section: "strategy", suggestions: { page_sets: [
      { pattern: "mock interview for [audience]", url_pattern: "/mock-interview/for-[audience]", count: 14, keywords: [
        { keyword: "mock interview for nurses", impressions: 320, covered_by: null },
        { keyword: "mock interview for teachers", impressions: null, covered_by: null },
        { keyword: "mock interview for engineers", impressions: 90, covered_by: "/engineers" }] },
      { pattern: "[topic] interview questions", url_pattern: "/interview-questions/[topic]", count: 1, keywords: [
        { keyword: "python interview questions", impressions: 40, covered_by: null }] },
    ] } }]);
  await page.goto("/brand/mockreal/plan/patterns");
  await expect(page.getByRole("heading", { name: "Repeating search patterns" })).toBeVisible();
  const first = page.locator("details").filter({ hasText: "mock interview for [audience]" });
  await expect(first.locator("summary")).toContainText("· 14 searches");
  await expect(first.locator("summary")).toContainText("Suggested URL: /mock-interview/for-[audience]");
  await expect(page.locator("details").filter({ hasText: "[topic] interview questions" }).locator("summary")).toContainText("· 1 search");
  await first.locator("summary").click();
  await expect(first.getByText("Showing 3 of 14 searches.")).toBeVisible();
  await expect(first.getByRole("row").filter({ hasText: "mock interview for engineers" }).getByRole("cell")).toHaveText(["mock interview for engineers", "90", "/engineers", ""]);
  await expect(first.getByRole("button", { name: /^Draft a page for/ })).toHaveCount(2);
  await first.getByRole("button", { name: "Draft a page for mock interview for nurses" }).click();
  await expect(page.getByLabel("Draft type")).toHaveValue("page_copy");
  await expect(page.getByLabel("Channel")).toHaveValue("landing_page");
  await expect(page.getByLabel("Topic or goal")).toHaveValue("mock interview for nurses");
  await expect(page.getByText(/do not publish near-duplicates/)).toBeVisible();
});

test("an invitation link lets a new person set a password and join, and asks an existing login to sign in", async ({ page }) => {
  let registered = false;
  const accepted: any[] = [];
  await page.route("**/api/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/meta") return route.fulfill({ json: { auth_required: true, auth_mode: "users", users_exist: true } });
    if (path === "/api/auth/invitations/acct/secret") return route.fulfill({ json: { email: "new@example.com", workspace: "Acme", registered } });
    if (path === "/api/auth/invitations/acct/secret/accept") {
      accepted.push(route.request().postDataJSON());
      return route.fulfill({ json: { token: "new-session", expires_at: "2099-01-01T00:00:00Z", user: { id: "new", email: "new@example.com", name: "New Person", role: "admin", must_change_password: false } } });
    }
    if (path === "/api/auth/invitations/acct/gone") return route.fulfill({ status: 404, json: { detail: "This invitation is no longer valid. Ask for a new one." } });
    return route.fulfill({ json: [] });
  });
  await page.goto("/invite/acct/gone");
  await expect(page.getByText("This invitation is no longer valid. Ask for a new one.")).toBeVisible();
  registered = true;
  await page.goto("/invite/acct/secret");
  await expect(page.getByRole("status").filter({ hasText: "Sign in as new@example.com to join Acme." })).toBeVisible();
  await expect(page.getByLabel("Email")).toBeVisible();
  registered = false;
  await page.goto("/invite/acct/secret");
  await expect(page.getByRole("heading", { name: "Join Acme" })).toBeVisible();
  await page.getByLabel("Name", { exact: true }).fill("New Person");
  await page.getByLabel("Password", { exact: true }).fill("a-long-password");
  await page.getByLabel("Repeat password", { exact: true }).fill("a-long-password");
  await page.getByRole("button", { name: "Create login and join" }).click();
  await expect(page).toHaveURL(/\/$/);
  expect(accepted).toEqual([{ full_name: "New Person", password: "a-long-password", password_confirmation: "a-long-password" }]);
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem("seenmesh-app")!).state.accountId)).toBe("acct");
});

test("influencing sources show each site's type and share, and the searches AI ran with a keyword action", async ({ page }) => {
  await mockApp(page);
  const base = "**/api/brands/mockreal-id";
  await page.route(base + "/geo/citations", route => route.fulfill({ json: {
    run_id: "latest", total_answers: 4, total_citations: 8,
    types: [{ type: "own", label: "Your site", citations: 2, domains: 1, share: .25 }, { type: "competitor", label: "Competitors", citations: 4, domains: 1, share: .5 },
      { type: "community", label: "Community", citations: 2, domains: 1, share: .25 }],
    methodology: { how: "Each cited site gets one type." },
    domains: [
      { domain: "rival.example", citations: 4, answers: 3, providers: ["openai"], sample_urls: ["https://rival.example/pricing"], type: "competitor", type_label: "Competitors", share: .5 },
      { domain: "mockreal.com", citations: 2, answers: 2, providers: ["openai"], sample_urls: ["https://mockreal.com/guide"], type: "own", type_label: "Your site", share: .25 },
      { domain: "reddit.com", citations: 2, answers: 1, providers: ["gemini"], sample_urls: ["https://reddit.com/r/interviews/1"], type: "community", type_label: "Community", share: .25 }],
  } }));
  let tracked = false;
  const posted: unknown[] = [];
  await page.route(base + "/geo/fanouts", route => route.fulfill({ json: {
    run_id: "latest", answers: 4, answers_with_searches: 2, reporting_answers: 2,
    methodology: { what: "An assistant turns your prompt into searches.", coverage: "Only OpenAI web search and Gemini Google Search report the searches they ran." },
    queries: [
      { query: "best mock interview tools", answers: 2, providers: ["openai"], tracked, brand_mentioned: 1, own_domain_cited: 0, prompt_count: 3,
        prompts: [{ id: "p1", text: "How can I practice interviews?" }, { id: "p2", text: "Which interview tool is best?" }] },
      { query: "mock interview practice", answers: 1, providers: ["gemini"], tracked: true, brand_mentioned: 1, own_domain_cited: 1, prompt_count: 1,
        prompts: [{ id: "p1", text: "How can I practice interviews?" }] }],
  } }));
  await page.route(base + "/keywords", async route => {
    if (route.request().method() !== "POST") return route.fallback();
    posted.push(route.request().postDataJSON());
    tracked = true;
    await route.fulfill({ status: 201, json: [] });
  });
  await page.goto("/brand/mockreal/geo/influencing-sources");
  const types = page.getByRole("group", { name: "Citations by source type" });
  await expect(types.getByRole("button", { name: /Competitors 50%.*4 citations · 1 site/ })).toBeVisible();
  const table = page.getByRole("table").first();
  await expect(table.getByRole("row", { name: /rival\.example.*Competitors.*4.*50%/ })).toBeVisible();
  await expect(table.getByRole("row")).toHaveCount(4);
  await types.getByRole("button", { name: /Community/ }).click();
  await expect(table.getByRole("row")).toHaveCount(2);
  await expect(table.getByRole("row", { name: /reddit\.com/ })).toBeVisible();
  await types.getByRole("button", { name: /Community/ }).click();
  await expect(table.getByRole("row")).toHaveCount(4);

  await expect(page.getByRole("heading", { name: "Searches AI ran before answering" })).toBeVisible();
  await expect(page.getByText("2 of 4 answers in the latest run reported their searches.")).toBeVisible();
  const searches = page.getByRole("table").nth(1);
  const first = searches.getByRole("row", { name: /best mock interview tools/ });
  await expect(first).toContainText("1/2");
  await expect(first).toContainText("and 1 more");
  await expect(searches.getByRole("row", { name: /mock interview practice/ }).getByText("Tracked", { exact: true })).toBeVisible();
  await first.getByRole("button", { name: "Track “best mock interview tools” as a keyword" }).click();
  await expect(first.getByText("Tracked", { exact: true })).toBeVisible();
  expect(posted).toEqual([[{ text: "best mock interview tools" }]]);
});

test("searches explain which sources report them when the latest run has none", async ({ page }) => {
  await mockApp(page);
  await page.route("**/api/brands/mockreal-id/geo/citations", route => route.fulfill({ json: {
    run_id: "latest", total_answers: 1, total_citations: 1, types: [],
    domains: [{ domain: "reddit.com", citations: 1, answers: 1, providers: ["serpapi_ai"], sample_urls: [] }] } }));
  await page.route("**/api/brands/mockreal-id/geo/fanouts", route => route.fulfill({ json: {
    run_id: "latest", answers: 1, answers_with_searches: 0, reporting_answers: 0, queries: [],
    methodology: { what: "x", coverage: "Only OpenAI web search and Gemini Google Search report the searches they ran." } } }));
  await page.goto("/brand/mockreal/geo/influencing-sources");
  await expect(page.getByText("No source in the latest run reports its searches. Only OpenAI web search and Gemini Google Search report the searches they ran.")).toBeVisible();
  await expect(page.getByRole("table")).toHaveCount(1);
});

test("brand perception compares companies and starts the analysis only when asked", async ({ page }) => {
  await mockApp(page);
  const perception = {
    days: 28, analysed_answers: 0, pending_answers: 12, model_ready: false, entities: [] as unknown[],
    methodology: { how: "The writing model reads each sampled answer once." },
  };
  const requested: string[] = [];
  let started = 0;
  await page.route("**/api/brands/mockreal-id/geo/perception?**", route => { requested.push(route.request().url()); return route.fulfill({ json: perception }); });
  await page.route("**/api/brands/mockreal-id/geo/perception/analyze", route => { started += 1; return route.fulfill({ status: 202, json: { id: "job", status: "queued" } }); });
  await page.goto("/brand/mockreal/geo/perception");
  await expect(page.getByRole("heading", { name: "Brand perception" })).toBeVisible();
  await expect(page.getByText("No answers analysed yet")).toBeVisible();
  await expect(page.getByText("0 answers analysed in the last 28 days. 12 in the latest run are waiting.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Analyse 12 answers" })).toBeDisabled();
  await expect(page.getByRole("note")).toHaveText("Ask your administrator to select a model that supports writing before analysing answers.");
  perception.model_ready = true;
  await page.reload();
  await expect(page.getByRole("note")).toHaveCount(0);
  expect(started).toBe(0);
  await page.getByRole("button", { name: "Analyse 12 answers" }).click();
  await expect(page.getByRole("status")).toContainText("Analysis started.");
  await expect(page.getByRole("button", { name: "Analyse 12 answers" })).toBeDisabled();
  expect(started).toBe(1);

  Object.assign(perception, { analysed_answers: 12, pending_answers: 0, entities: [
    { name: "MockReal", type: "brand", answers: 10, positive: 7, neutral: 2, negative: 1,
      attributes: [{ label: "realistic practice", count: 6 }], objections: [{ label: "limited free plan", count: 3, snippet: "The free plan is limited.", observation_id: "a" }] },
    { name: "TestCo", type: "competitor", answers: 4, positive: 1, neutral: 1, negative: 2, attributes: [], objections: [] }] });
  await page.getByLabel("Period").selectOption("90");
  await expect.poll(() => requested.some(url => url.endsWith("days=90"))).toBe(true);
  const own = page.getByRole("row", { name: /MockReal/ });
  await expect(own).toContainText("You");
  await expect(own).toContainText("70% positive");
  await expect(own).toContainText("7 positive · 2 neutral · 1 negative");
  await expect(own).toContainText("realistic practice · 6");
  await expect(own).toContainText("limited free plan · 3");
  const rival = page.getByRole("row", { name: /TestCo/ });
  await expect(rival).toContainText("25% positive");
  await expect(rival).toContainText("Nothing specific");
  await expect(rival).toContainText("None raised");
  await expect(page.getByRole("button", { name: /Analyse/ })).toHaveCount(0);
});

test("a viewer sees brand perception without the analyse action or the model notice", async ({ page }) => {
  await mockApp(page, { viewer: true });
  const perception = { days: 28, analysed_answers: 0, pending_answers: 3, model_ready: false, entities: [], methodology: {} };
  await page.route("**/api/brands/mockreal-id/geo/perception?**", route => route.fulfill({ json: perception }));
  await page.goto("/brand/mockreal/geo/perception");
  await expect(page.getByText("No answers analysed yet")).toBeVisible();
  await expect(page.getByRole("button", { name: /Analyse/ })).toHaveCount(0);
  await expect(page.getByRole("note")).toHaveCount(0);
});

test("prompts show branded and demand, and visibility reports branded and non-branded prompts apart", async ({ page }) => {
  await mockApp(page);
  const prompt = { intent: "informational", topic: null, language: "en", country: "US", is_active: true, samples_per_run: 1, tags: [], created_at: admin.created_at };
  await page.route("**/api/brands/mockreal-id/geo/prompts", route => route.request().method() === "GET" ? route.fulfill({ json: [
    { ...prompt, id: "open", text: "Which interview tool is best?", branded: false, demand: { score: 4, volume: 1300, keyword: "ai interviewer" } },
    { ...prompt, id: "named", text: "Is MockReal worth it?", branded: true, demand: null },
  ] }) : route.fallback());
  await page.goto("/brand/mockreal/geo/prompts");
  const open = page.getByRole("row", { name: /Which interview tool is best/ });
  await expect(open).toContainText("Non-branded");
  await expect(open.getByLabel("Demand 4 of 5")).toHaveAttribute("data-tooltip", "Closest keyword: “ai interviewer” · 1,300 searches a month");
  const named = page.getByRole("row", { name: /Is MockReal worth it/ });
  await expect(named.getByText("Branded", { exact: true })).toBeVisible();
  await expect(named.getByLabel(/Demand \d of 5/)).toHaveCount(0);

  const row = { provider: "openai", models: ["m"], samples: 2, grounded_samples: 2, answer_shown: 2, brand_mention_rate_when_shown: null, brand_avg_position: null,
    own_domain_cited_rate: 0, competitors: {}, top_cited_domains: [], citation_examples: {}, observation_ids: [], intent: "informational", topic: null };
  await page.route("**/api/brands/mockreal-id/geo/visibility", route => route.fulfill({ json: {
    summary: { run_id: "latest", samples: 4, prompts: 2, providers: ["openai"], observed_at: admin.created_at, brand_mention_rate: .5, competitors: {},
      branded: { prompts: 1, samples: 2, brand_mention_rate: 1 }, non_branded: { prompts: 1, samples: 2, brand_mention_rate: 0 } },
    previous: null, methodology: { branded: "A prompt is branded when it names your brand." },
    by_prompt: [{ ...row, prompt_id: "open", prompt: "Which interview tool is best?", branded: false, brand_mention_rate: 0 },
      { ...row, prompt_id: "named", prompt: "Is MockReal worth it?", branded: true, brand_mention_rate: 1 }],
  } }));
  await page.goto("/brand/mockreal/geo/visibility");
  await expect(page.getByRole("note")).toContainText("your brand is named in 0% of answers to 1 non-branded prompt and 100% of answers to 1 branded prompt.");
  await expect(page.getByRole("row", { name: /Is MockReal worth it/ })).toContainText("informational · branded");
  await expect(page.getByRole("row", { name: /Which interview tool is best/ })).not.toContainText("branded");
});

test("competitor status is a badge that toggles, and the website shows on row hover", async ({ page }) => {
  await mockApp(page);
  const base = "**/api/brands/mockreal-id";
  let rivalActive = true;
  let patched: unknown;
  await page.route(base + "/competitors/rival", route => {
    patched = route.request().postDataJSON();
    rivalActive = false;
    return route.fulfill({ json: {} });
  });
  await page.route(base + "/domains", route => route.fulfill({ json: [{ id: "site", role: "competitor", competitor_id: "rival", hostname: "rival.example", base_url: "https://rival.example/", watch_urls: [] }] }));
  await page.route(base + "/competitors", route => route.fulfill({ json: [
    { id: "old", name: "Old", aliases: [], notes: null, source: "manual", is_active: false },
    { id: "rival", name: "Rival", aliases: [], notes: null, source: "suggested:ai_citations", is_active: rivalActive },
  ] }));
  await page.route(base + "/geo/visibility", route => route.fulfill({ json: {
    summary: { competitors: { Rival: 0.5 } }, previous: null,
    disabled_competitors: { Old: { rate: 0.4, previous: 0.2, observed_at: "2026-01-01T00:00:00Z" } },
  } }));
  await page.goto("/brand/mockreal/competitors");
  // A disabled competitor keeps its last recorded figures.
  await expect(page.getByRole("row", { name: /Old/ })).toContainText("40%");
  await expect(page.getByRole("row", { name: /Old/ })).toContainText("gaining +20 pts");

  // Disabled competitors are listed after the enabled ones.
  await expect(page.locator("tbody tr")).toHaveText([/Rival/, /Old/]);
  const rival = page.getByRole("row", { name: /Rival/ });
  await expect(rival.getByText("auto", { exact: true })).toHaveAttribute("data-tooltip", "Auto-detected: found in AI answer citations");
  await expect(rival.getByRole("link", { name: "Rival" })).not.toHaveAttribute("title");
  const website = rival.getByText("rival.example");
  await expect(website).toHaveCSS("opacity", "0");
  await rival.hover();
  await expect(website).toHaveCSS("opacity", "1");

  const old = page.getByRole("row", { name: /Old/ });
  await expect(old.getByText("disabled", { exact: true })).toHaveCount(1);
  await rival.getByRole("button", { name: /Rival is enabled/ }).click();
  await expect.poll(() => patched).toEqual({ is_active: false });
  // The row stays where it is until the page is loaded again.
  await expect(rival.getByRole("button", { name: /Rival is disabled/ })).toBeVisible();
  await expect(page.locator("tbody tr")).toHaveText([/Rival/, /Old/]);
  await page.reload();
  await expect(page.locator("tbody tr")).toHaveText([/Old/, /Rival/]);
});
