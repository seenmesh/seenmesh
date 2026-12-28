import { MarketingProfileCard } from "@/components/marketing/Profile";
import { LocaleSelect } from "@/components/LocaleSelect";
import { useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Brand } from "@/lib/api";
import { confirmBrandDeletion, deletionNotice, useDomains, useBrand, useBrandId, useBrandPath, useDeleteBrand } from "@/hooks/useBrand";
import { useActiveTab } from "@/hooks/useTabRoute";
import { SETTINGS_TABS } from "@/lib/nav";
import { ErrorBox, Loading, PageHeader } from "@/components/ui/misc";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input, Textarea } from "@/components/ui/input";
import { PropertyBindingsCard } from "@/components/PropertyBindings";
import { RevenueModelCard } from "@/components/RevenueModel";
import { BrandMonitoringCard } from "@/components/BrandMonitoring";
import { BrandLogoEditor } from "@/components/BrandLogo";

export function SettingsPage() {
  const pid = useBrandId();
  const qc = useQueryClient();
  const { data: brand, isLoading } = useBrand();
  const { data: domains, error: domainsError } = useDomains();
  const primary = domains?.find(d => d.role === "primary");
  const [form, setForm] = useState<Partial<Brand> & { aliases?: string; website?: string } | null>(null);
  const f = form ?? { ...brand, website: primary?.base_url ?? "", aliases: brand?.brand_aliases.join(", ") };
  const save = useMutation({ mutationFn: () => api.patch<Brand>(`/brands/${pid}`, { website_url: f.website && f.website !== primary?.base_url ? f.website : undefined, name: f.brand_name, brand_name: f.brand_name, description: f.description, default_country: f.default_country, default_language: f.default_language, brand_aliases: (f.aliases ?? "").split(",").map((s) => s.trim()).filter(Boolean) }), onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["domains", pid] }); setForm(null); qc.invalidateQueries({ queryKey: ["brand-rss", pid] }); qc.invalidateQueries({ queryKey: ["brand", pid] }); qc.invalidateQueries({ queryKey: ["brands"] }); } });
  const navigate = useNavigate();
  const delBrand = useDeleteBrand(deleted => navigate("/", { replace: true, state: { deletedBrandId: deleted.id } }));
  const tab = useActiveTab(SETTINGS_TABS.map(t => t.id), "brand");
  const { hash } = useLocation();
  const path = useBrandPath();
  // Links saved before Settings had sub-pages pointed at a card on one long page.
  const moved = { "#website-sources": "data-sources", "#marketing-profile": "marketing-profile" }[hash];
  if (moved) return <Navigate replace to={path("/settings/" + moved)} />;
  if (domainsError) return <ErrorBox error={domainsError} />;
  if (isLoading || !brand || !domains) return <Loading />;
  return (
    <div>
      <PageHeader title={tab === "brand" ? "Settings" : SETTINGS_TABS.find(t => t.id === tab)!.label} />
      <div className={tab === "marketing-profile" ? "max-w-3xl" : "grid items-start gap-8 lg:grid-cols-2"}>
        {tab === "brand" && <>
          <Card><CardHeader><CardTitle>Brand</CardTitle></CardHeader><CardContent className="space-y-5">
            <Field label="Logo"><BrandLogoEditor brand={brand} /></Field>
            <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
              <Field label="Name"><Input required value={f.brand_name ?? ""} onChange={(e) => setForm({ ...f, brand_name: e.target.value })} /></Field>
              <Field label="Website URL"><Input type="url" required={!!primary} placeholder="https://example.com" value={f.website ?? ""} onChange={e => setForm({ ...f, website: e.target.value })} /></Field>
              <Field label="Aliases" help="Separate alternate names or spellings with commas."><Input value={f.aliases ?? ""} onChange={(e) => setForm({ ...f, aliases: e.target.value })} /></Field>
              <Field label="Description" help="Used by the AI analyst."><Textarea rows={3} value={f.description ?? ""} onChange={(e) => setForm({ ...f, description: e.target.value })} /></Field>
              <div className="grid grid-cols-2 gap-3"><LocaleSelect kind="country" value={f.default_country} onChange={value => setForm({ ...f, default_country: value })} /><LocaleSelect kind="language" value={f.default_language} onChange={value => setForm({ ...f, default_language: value })} /></div>
              <ErrorBox error={save.error} /><Button type="submit" disabled={save.isPending}>Save</Button>
            </form>
          </CardContent></Card>
          <Card>
            <CardHeader><CardTitle>Danger zone</CardTitle></CardHeader>
            <CardContent className="space-y-3">
              <p className="text-sm text-muted-foreground">{deletionNotice}</p>
              {delBrand.error && <div role="alert"><ErrorBox error={delBrand.error} /></div>}
              <Button variant="destructive" disabled={delBrand.isPending} onClick={() => {
                if (window.confirm(confirmBrandDeletion([brand]))) delBrand.mutate(brand);
              }}>{delBrand.isPending ? "Deleting…" : "Delete brand"}</Button>
            </CardContent>
          </Card>
        </>}
        {tab === "marketing-profile" && <MarketingProfileCard key={"profile-" + pid} pid={pid} />}
        {tab === "data-sources" && <>
          <PropertyBindingsCard key={primary?.id ?? pid} pid={pid} domain={primary} />
          <BrandMonitoringCard key={`rss-${pid}`} pid={pid} />
        </>}
        {tab === "revenue" && <RevenueModelCard pid={pid} />}
        {tab === "usage" && <UsageBudgetCard pid={pid} settings={brand.settings as Record<string, any>} />}
      </div>
    </div>
  );
}

interface Usage { tokens_this_month: number; budget: number; budget_used_pct: number | null; by_provider: { provider_key: string; tokens: number; calls: number }[]; by_operation: { operation: string; tokens: number }[]; monthly_tokens: { month: string; tokens: number }[] }

function UsageBudgetCard({ pid, settings }: { pid: string; settings: Record<string, any> }) {
  const qc = useQueryClient();
  const { data, error } = useQuery({ queryKey: ["usage", pid], queryFn: () => api.get<Usage>(`/brands/${pid}/usage`) });
  const [budget, setBudget] = useState<string | null>(null);
  const saveBudget = useMutation({
    mutationFn: () => api.put(`/brands/${pid}/usage/budget`, { monthly_token_budget: Number(budget) }),
    onSuccess: async () => {
      await Promise.all([qc.invalidateQueries({ queryKey: ["usage", pid] }), qc.invalidateQueries({ queryKey: ["brand", pid] })]);
      setBudget(null);
    },
  });
  const saveDigest = useMutation({ mutationFn: (on: boolean) => api.patch(`/brands/${pid}`, { settings: { ...settings, digest_enabled: on } }), onSuccess: () => qc.invalidateQueries({ queryKey: ["brand", pid] }) });
  const saving = saveBudget.isPending || saveDigest.isPending;
  const pct = data?.budget_used_pct;
  return (
    <Card>
      <CardHeader><CardTitle info="AI tokens spent this month on visibility sampling, the analyst and content writing.">AI usage & budget</CardTitle></CardHeader>
      <CardContent className="space-y-3">
        <div>
          <div className="flex items-baseline justify-center gap-1.5 p-3 text-center"><span className="text-2xl font-semibold tabular-nums">{(data?.tokens_this_month ?? 0).toLocaleString()}</span><span className="text-sm text-muted-foreground">tokens / this month</span></div>
        </div>
        {pct != null && <div className="h-2 w-full rounded bg-slate-100 dark:bg-slate-800 overflow-hidden"><div className={"h-2 " + (pct >= 1 ? "bg-red-500" : pct >= 0.8 ? "bg-amber-500" : "bg-primary")} style={{ width: `${Math.min(100, pct * 100)}%` }} /></div>}
        <form className="flex flex-wrap gap-2 items-end" onSubmit={(e) => { e.preventDefault(); if (budget && !saving) saveBudget.mutate(); }}>
          <label className="min-w-0 flex-1 space-y-1 text-xs text-muted-foreground">Monthly brand token budget
            <Input required type="number" min={0} step={1} disabled={!data || saving}
              value={budget ?? data?.budget ?? ""} onChange={e => setBudget(e.target.value)} />
          </label>
          <Button type="submit" disabled={!budget || saving}>Save</Button>
        </form>
        <p className="text-xs text-muted-foreground">Enter 0 to remove this brand’s budget. Account limits and provider charges still apply.</p>
        {saveBudget.isSuccess && budget === null && <p role="status" className="text-sm">Budget saved</p>}
        <ErrorBox error={error || saveBudget.error || saveDigest.error} />
        <label className="flex items-center gap-2 pt-2 text-sm"><input type="checkbox" disabled={saving}
          checked={saveDigest.isPending ? saveDigest.variables : settings?.digest_enabled !== false}
          onChange={e => saveDigest.mutate(e.target.checked)} /> Email members a weekly summary (Mondays)</label>
      </CardContent>
    </Card>
  );
}
