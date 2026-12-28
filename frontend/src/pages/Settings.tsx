import { MarketingProfileCard } from "@/components/marketing/Profile";
import { LocaleSelect } from "@/components/LocaleSelect";
import { useState } from "react";
import { Navigate, useLocation, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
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
  const { tab: param } = useParams();
  const path = useBrandPath();
  // Links saved before Settings had sub-pages pointed at a card on one long page.
  const moved = { "#website-sources": "data-sources", "#marketing-profile": "marketing-profile" }[hash];
  if (moved) return <Navigate replace to={path("/settings/" + moved)} />;
  // The Usage and budget page was removed. Its weekly summary option is on the Brand page.
  if (param === "usage") return <Navigate replace to={path("/settings")} />;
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
          <div className="space-y-8">
          <WeeklySummaryCard pid={pid} settings={brand.settings as Record<string, any>} />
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
          </div>
        </>}
        {tab === "marketing-profile" && <MarketingProfileCard key={"profile-" + pid} pid={pid} />}
        {tab === "data-sources" && <>
          <PropertyBindingsCard key={primary?.id ?? pid} pid={pid} domain={primary} />
          <BrandMonitoringCard key={`rss-${pid}`} pid={pid} />
        </>}
        {tab === "revenue" && <RevenueModelCard pid={pid} />}
      </div>
    </div>
  );
}

function WeeklySummaryCard({ pid, settings }: { pid: string; settings: Record<string, any> }) {
  const qc = useQueryClient();
  const save = useMutation({ mutationFn: (on: boolean) => api.patch(`/brands/${pid}`, { settings: { ...settings, digest_enabled: on } }), onSuccess: () => qc.invalidateQueries({ queryKey: ["brand", pid] }) });
  return (
    <Card>
      <CardHeader><CardTitle>Weekly summary email</CardTitle></CardHeader>
      <CardContent className="space-y-3">
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" disabled={save.isPending}
          checked={save.isPending ? save.variables : settings?.digest_enabled !== false}
          onChange={e => save.mutate(e.target.checked)} /> Email members a weekly summary (Mondays)</label>
        <ErrorBox error={save.error} />
      </CardContent>
    </Card>
  );
}
