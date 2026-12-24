import { useEffect } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, RotateCcw, Trash2 } from "lucide-react";
import { Link } from "react-router-dom";
import { BrandLogo } from "@/components/BrandLogo";
import { Button, buttonVariants } from "@/components/ui/button";
import { EmptyState, ErrorBox, Loading, PageHeader } from "@/components/ui/misc";
import { TableRefreshButton } from "@/components/ui/table";
import { brandPath, refreshBrandLists, useBrands, useDeletedBrands, type DeletedBrand } from "@/hooks/useBrand";
import { api } from "@/lib/api";
import { fmtAbsolute, fmtDateTime } from "@/lib/time";

export function RecentlyDeletedBrandsPage() {
  const qc = useQueryClient();
  const { data: brands } = useBrands();
  const { data: deleted, error, isFetching, refetch } = useDeletedBrands();
  const restore = useMutation({
    mutationFn: (brand: DeletedBrand) => api.post<void>(`/brands/${brand.id}/restore`),
    onSuccess: async (_, brand) => {
      for (const key of ["jobs", "job-runs", "schedules"]) {
        void qc.invalidateQueries({ queryKey: [key, brand.id] });
      }
      await refreshBrandLists(qc);
    },
    onError: () => refetch(),
  });
  const restored = restore.isSuccess && brands?.find(b => b.id === restore.variables.id);

  // Recheck the list when the first recovery window ends while the page is open.
  useEffect(() => {
    if (!deleted?.length) return;
    const next = Math.min(...deleted.map(b => Date.parse(b.purge_at)));
    const timer = window.setTimeout(() => void refetch(), Math.max(1000, next - Date.now()));
    return () => window.clearTimeout(timer);
  }, [deleted, refetch]);

  return <div>
    <PageHeader title="Recently deleted" actions={
      <Link to="/" className={buttonVariants({ variant: "outline" })}>
        <ArrowLeft aria-hidden="true" className="h-4 w-4" /> Back to brands
      </Link>
    } />
    <div className="mb-4 flex items-start justify-between gap-3">
      <p className="text-sm text-muted-foreground">
        Jobs are paused. You have 7 days to restore a brand before its reports and settings are permanently deleted.
      </p>
      <TableRefreshButton refreshing={isFetching} onRefresh={() => refetch()} />
    </div>
    {restore.isSuccess && <p role="status" className="mb-4 text-sm">
      {restore.variables.brand_name || restore.variables.name} restored.
      {restored && restored.monitoring_paused && " Monitoring is paused until a slot is available."}
      {restored && <> <Link to={brandPath(restored.slug)} className="text-primary underline">Open reports</Link></>}
    </p>}
    {restore.error && <div role="alert" className="mb-4"><ErrorBox error={restore.error} /></div>}
    {error && <div role="alert" className="mb-4"><ErrorBox error={error} /></div>}
    {!deleted && !error && <Loading />}
    {deleted?.length === 0 && !error && <EmptyState title="No recently deleted brands" icon={<Trash2 className="h-5 w-5" />} />}
    {!!deleted?.length && <ul aria-label="Deleted brands" className="divide-y border-y">
      {deleted.map(brand => {
        const name = brand.brand_name || brand.name;
        const expired = Date.parse(brand.purge_at) <= Date.now();
        return <li key={brand.id} className="grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-3 py-4 text-sm md:grid-cols-[minmax(0,1fr)_auto_auto_auto] md:gap-x-6">
          <div className="flex min-w-0 items-center gap-3">
            <BrandLogo brand={{ ...brand, logo_version: null }} />
            <span className="min-w-0 break-words text-base font-semibold">{name}</span>
          </div>
          <div className="col-span-2 md:col-span-1">
            <p className="text-xs text-muted-foreground">Deleted</p>
            <time dateTime={brand.deleted_at} data-tooltip={fmtAbsolute(brand.deleted_at)}>{fmtDateTime(brand.deleted_at)}</time>
          </div>
          <div className="col-span-2 md:col-span-1">
            <p className="text-xs text-muted-foreground">Permanent deletion</p>
            <time dateTime={brand.purge_at} data-tooltip={fmtAbsolute(brand.purge_at)}>{fmtDateTime(brand.purge_at)}</time>
          </div>
          <div className="col-start-2 row-start-1 justify-self-end md:col-start-auto md:row-start-auto">
            {expired ? <span className="text-muted-foreground">Restore period ended</span> :
              <Button variant="outline" size="sm" aria-label={`Restore ${name}`} disabled={restore.isPending}
                onClick={() => restore.mutate(brand)}>
                <RotateCcw aria-hidden="true" className="h-3.5 w-3.5" />
                {restore.isPending && restore.variables.id === brand.id ? "Restoring…" : "Restore"}
              </Button>}
          </div>
        </li>;
      })}
    </ul>}
  </div>;
}
