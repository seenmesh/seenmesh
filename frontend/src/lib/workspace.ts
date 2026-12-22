export const cloudPage = document.getElementById("cloud-page");
export const hostedDashboard = !!cloudPage || import.meta.env.VITE_SEENMESH_EDITION === "cloud";

// Pin this document's API requests to the account it actually rendered.
export let organizationId = cloudPage?.dataset.org || undefined;
export function setWorkspaceAccount(accountId: string) {
  organizationId = accountId;
}

export function workspaceToken(accountId: string) {
  return "seenmesh-cloud-session:" + accountId;
}

export function accountStoreKey(accountId?: string) {
  // Retain the preferences and drafts saved before the hosted URL change.
  const suffix = accountId ? "/dashboard/accounts/" + accountId : "";
  const key = "seenmesh-app" + suffix;
  const legacy = "growos-app" + suffix;
  try {
    const previous = localStorage.getItem(legacy);
    if (previous !== null) {
      if (localStorage.getItem(key) === null) localStorage.setItem(key, previous);
      localStorage.removeItem(legacy);
    }
  } catch { /* Storage can be disabled or full. */ }
  return key;
}

export function startWorkspaceLogin() {
  const next = location.pathname + location.search + location.hash;
  location.replace(next === "/" ? "/login" : "/login?" + new URLSearchParams({ next }));
}
