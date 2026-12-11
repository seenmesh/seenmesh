export const cloudPage = document.getElementById("cloud-page");
export const hostedDashboard = !!cloudPage || import.meta.env.VITE_GROWOS_EDITION === "cloud";

// Pin this document's API requests to the account it actually rendered.
export let organizationId = cloudPage?.dataset.org || undefined;
export function setWorkspaceAccount(accountId: string) {
  organizationId = accountId;
}

export function workspaceToken(accountId: string) {
  return "growos-cloud-session:" + accountId;
}

export function accountStoreKey(accountId?: string) {
  // Retain the preferences and drafts saved before the hosted URL change.
  return accountId ? "growos-app/dashboard/accounts/" + accountId : "growos-app";
}

export function startWorkspaceLogin() {
  const next = location.pathname + location.search + location.hash;
  location.replace(next === "/" ? "/login" : "/login?" + new URLSearchParams({ next }));
}
