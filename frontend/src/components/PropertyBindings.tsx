import { integrationPaths } from "@/lib/integrationPaths";
import { useEffect } from "react";
import { Link, useLocation } from "react-router-dom";
import { useAppStore } from "@/store/app";
import { useBrands } from "@/hooks/useBrand";
import { Card, CardHeader, CardTitle, CardContent } from "@/components/ui/card";
import { ProviderLabel } from "@/components/ProviderLabel";
import { analytics, bing, connectionLabel, searchConsole } from "@/lib/websiteProviders";
import PropertySelect from "react-select";
import { RefreshCw } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Domain } from "@/lib/api";
import { ErrorBox, InfoHint } from "@/components/ui/misc";
import { Button } from "@/components/ui/button";

interface PropertyOption { account_id?: string | null; connection_id: string; connection_name: string; value: string; label: string; detail: string }
interface ProviderOptions { needs_refresh?: boolean; connected: boolean; error: string | null; options: PropertyOption[] }
export interface Bindings {
  domains: { brand_name: string; gsc_connection_id: string | null; ga4_connection_id: string | null; id: string; hostname: string; base_url: string; bing_connection_id: string | null; gsc_property: string | null; ga4_property: string | null; bing_site_url: string | null }[];
  providers: Record<string, ProviderOptions>;
}

/** The domain column each provider's choice is stored in, and what to call it in the UI. */
const COLUMNS = [
  { ...analytics, connectionField: "ga4_connection_id", field: "ga4_property", heading: "Analytics property",
    hint: "The GA4 property this website's sessions, engagement and conversions come from." },
  { ...searchConsole, connectionField: "gsc_connection_id", field: "gsc_property", heading: "Search Console property",
    hint: "The verified site this website's clicks, impressions and positions come from. A domain property (sc-domain:) covers every subdomain and protocol; a URL prefix covers only what it spells out." },
  { ...bing, connectionField: "bing_connection_id", field: "bing_site_url", heading: "Bing site",
    hint: "Choose a verified site from a connected Bing account." },
] as const;

function optionKey(option: PropertyOption) {
  return JSON.stringify([option.connection_id, option.value]);
}

function bingDomain(site: string) {
  try {
    return new URL(site.includes("://") ? site : `https://${site}`).hostname;
  } catch {
    return site;
  }
}

export function PropertyBindingsCard({ pid, domain }: { pid: string; domain?: Domain }) {
  const user = useAppStore(s => s.user);
  const canAssign = !user || user.role === "admin";
  const { hash } = useLocation();
  const { data: brands } = useBrands();
  const sources = brands?.find(b => b.id === pid)?.website_sources;
  useEffect(() => {
    if (hash === "#website-sources") document.getElementById("website-sources")?.scrollIntoView({ block: "start" });
  }, [hash, pid]);
  const qc = useQueryClient();
  const { data, isLoading, error } = useQuery({
    queryKey: ["property-bindings", domain?.id],
    queryFn: () => api.get<Bindings>(`/integrations/property-bindings?domain_id=${domain!.id}`),
    enabled: canAssign && !!domain?.is_active, refetchOnWindowFocus: false,
  });
  const refresh = useMutation({
    mutationFn: () => api.post<{ errors: string[] }>("/integrations/property-bindings/refresh"),
    onSuccess: () => Promise.all(["property-bindings", "brands", "connections"].map(key => qc.invalidateQueries({ queryKey: [key] }))),
  });
  const bind = useMutation({
    mutationFn: ({ field, value, connection_id }: { field: string; value: string; connection_id?: string }) =>
      api.patch(`/integrations/property-bindings/${domain!.id}`, { field, value: value || null, connection_id: connection_id ?? null }),
    onSuccess: () => Promise.all([["property-bindings", domain?.id], ["domains", pid], ["brands"], ["job-catalog", pid], ["overview", pid]]
      .map(queryKey => qc.invalidateQueries({ queryKey }))),
  });
  const d = data?.domains.find(row => row.id === domain?.id);
  return <Card id="website-sources" className="scroll-mt-4">
    <CardHeader>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <CardTitle>Website data sources</CardTitle>
        {canAssign && domain?.is_active && <Button size="sm" variant="outline" aria-label="Reload properties"
          data-tooltip="Reload properties from connected accounts" onClick={() => refresh.mutate()}
          disabled={refresh.isPending || bind.isPending}>
          <RefreshCw className={`h-3.5 w-3.5 ${refresh.isPending ? "animate-spin" : ""}`} /> Reload properties
        </Button>}
      </div>
    </CardHeader>
    <CardContent className="space-y-4 text-sm">
      {!domain?.is_active ? <p className="text-muted-foreground">Save an active website URL first.</p>
        : !canAssign ? <>
          {COLUMNS.map(c => <div key={c.key} className="flex flex-wrap items-center justify-between gap-2">
            <ProviderLabel id={c.key} name={c.name} />
            <span className="break-all text-xs text-muted-foreground">{domain[c.field] || "Not set"}</span>
          </div>)}
          <p className="text-muted-foreground">Ask an account administrator to change these selections.</p>
        </> : <>
          <p className="text-muted-foreground">Choose sources for <strong className="break-all font-medium text-foreground">{domain.hostname}</strong>. Manage logins in <Link to={integrationPaths.accounts} className="text-primary underline">Account settings → Website data sources</Link>.</p>
          {isLoading && <p role="status">Loading website properties…</p>}
          <ErrorBox error={error || refresh.error || bind.error} />
          {refresh.data?.errors.map(message => <p key={message} role="alert" className="break-words text-destructive">{message}</p>)}
          {d && data && COLUMNS.map(c => {
            const p = data.providers[c.key];
            const current = d[c.field] || "";
            // A property that was bound and has since become inaccessible (access revoked, property deleted)
            // is kept as an option: dropping it would silently rewrite the binding to "not set" on save.
            const connectionId = d[c.connectionField];
            const isAnalytics = c.field === "ga4_property";
            const options = p?.options ?? [];
            const propertyCounts = new Map<string, number>();
            if (isAnalytics) {
              for (const o of options) propertyCounts.set(o.value, (propertyCounts.get(o.value) ?? 0) + 1);
            }
            const choices = options.map(o => {
              const suffix = ` (${o.value})`;
              const label = isAnalytics && o.label.endsWith(suffix) ? o.label.slice(0, -suffix.length)
                : c.key === bing.key ? bingDomain(o.value) : o.label;
              const account = isAnalytics ? o.account_id || "—" : o.connection_id.slice(0, 8);
              const name = (propertyCounts.get(o.value) ?? 0) > 1 ? `${label} · ${connectionLabel(c, o.connection_name, o.connection_id)}` : label;
              return { value: optionKey(o), label: name, ids: isAnalytics ? `${account} / ${o.value}` : account, property: o };
            });
            const empty = { value: "", label: !p?.connected ? "Not connected" : "Not set", ids: "", property: undefined };
            const selection = current ? JSON.stringify([connectionId, current]) : "";
            const selected = choices.find(o => o.value === selection);
            const saved = { value: selection, label: isAnalytics ? "Saved property" : c.key === bing.key ? bingDomain(current) : current.replace(/^sc-domain:/, ""), ids: isAnalytics ? current : connectionId?.slice(0, 8) ?? "", property: undefined };
            const menuOptions = current && !selected ? [empty, saved, ...choices] : [empty, ...choices];
            return <div key={c.key} className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-1.5">
                <label htmlFor={c.field} className="font-medium"><ProviderLabel id={c.key} name={c.name} fullName /></label>
                <InfoHint label={`${c.heading} explanation`} hover>{c.hint}</InfoHint>
                {c.key === bing.key && <span className="text-xs text-muted-foreground">Optional</span>}
              </div>
              {!p?.connected && !current
                ? <Link className="inline-flex items-center text-primary hover:underline" to={`${integrationPaths.accounts}#${c.key}`}>Connect {c.shortName} →</Link>
                : <>
                  <PropertySelect<(typeof menuOptions)[number]> unstyled inputId={c.field} className="min-w-0"
                    aria-label={`${c.heading} for ${d.hostname}`} isDisabled={bind.isPending || refresh.isPending}
                    value={selected ?? (current ? saved : empty)} menuPlacement="auto" menuPosition="fixed" menuPortalTarget={document.body}
                    options={menuOptions}
                    formatOptionLabel={o => <div className="flex items-center justify-between gap-3">
                      <span className="min-w-0 truncate" data-tooltip={o.property?.connection_name}>{o.label}</span>
                      {o.ids && <span className="min-w-0 truncate text-right text-xs tabular-nums text-muted-foreground" data-tooltip={o.ids}>{o.ids}</span>}
                    </div>}
                    getOptionLabel={o => [o.label, o.ids].filter(Boolean).join(" ")}
                    onChange={o => {
                      if (!o || o.value === selection) return;
                      bind.mutate({ field: c.field, value: o.property?.value ?? "", connection_id: o.property?.connection_id });
                    }}
                    styles={{ menuPortal: base => ({ ...base, zIndex: 50 }) }}
                    classNames={{
                      control: ({ isFocused }) => `min-h-9 rounded-md border border-input bg-background px-2 ${isFocused ? "ring-2 ring-ring" : ""}`,
                      valueContainer: () => "min-w-0", dropdownIndicator: () => "text-muted-foreground",
                      menu: () => "my-1 rounded-md border bg-background p-1 text-sm shadow-md",
                      option: ({ isFocused, isSelected }) => `rounded px-2 py-1.5 ${isFocused ? "bg-accent" : ""} ${isSelected ? "font-medium" : ""}`,
                    }}
                  />
                  {current && (!selected || sources?.[c.key] === "check")
                    ? <p className="text-xs text-amber-700 dark:text-amber-400">Check that this selection matches the website and reload properties to verify access.</p>
                    : p?.needs_refresh && <p className="text-xs text-muted-foreground">Reload properties to see the latest choices.</p>}
                  {p?.connected && !choices.length && !p.needs_refresh && <p className="text-xs text-muted-foreground">No available properties. Check the connected account’s access.</p>}
                </>}
            </div>;
          })}
          {bind.isSuccess && <p role="status" className="text-xs text-primary">Selection saved</p>}
        </>}
    </CardContent>
  </Card>;
}
