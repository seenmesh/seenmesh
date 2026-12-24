import { expect, test, type Page } from "@playwright/test";

const turnstile = { siteKey: "public-test-site", action: "cloud_auth" };
const script = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
const responseField = "cf-turnstile-response";

async function mockWidget(page: Page, failFirst = false) {
  const requests: string[] = [];
  await page.route("https://challenges.cloudflare.com/**", route => {
    requests.push(route.request().url());
    if (failFirst && requests.length === 1) return route.abort();
    return route.fulfill({ contentType: "application/javascript", body: `
      let count = 0;
      window.turnstile = {
        render(container, options) {
          const el = document.createElement("div");
          el.id = "check-" + (++count);
          el.dataset.config = [options.sitekey, options.action, options["response-field"]].join(",");
          for (const [text, callback] of [["Solve", "callback"], ["Expire", "expired-callback"], ["Fail", "error-callback"]]) {
            const button = document.createElement("button");
            button.type = "button";
            button.textContent = text;
            button.onclick = () => options[callback]("proof-" + (el.dataset.resets || 0));
            el.appendChild(button);
          }
          container.appendChild(el);
          return el.id;
        },
        reset(id) {
          const el = document.getElementById(id);
          el.dataset.resets = Number(el.dataset.resets || 0) + 1;
        },
        remove(id) { document.getElementById(id).remove(); }
      };
    ` });
  });
  return requests;
}

function button(page: Page, name: string) {
  return page.getByRole("button", { name, exact: true });
}

async function native(page: Page, enabled = true) {
  await page.route("**/api/meta", route => route.fulfill({ json: {
    auth_required: true, auth_mode: "users", google_login_enabled: true, public_signup_enabled: true,
    turnstile: enabled ? turnstile : null,
  } }));
  await page.route("**/api/auth/**", route => route.fulfill({ status: 401, json: { detail: "Try another password." } }));
}

async function fillEmail(page: Page, signup = false) {
  await page.getByLabel("Email", { exact: true }).fill("user@example.test");
  await page.getByLabel("Password", { exact: true }).fill("password");
  if (signup) {
    await page.getByLabel("Full name").fill("Sample User");
    await page.getByLabel("Repeat password").fill("password");
  }
}

async function submit(page: Page, label: string) {
  const sent = page.waitForRequest(request => request.method() === "POST");
  await button(page, label).click();
  return sent;
}

for (const google of [false, true]) {
  test(`directory ${google ? "Google" : "email"} sends one proof and keeps existing form fields`, async ({ page }) => {
    const requests = await mockWidget(page);
    const config = {
      mode: "email", turnstile, hiddenFields: { csrfmiddlewaretoken: "email-csrf", next: "/overview" },
      google: { url: "/login/google/", fields: { csrfmiddlewaretoken: "google-csrf", next: "/overview" } },
    };
    // Exercise the directory entry with the same login-config JSON that the server renders.
    await page.route("**/login", async route => {
      if (route.request().method() === "POST") return route.fulfill({ status: 204 });
      const index = await route.fetch({ url: new URL("/", route.request().url()).href });
      const login = `<script type="application/json" id="login-config">${JSON.stringify(config)}</script>`;
      return route.fulfill({ response: index, body: (await index.text()).replace("</head>", login + "</head>") });
    });
    await page.route("**/login/google/", route => route.fulfill({ status: 204 }));
    await page.goto("/login");
    await expect(button(page, "Sign in")).toBeDisabled();
    await expect(button(page, "Sign in with Google")).toBeDisabled();
    await expect(page.locator("[data-config]")).toHaveAttribute("data-config", "public-test-site,cloud_auth,false");
    await button(page, "Solve").click();
    await button(page, "Expire").click();
    await expect(button(page, "Sign in")).toBeDisabled();
    await expect(button(page, "Sign in with Google")).toBeDisabled();
    await button(page, "Try again").click();
    await button(page, "Solve").click();
    if (!google) await fillEmail(page);
    const request = await submit(page, google ? "Sign in with Google" : "Sign in");
    expect(new URL(request.url()).pathname).toBe(google ? "/login/google/" : "/login");
    const fields = new URLSearchParams(request.postData()!);
    expect(fields.getAll(responseField)).toEqual(["proof-1"]);
    expect(fields.get("csrfmiddlewaretoken")).toBe(google ? "google-csrf" : "email-csrf");
    expect(fields.get("next")).toBe("/overview");
    expect(requests).toEqual([script]);
  });
}

test.describe("standalone login", () => {
  test.skip(process.env.E2E_HOSTED === "1", "Requires the standalone dashboard");

  for (const signup of [false, true]) {
    test(`${signup ? "signup" : "login"} resets the same widget after a rejected request`, async ({ page }) => {
      const requests = await mockWidget(page);
      await native(page);
      await page.goto(signup ? "/signup" : "/");
      const label = signup ? "Create account" : "Sign in";
      await fillEmail(page, signup);
      await button(page, "Solve").click();
      const first = await submit(page, label);
      expect(new URL(first.url()).pathname).toBe(signup ? "/api/auth/signup" : "/api/auth/login");
      expect(first.postDataJSON().turnstile_token).toBe("proof-0");
      await expect(page.getByText("Try another password.")).toBeVisible();
      await expect(button(page, label)).toBeDisabled();
      await expect(button(page, "Sign in with Google")).toBeDisabled();
      await expect(page.locator("#check-1")).toHaveAttribute("data-resets", "1");
      await button(page, "Solve").click();
      expect((await submit(page, label)).postDataJSON().turnstile_token).toBe("proof-1");
      expect(requests).toEqual([script]);
    });
  }

  test("Google posts the verification response after a script failure and a widget retry", async ({ page }) => {
    const requests = await mockWidget(page, true);
    await native(page);
    await page.goto("/");
    await expect(button(page, "Sign in with Google")).toBeDisabled();
    await button(page, "Try again").click();
    await button(page, "Fail").click();
    await expect(button(page, "Sign in")).toBeDisabled();
    await button(page, "Try again").click();
    await button(page, "Solve").click();
    const request = await submit(page, "Sign in with Google");
    expect(new URL(request.url()).pathname).toBe("/api/auth/google/login");
    expect(new URLSearchParams(request.postData()!).getAll(responseField)).toEqual(["proof-1"]);
    expect(requests).toEqual([script, script]);
  });

  test("without a site key Google stays a link and email sends no verification field", async ({ page }) => {
    const requests = await mockWidget(page);
    await native(page, false);
    await page.goto("/");
    await expect(page.getByRole("link", { name: "Sign in with Google" })).toHaveAttribute("href", "/api/auth/google/login");
    await fillEmail(page);
    expect((await submit(page, "Sign in")).postDataJSON()).toEqual({ email: "user@example.test", password: "password" });
    expect(requests).toEqual([]);
  });

  test("unavailable sign-in settings show a retry instead of the dashboard", async ({ page }) => {
    await page.route("**/api/meta", route => route.fulfill({ status: 503, json: { detail: "Unavailable" } }));
    await page.goto("/");
    await expect(page.getByText("Could not load sign-in settings.")).toBeVisible();
    await expect(page.locator("form, aside")).toHaveCount(0);
    await native(page, false);
    await button(page, "Try again").click();
    await expect(button(page, "Sign in")).toBeEnabled();
  });

  test("the installation token form sends a header and a separate verification response", async ({ page }) => {
    const requests = await mockWidget(page);
    await page.route("**/api/meta", route => route.fulfill({ json: { auth_required: true, auth_mode: "token", turnstile } }));
    await page.route("**/api/auth/token", route => route.fulfill({ status: 401, json: { detail: "Invalid access token." } }));
    await page.goto("/");
    await page.getByLabel("Access token", { exact: true }).fill("test-access");
    await expect(button(page, "Sign in")).toBeDisabled();
    await button(page, "Solve").click();
    const request = await submit(page, "Sign in");
    expect(new URL(request.url()).pathname).toBe("/api/auth/token");
    expect(request.headers()["x-auth-token"]).toBe("test-access");
    expect(request.postDataJSON()).toEqual({ turnstile_token: "proof-0" });
    await expect(page.getByText("Invalid access token.")).toBeVisible();
    await expect(button(page, "Sign in")).toBeDisabled();
    await expect(page.locator("#check-1")).toHaveAttribute("data-resets", "1");
    expect(requests).toEqual([script]);
  });

  test("without a site key the installation token still uses the brands request", async ({ page }) => {
    const requests = await mockWidget(page);
    await page.route("**/api/meta", route => route.fulfill({ json: { auth_required: true, auth_mode: "token" } }));
    await page.route("**/api/brands", route => route.fulfill({ status: 401 }));
    await page.goto("/");
    await page.getByLabel("Access token", { exact: true }).fill("test-access");
    await button(page, "Sign in").click();
    await expect(page.getByText("That access token was not accepted")).toBeVisible();
    expect(requests).toEqual([]);
  });
});
