import { RowSelection, SelectAllRows, SelectRow } from "@/components/ui/row-selection";
import { useState } from "react";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Brand, type Member } from "@/lib/api";
import { useAppStore } from "@/store/app";
import { CsvExportButton } from "@/components/ui/csv-export";
import { Building2, Plus, Settings, TriangleAlert } from "lucide-react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { brandPath, confirmBrandDeletion, refreshBrandLists, useBrands, useDeleteBrand } from "@/hooks/useBrand";
import { Button } from "@/components/ui/button";
import { ProviderIcon } from "@/components/ProviderLabel";
import { analytics, searchConsole, websiteProviders } from "@/lib/websiteProviders";
import { BrandLogo } from "@/components/BrandLogo";
import { EmptyState, ErrorBox, Loading, PageHeader } from "@/components/ui/misc";

interface DeletedBrand {
  id: string;
  name: string;
  brand_name: string;
  deleted_at: string;
  purge_at: string;
}

export function BrandsPage() {
  const { data: brands, isLoading, error } = useBrands();
  const navigate = useNavigate();
  const location = useLocation();
  const user = useAppStore(s => s.user);
  const token = useAppStore(s => s.token);
  const accountId = useAppStore(s => s.accountId);
  const qc = useQueryClient();
  const deleted = useQuery({
    queryKey: ["deleted-brands", token, accountId],
    queryFn: () => api.get<DeletedBrand[]>("/brands/deleted"),
  });
  const restore = useMutation({
    mutationFn: (brand: DeletedBrand) => api.post<void>(`/brands/${brand.id}/restore`),
    onSuccess: async (_, brand) => {
      for (const key of ["jobs", "job-runs", "schedules"]) {
        void qc.invalidateQueries({ queryKey: [key, brand.id] });
      }
      await refreshBrandLists(qc);
    },
    onError: () => deleted.refetch(),
  });
  const [removedIds, setRemovedIds] = useState<string[]>(() => location.state?.deletedBrandId ? [location.state.deletedBrandId] : []);
  const remove = useDeleteBrand(brand => {
    restore.reset();
    setRemovedIds(ids => [...ids, brand.id]);
  });
  const recentlyRemoved = deleted.data?.filter(b => removedIds.includes(b.id)) ?? [];
  const admin = !user || user.role === "admin";
  const memberships = useQueries({ queries: (admin ? [] : brands ?? []).map(b => ({
    queryKey: ["members", b.id], queryFn: () => api.get<Member[]>(`/brands/${b.id}/members`),
  })) });
  const manageable = (brands ?? []).filter((_, i) => admin || memberships[i]?.data?.some(m => m.user_id === user?.id && m.role === "owner"));
  if (isLoading) return <Loading />;
  return (
    <RowSelection rows={brands ?? []} rowKey={r => r.id}><div>
      <PageHeader title="Brands" actions={admin && brands?.length ? <Button onClick={() => navigate("/setup")}><Plus className="h-4 w-4" /> Add</Button> : undefined} />
      {!!recentlyRemoved.length && <p role="status" className="mb-4 text-sm">
        {recentlyRemoved.length === 1 ? recentlyRemoved[0].brand_name || recentlyRemoved[0].name : `${recentlyRemoved.length} brands`} moved to{" "}
        <a href="#recently-deleted" className="text-primary underline">Recently deleted</a>.
      </p>}
      {restore.isSuccess && <p role="status" className="mb-4 text-sm">{restore.variables.brand_name || restore.variables.name} restored.</p>}
      {!!brands?.length && <div className="flex flex-wrap items-center justify-between gap-2"><label className="inline-flex items-center gap-2 text-xs"><SelectAllRows />Select all</label> <CsvExportButton filename="brands.csv" rows={brands} columns={[
        { key: "name", label: "Brand", value: b => b.brand_name || b.name },
        { key: "website_url", label: "Website", value: b => b.website_url },
      ]} actions={manageable.length ? [{
        label: "Delete selected brands", confirm: confirmBrandDeletion, allowed: b => manageable.includes(b),
        run: b => remove.mutateAsync(b),
      }] : []} /></div>}
      <ErrorBox error={error} />
      {!error && !brands?.length ? (
        <EmptyState title={deleted.data?.length ? "No active brands" : "No brands yet"} icon={<Building2 className="h-5 w-5" />}>
          {!admin && !deleted.data?.length && <p>Ask your account administrator for access.</p>}
          {admin && <Button className="mt-4" onClick={() => navigate("/setup")}><Plus className="h-4 w-4" /> Add</Button>}
        </EmptyState>
      ) : (
        <ul aria-label="Brands" className="divide-y divide-border">
          {brands?.map((brand) => (
            <li key={brand.id} className="group flex flex-wrap items-center gap-x-2 py-3"><SelectRow row={brand} label={brand.brand_name || brand.name} />
              <Link to={brandPath(brand.slug)} aria-label={`Open ${brand.brand_name || brand.name}`}
                className="flex min-w-0 flex-1 items-center gap-2 py-1 hover:bg-accent/50 focus-visible:ring-2 focus-visible:ring-ring sm:gap-4">
                <BrandLogo brand={brand} />
                <div className="min-w-0 sm:flex sm:flex-wrap sm:items-center sm:gap-x-4">
                  <h2 className="break-words text-base font-semibold">{brand.brand_name || brand.name}</h2>
                  {brand.monitoring_paused && <span className="text-xs text-muted-foreground"
                    data-tooltip="Reports are available. Monitoring resumes when the plan has an available slot.">Monitoring paused</span>}
                  {brand.website_url && <span className="block break-all text-sm font-extralight text-muted-foreground/80 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 [@media(hover:none)]:opacity-100">{new URL(brand.website_url).hostname}</span>}
                </div>
              </Link>
              <WebsiteSources brand={brand} canManage={manageable.includes(brand)} />
              {manageable.includes(brand) && <Link to={brandPath(brand.slug, "/settings")} data-tooltip={`Settings for ${brand.brand_name || brand.name}`}
                aria-label={`Settings for ${brand.brand_name || brand.name}`}
                className="ml-auto shrink-0 rounded-md p-2 text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
                <Settings aria-hidden="true" className="h-4 w-4" />
              </Link>}
            </li>
          ))}
        </ul>
      )}
      {restore.error && <div role="alert" className="mt-4"><ErrorBox error={restore.error} /></div>}
      {deleted.error && <div role="alert" className="mt-4 space-y-2">
        <ErrorBox error={deleted.error} />
        <Button size="sm" variant="outline" disabled={deleted.isFetching} onClick={() => void deleted.refetch()}>Retry loading recently deleted brands</Button>
      </div>}
      {!!deleted.data?.length && <section aria-labelledby="recently-deleted" className="mt-8 border-t pt-5">
        <h2 id="recently-deleted" className="text-base font-semibold">Recently deleted</h2>
        <p className="mt-1 text-sm text-muted-foreground">Jobs are paused. Restore a brand before the deadline to keep its data.</p>
        <ul className="mt-2 divide-y divide-border">
          {deleted.data.map(brand => {
            const name = brand.brand_name || brand.name;
            const deadline = new Date(brand.purge_at);
            const expired = deadline.getTime() <= Date.now();
            return <li key={brand.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
              <div className="min-w-0">
                <p className="break-words font-medium">{name}</p>
                <p className="text-sm text-muted-foreground">Permanent deletion on <time dateTime={brand.purge_at}>
                  {deadline.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}
                </time></p>
              </div>
              {expired ? <span className="text-sm text-muted-foreground">Restore period ended</span> :
                <Button variant="outline" size="sm" aria-label={`Restore ${name}`} disabled={restore.isPending}
                  onClick={() => restore.mutate(brand)}>
                  {restore.isPending && restore.variables.id === brand.id ? "Restoring…" : "Restore"}
                </Button>}
            </li>;
          })}
        </ul>
      </section>}
    </div></RowSelection>
  );
}


function WebsiteSources({ brand, canManage }: { brand: Brand; canManage: boolean }) {
  const sources = brand.website_sources;
  if (!sources) return null;
  const required = [analytics, searchConsole].filter(p => sources[p.key] !== "ready");
  const action = required.some(p => sources[p.key] === "check") ? "Check" : "Set up";
  const target = brandPath(brand.slug, brand.website_url ? "/settings#website-sources" : "/settings");
  const message = `${action} ${required.map(p => p.shortName).join(" and ")}`;
  return <>
    {!!required.length && <div role="alert" className="order-last flex w-full items-center gap-1.5 pl-6 text-xs font-medium text-amber-700 dark:text-amber-400 sm:order-none sm:mr-3 sm:w-auto sm:pl-0">
      <TriangleAlert aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
      {canManage ? <Link className="hover:underline" to={target} aria-label={`${message} for ${brand.brand_name || brand.name}`}>{message}</Link>
        : <span>{message} with your account administrator</span>}
    </div>}
    <div className="flex shrink-0 items-center gap-2 sm:gap-3">
      {websiteProviders.map(provider => {
        const status = sources[provider.key];
        const label = `${provider.name} · ${status === "ready" ? "Configured" : status === "check" ? "Needs attention" : "Not configured"}`;
        return <span key={provider.key} role="img" aria-label={label} data-tooltip={label} tabIndex={0}
          className={status === "ready" ? "" : "grayscale opacity-40"}>
          <ProviderIcon id={provider.key} />
        </span>;
      })}
    </div>
  </>;
}
