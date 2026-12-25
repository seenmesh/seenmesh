import * as Popover from "@radix-ui/react-popover";
import { ProviderLabel } from "@/components/ProviderLabel";
import { BugPlay, CircleHelp, Ellipsis, RefreshCw, Trash2 } from "lucide-react";
import { analytics, searchConsole, bing as bingProvider, websiteProviders } from "@/lib/websiteProviders";
import { useEffect } from "react";
import { integrationPaths } from "@/lib/integrationPaths";
import { Link, Navigate, useLocation, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Connection } from "@/lib/api";
import { ErrorBox, Loading, PageHeader } from "@/components/ui/misc";
import { Button } from "@/components/ui/button";
import { hostedDashboard } from "@/lib/workspace";
import { AiModels } from "@/components/LlmSettings";
import { useProviderStatusAccess } from "@/components/layout/AccountSwitcher";
import { useAppStore } from "@/store/app";
import { DataProviderStatus } from "./Providers";

interface TestResult { ok: boolean; message: string }
interface OAuthStatus { configured: boolean; redirect_uri: string }
type WebsiteProvider = typeof websiteProviders[number];
const services = [
  { provider: searchConsole, description: "Search queries, clicks and rankings on Google" },
  { provider: analytics, description: "Website traffic and conversions" },
  { provider: bingProvider, description: "Search queries, clicks and rankings on Bing" },
];
const analyticsApis = [
  { label: "Analytics Admin API", service: "analyticsadmin.googleapis.com" },
  { label: "Analytics Data API", service: "analyticsdata.googleapis.com" },
];

const oauthChannel = "seenmesh-website-connections";
const returnFlowKey = "seenmesh-oauth-return";
const pendingFlowKey = (flow: string) => `seenmesh-oauth-pending-${flow}`;

const systemTabs = [
  { id: "providers", label: "Data providers", Panel: DataProviderStatus },
  { id: "models", label: "AI models", Panel: AiModels },
] as const;

export function IntegrationsPage({ tab }: { tab?: string }) {
  const { pathname, search, hash } = useLocation();
  const params = new URLSearchParams(search);
  const user = useAppStore(s => s.user);
  const { allowed, isLoading } = useProviderStatusAccess();
  const selected = tab ?? params.get("tab");
  const system = ["settings", "models", "providers"].includes(selected ?? "");
  if (system && isLoading) return <Loading />;
  const active = system && allowed && !hostedDashboard
    ? systemTabs.find(item => item.id === selected) ?? systemTabs[0] : null;
  if (!active && user && user.role !== "admin") return <Navigate to="/" replace />;
  const target = integrationPaths[active?.id ?? "accounts"];
  if (pathname !== target || params.has("tab")) {
    params.delete("tab");
    return <Navigate replace to={{ pathname: target, search: params.toString(), hash }} />;
  }
  if (!active) return <>
    <PageHeader title="Integrations" />
    <h2 className="mb-3 text-base font-semibold">Website data sources</h2>
    <WebsiteDataSources />
  </>;
  return <>
    <PageHeader title="System settings" />
    <nav aria-label="System settings" className="mb-5 flex flex-wrap gap-x-5 gap-y-2 border-b text-sm font-medium">
      {systemTabs.map(item => <Link key={item.id} to={integrationPaths[item.id]}
        aria-current={item === active ? "page" : undefined}
        className={`border-b-2 pb-2 ${item === active ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground"}`}>
        {item.label}
      </Link>)}
    </nav>
    <p className="mb-4 text-sm text-muted-foreground">Changes apply to all accounts on this installation.</p>
    <active.Panel />
  </>;
}

function WebsiteDataSources() {
  const qc = useQueryClient();
  const { data: connections, error: connectionsError, isLoading: loadingConnections } = useQuery({ queryKey: ["connections"], queryFn: () => api.get<Connection[]>("/integrations/connections") });
  const refresh = () => Promise.all(["connections", "analyst-options", "property-bindings", "brands", "domains", "job-catalog", "overview"].map(key => qc.invalidateQueries({ queryKey: [key] })));
  const del = useMutation({ mutationFn: (id: string) => api.delete(`/integrations/connections/${id}`), onSuccess: refresh });
  const google = useQuery({ queryKey: ["google-status"], queryFn: () => api.get<OAuthStatus>("/integrations/google/status") });
  const bing = useQuery({ queryKey: ["bing-status"], queryFn: () => api.get<OAuthStatus>("/integrations/bing/status") });
  const [params, setParams] = useSearchParams();
  useEffect(() => {
    const channel = new BroadcastChannel(oauthChannel);
    const flow = sessionStorage.getItem(returnFlowKey);
    channel.onmessage = ({ data }) => {
      if (data?.type === "received" && flow && data.flow === flow) {
        sessionStorage.removeItem(returnFlowKey);
        window.close();
      } else if (data?.type === "connected" && sessionStorage.getItem(pendingFlowKey(data.flow))) {
        sessionStorage.removeItem(pendingFlowKey(data.flow));
        qc.invalidateQueries({ queryKey: ["connections"] });
        qc.invalidateQueries({ queryKey: ["property-bindings"] });
        qc.invalidateQueries({ queryKey: ["brands"] });
        channel.postMessage({ type: "received", flow: data.flow });
        setParams(data.result, { replace: true });
        window.focus();
      }
    };
    if (flow && params.has("connected")) {
      const result = { connected: params.get("connected") };
      channel.postMessage({ type: "connected", flow, result });
    }
    return () => channel.close();
  }, [qc, params, setParams]);
  if (connectionsError) return <ErrorBox error={connectionsError} />;
  if (loadingConnections) return <Loading />;
  const connected = websiteProviders.find(provider => provider.key === params.get("connected"));
  return <div className="w-full space-y-4">
    <ErrorBox error={del.error} />
    {connected && <p role="status" className="text-sm text-emerald-700 dark:text-emerald-400">Connected {connected.name}.</p>}
    {params.get("error") && <p role="alert" className="text-sm text-destructive">Connection canceled. Choose New Connect to try again.</p>}
    <p className="text-sm text-muted-foreground">Connect an account, then choose a property or site in each <Link to="/" className="font-medium text-primary">brand’s settings</Link>.</p>
    <div className="divide-y rounded-lg border bg-card">
      {services.map(({ provider, description }) => {
        const { key, name } = provider;
        const isGoogle = key !== bingProvider.key;
        const { data: status, error } = isGoogle ? google : bing;
        const saved = (connections ?? []).filter(c => c.provider_key === key);
        return <section key={key} id={key} aria-labelledby={`${key}-title`} className="px-3 py-4 sm:px-5">
          <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-1">
            <div className="flex min-w-0 items-center gap-1">
              <h2 id={`${key}-title`} className="min-w-0 text-[13px] font-semibold sm:text-sm sm:[&_img]:h-5 sm:[&_img]:w-5 sm:[&>span]:gap-2.5">
                <ProviderLabel id={key} name={name} fullName />
              </h2>
              {!hostedDashboard && <SetupHelp provider={provider} status={status} />}
            </div>
            <p className="col-span-2 pl-[1.375rem] text-xs text-muted-foreground sm:col-span-1 sm:col-start-1 sm:row-start-2 sm:pl-[1.875rem]">
              {error ? "Couldn’t load connection settings. Refresh to try again."
                : status?.configured === false ? (hostedDashboard ? "Connection unavailable. Contact support." : "Setup required. Open the help icon for instructions.")
                : description}
            </p>
            <OAuthButton endpoint={isGoogle ? `/integrations/google/connect?provider_key=${key}` : "/integrations/bing/connect"}
              disabled={!status?.configured} />
          </div>
          {saved.length > 0 && <ul aria-label={`${name} connections`} className="mt-3 divide-y rounded-md bg-muted/50 px-3 sm:ml-[1.875rem]">
            {saved.map(conn => <ConnectionRow key={conn.id} conn={conn} provider={provider}
              onRemove={() => del.mutate(conn.id)} />)}
          </ul>}
        </section>;
      })}
    </div>
  </div>;
}

function SetupHelp({ provider, status }: { provider: WebsiteProvider; status?: OAuthStatus }) {
  const { name, key } = provider;
  const isGoogle = key !== bingProvider.key;
  const googleApis = key === searchConsole.key ? [{ label: "Search Console API", service: "searchconsole.googleapis.com" }] : analyticsApis;
  return <Popover.Root>
    <Popover.Trigger asChild>
      <Button type="button" size="icon" variant="ghost" className="h-6 w-6 shrink-0 text-muted-foreground" aria-label={`${name} setup steps`}>
        <CircleHelp aria-hidden="true" className="h-4 w-4" />
      </Button>
    </Popover.Trigger>
    <Popover.Portal>
      <Popover.Content aria-label={`${name} setup steps`} align="start" sideOffset={6} collisionPadding={8}
        className="z-50 w-80 max-w-[calc(100vw-1rem)] max-h-[var(--radix-popover-content-available-height)] overflow-y-auto rounded-md border bg-white p-3 text-xs text-muted-foreground dark:bg-slate-900 shadow-lg">
        <ol className="list-decimal space-y-1 pl-5">
          {isGoogle ? <>
            <li>In your Google Cloud project, enable {googleApis.map(({ label, service }, i) => <span key={service}>
              {i > 0 && (i === googleApis.length - 1 ? " and " : ", ")}<a className="text-primary" target="_blank" rel="noreferrer"
                href={`https://console.cloud.google.com/apis/library/${service}`}>{label}</a></span>)}.</li>
            <li>Configure the OAuth consent screen. If the app is in testing, add your Google account as a test user.</li>
            <li>Open <a className="text-primary" target="_blank" rel="noreferrer" href="https://console.cloud.google.com/auth/clients">OAuth clients</a> and register the integration callback on your web application client{status?.redirect_uri && <> at <code className="break-all">{status.redirect_uri}</code></>}.</li>
            {status && !status.configured && <li>Set <code>GOOGLE_OAUTH_CLIENT_ID</code> and <code>GOOGLE_OAUTH_CLIENT_SECRET</code> in the deployment environment and restart the services with the new settings.</li>}
            <li>Connect or reconnect your Google account and grant read access to {name}.</li>
          </> : <>
            <li>Sign in to <a className="text-primary" target="_blank" rel="noreferrer" href="https://www.bing.com/webmasters/">Bing Webmaster Tools</a> with an account that has access to your verified site.</li>
            <li>Open <strong>Settings → API Access → OAuth Client</strong> and register the integration callback{status?.redirect_uri && <> at <code className="break-all">{status.redirect_uri}</code></>}.</li>
            {status && !status.configured && <li>Set <code>BING_OAUTH_CLIENT_ID</code> and <code>BING_OAUTH_CLIENT_SECRET</code> in the deployment environment and restart the services with the new settings.</li>}
            <li>Connect or reconnect your Bing account and grant read access to your sites.</li>
          </>}
        </ol>
      </Popover.Content>
    </Popover.Portal>
  </Popover.Root>;
}

function shortenLoginId(id: string) {
  const visible = Math.min(5, Math.floor((id.length - 1) / 2));
  return visible ? `${id.slice(0, visible)}...${id.slice(-visible)}` : "...";
}

function ConnectionRow({ conn, provider, onRemove }: {
  conn: Connection; provider: WebsiteProvider; onRemove: () => void;
}) {
  const qc = useQueryClient();
  const test = useMutation({
    mutationFn: () => api.post<TestResult>(`/integrations/connections/${conn.id}/check`),
    onSuccess: () => {
      for (const key of ["connections", "property-bindings", "brands"]) qc.invalidateQueries({ queryKey: [key] });
    },
  });
  const method = conn.config.auth_mode === "oauth" ? "OAuth" : provider.key === "bing_webmaster" ? "API key" : "Service Account";
  const status = !conn.is_enabled || conn.status === "disabled" ? "Disabled" : conn.status === "healthy" ? "Connected"
    : conn.status === "unverified" ? "Not tested" : "Needs attention";
  const login = conn.provider_account_id ? shortenLoginId(conn.provider_account_id) : null;
  const actions = `Actions for ${provider.name} ${login || conn.id.slice(0, 8)}`;
  return <li className="flex flex-wrap items-center gap-x-2 py-1.5 text-xs">
    <div className="min-w-0 flex-1">
      {login ? <span tabIndex={0} data-tooltip={conn.provider_account_id ?? undefined} className="font-medium">{login}</span>
        : <span>{method === "OAuth" ? "Reconnect to identify login" : "Login ID unavailable"}</span>}
      <span className="block text-muted-foreground sm:ml-2 sm:inline">{method}</span>
    </div>
    <span className="flex items-center gap-1.5">
      <span className={`h-1.5 w-1.5 rounded-full ${status === "Connected" ? "bg-emerald-500" : status === "Needs attention" ? "bg-amber-500" : "bg-muted-foreground"}`} />
      {status}
    </span>
    <Popover.Root>
      <Popover.Trigger asChild>
        <Button size="icon" variant="ghost" className="h-8 w-8" aria-label={actions} data-tooltip="Account actions">
          <Ellipsis className="h-4 w-4" />
        </Button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content align="end" sideOffset={4} collisionPadding={8} aria-label={actions}
          className="z-50 w-44 rounded-md border bg-card p-1 shadow-md">
          <Popover.Close asChild>
            <Button size="sm" variant="ghost" className="w-full justify-start" onClick={() => test.mutate()} disabled={test.isPending}>
              <BugPlay className="h-4 w-4" />Test connection
            </Button>
          </Popover.Close>
          {method === "OAuth" && <OAuthButton reconnect
            endpoint={`/integrations/connections/${conn.id}/${provider.key === bingProvider.key ? "bing" : "google"}/oauth/start`} />}
          <Popover.Close asChild>
            <Button size="sm" variant="ghost" className="w-full justify-start text-destructive"
              onClick={() => { if (window.confirm(`Remove this ${provider.name} connection? This will clear its selections in brand settings.`)) onRemove(); }}>
              <Trash2 className="h-4 w-4" />Remove
            </Button>
          </Popover.Close>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
    {test.isPending && <span role="status" className="w-full text-muted-foreground">Testing connection…</span>}
    {test.data && <span role="status" className={`w-full ${test.data.ok ? "text-muted-foreground" : "text-destructive"}`}>{test.data.message}</span>}
    <ErrorBox error={test.error} />
  </li>;
}

function OAuthButton({ endpoint, disabled, reconnect }: {
  endpoint: string; disabled?: boolean; reconnect?: boolean;
}) {
  const start = useMutation({ mutationFn: async (tab: Window | null) => {
    if (!tab) throw new Error("Allow pop-ups for this site to open authorization.");
    try {
      const { auth_url } = await api.get<{ auth_url: string }>(endpoint);
      const flow = Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
      tab.sessionStorage.setItem(returnFlowKey, flow);
      sessionStorage.setItem(pendingFlowKey(flow), "1");
      tab.location.replace(auth_url);
    } catch (error) {
      tab.close();
      throw error;
    }
  } });
  const label = reconnect ? "Reconnect" : "New Connect";
  return <>
    <Button size="sm" variant={reconnect ? "ghost" : "outline"} className={reconnect ? "w-full justify-start" : "col-start-2 row-start-1 px-2 sm:row-span-2 sm:min-w-20"}
      data-tooltip={`${label} (opens in a new tab)`} disabled={disabled || start.isPending} onClick={() => {
        const tab = window.open("about:blank", "_blank");
        if (tab) tab.opener = null;
        start.mutate(tab);
      }}>{reconnect && <RefreshCw className="h-4 w-4" />}{label}</Button>
    {start.error && <p role="alert" className="col-span-2 mt-2 text-xs text-destructive">{start.error.message}</p>}
  </>;
}
