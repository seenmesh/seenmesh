import React from "react";
import { createPortal } from "react-dom";
import { setDisplayTimeZone } from "./lib/time";
import { RegistrationCard, TimeZoneCard } from "./pages/Profile";
import { NotificationsPage } from "./pages/Notifications";
import ReactDOM from "react-dom/client";
import { trackPage } from "./lib/analytics";
import { BrowserRouter, useLocation } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useAppStore, type CurrentUser } from "./store/app";
import { HoverTooltip } from "./components/ui/hover-tooltip";
import { accountStoreKey, cloudPage, hostedDashboard, setWorkspaceAccount, startWorkspaceLogin, workspaceToken } from "./lib/workspace";
import { AppShell } from "./components/layout/AppShell";
import App from "./App";
import "./index.css";

function PersonalPage() {
  const theme = useAppStore(s => s.theme);
  React.useLayoutEffect(() => { document.documentElement.classList.toggle("dark", theme === "dark"); }, [theme]);
  if (location.pathname === "/notifications") {
    return <AppShell entry><NotificationsPage /></AppShell>;
  }
  const registration = cloudPage?.querySelector<HTMLElement>("#registration");
  const details = registration?.dataset;
  return <AppShell entry>
    <div ref={node => { if (node && cloudPage) node.appendChild(cloudPage); }} />
    {registration && details && createPortal(<><RegistrationCard me={{ name: details.name || null,
      email: details.email || "", created_at: details.created || "", last_login_at: details.login || null,
      is_active: true }} />
      <TimeZoneCard saved={cloudPage?.dataset.timezone || null} csrf={details.csrf} />
    </>, registration)}
  </AppShell>;
}

function PageTracking() {
  const { pathname } = useLocation();
  React.useEffect(() => { trackPage(pathname); }, [pathname]);
  return null;
}

function SessionApp() {
  const token = useAppStore(s => s.token);
  const client = React.useMemo(() => new QueryClient({
    defaultOptions: { queries: { retry: 1, staleTime: 10_000, refetchOnWindowFocus: false } },
  }), [token]);
  return <QueryClientProvider client={client}><BrowserRouter><PageTracking />{cloudPage ? <PersonalPage /> : <App />}<HoverTooltip /></BrowserRouter></QueryClientProvider>;
}

async function start() {
  // Older hosted templates use the dashboard entry on sign-in pages.
  if (document.getElementById("login-config")) {
    await import("./login");
    return;
  }
  if (hostedDashboard && !cloudPage) {
    // Browsers carry old sign-in fragments across bookmark redirects.
    if (location.hash.startsWith("#gauth")) history.replaceState(null, "", location.pathname + location.search);
    const response = await fetch("/api/auth/cloud/context", { cache: "no-store" });
    if (response.status === 401) return startWorkspaceLogin();
    if (!response.ok) throw new Error("Workspace access unavailable");
    const { account_id: accountId, user }: { account_id: string; user: CurrentUser } = await response.json();
    setWorkspaceAccount(accountId);
    useAppStore.persist.setOptions({ name: accountStoreKey(accountId) });
    await useAppStore.persist.rehydrate();
    const marker = workspaceToken(accountId);
    const store = useAppStore.getState();
    if (store.token !== marker || store.user?.id !== user.id) store.setToken(marker);
    store.setUser(user);
  }
  if (cloudPage) {
    setDisplayTimeZone(cloudPage.dataset.timezone);
    cloudPage.remove();
  } else {
    setDisplayTimeZone(useAppStore.getState().user?.timezone);
    useAppStore.subscribe((state, prev) => {
      if (state.user?.timezone !== prev.user?.timezone) setDisplayTimeZone(state.user?.timezone);
    });
  }
  ReactDOM.createRoot(document.getElementById("root")!).render(
    <React.StrictMode><SessionApp /></React.StrictMode>,
  );
}

start().catch(() => {
  const link = document.createElement("a");
  link.href = "/";
  link.textContent = "Could not open this page. Try again.";
  document.getElementById("root")!.replaceChildren(link);
});
