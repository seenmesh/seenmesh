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
  return accountId ? "seenmesh-app/dashboard/accounts/" + accountId : "seenmesh-app";
}

export function startWorkspaceLogin() {
  const next = location.pathname + location.search + location.hash;
  location.replace(next === "/" ? "/login" : "/login?" + new URLSearchParams({ next }));
}
