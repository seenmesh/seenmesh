import { cloudPage } from "@/lib/workspace";
import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { api, type Competitor, type Domain, type Brand } from "@/lib/api";
import { useAppStore } from "@/store/app";

export function useBrands() {
  const token = useAppStore((s) => s.token);
  const accountId = useAppStore(s => s.accountId);
  return useQuery({ enabled: !cloudPage, queryKey: ["brands", token, accountId], queryFn: () => api.get<Brand[]>("/brands") });
}

export const recentlyDeletedPath = "/brands/recently-deleted";

export interface DeletedBrand {
  id: string;
  name: string;
  brand_name: string;
  deleted_at: string;
  purge_at: string;
}

export function useDeletedBrands(enabled = true) {
  const token = useAppStore(s => s.token);
  const accountId = useAppStore(s => s.accountId);
  return useQuery({
    enabled,
    queryKey: ["deleted-brands", token, accountId],
    queryFn: () => api.get<DeletedBrand[]>("/brands/deleted"),
    refetchOnWindowFocus: true,
  });
}

export const deletionNotice = "Jobs pause immediately. You can restore brands from Recently deleted for 7 days. After that, their reports and settings are permanently removed.";

export function confirmBrandDeletion(brands: Brand[]) {
  const subject = brands.length === 1 ? `“${brands[0].brand_name || brands[0].name}”` : `${brands.length} selected brands`;
  return `Delete ${subject}?\n\n${deletionNotice}`;
}

export function refreshBrandLists(qc: QueryClient) {
  return Promise.all(["brands", "deleted-brands", "account-usage", "property-bindings"].map(key =>
    qc.invalidateQueries({ queryKey: [key] })));
}

export function useDeleteBrand(onDeleted: (brand: Brand) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (brand: Brand) => api.delete(`/brands/${brand.id}`),
    onSuccess: async (_, brand) => {
      const store = useAppStore.getState();
      if (store.brandId === brand.id) store.setBrandId(null);
      // Leave Settings before refreshing the active list, which guards the current route.
      onDeleted(brand);
      await refreshBrandLists(qc);
    },
  });
}

export function useBrandId(): string {
  const { brandSlug } = useParams();
  const { data: brands } = useBrands();
  return brands?.find((brand) => brand.slug === brandSlug)?.id ?? "";
}

export function brandPath(slug: string, path = "/overview"): string {
  return `/brand/${encodeURIComponent(slug)}${path === "/" ? "/overview" : path}`;
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * The same screen under a different brand: `/brand/mockreal/seo/keywords` → `/brand/audarai/seo/keywords`.
 *
 * Switching brand is a change of subject, not of task — you are comparing the same report across brands, so
 * landing back on the overview every time means navigating there again. What cannot come along is anything
 * identifying a record of the brand being left: a plan item id in the path, or a run/prompt id in the query,
 * belongs to the old brand and would 404 or show an empty report under the new one. Those are dropped and the
 * section they sit in is kept.
 */
export function samePageUnder(slug: string, location: { pathname: string; search: string; hash: string }): string {
  const rest = location.pathname.replace(/^\/brand\/[^/]+/, "");
  const segments = rest.split("/").filter(Boolean);
  while (segments.length && UUID.test(segments[segments.length - 1])) {
    segments.pop();
  }
  const kept = new URLSearchParams();
  new URLSearchParams(location.search).forEach((value, key) => {
    if (!UUID.test(value)) kept.append(key, value);
  });
  const query = kept.toString();
  return brandPath(slug, segments.length ? `/${segments.join("/")}` : "/overview")
    + (query ? `?${query}` : "") + (UUID.test(location.hash.replace(/^#/, "")) ? "" : location.hash);
}

export function useBrandPath() {
  const { brandSlug } = useParams();
  return (path: string) => brandSlug ? brandPath(brandSlug, path) : "/";
}

export function useBrand() {
  const id = useBrandId();
  return useQuery({ queryKey: ["brand", id], queryFn: () => api.get<Brand>(`/brands/${id}`), enabled: !!id });
}

export function useDomains(enabled = true) {
  const id = useBrandId();
  return useQuery({ queryKey: ["domains", id], queryFn: () => api.get<Domain[]>(`/brands/${id}/domains`), enabled: enabled && !!id });
}

export function useCompetitors() {
  const id = useBrandId();
  return useQuery({ queryKey: ["competitors", id], queryFn: () => api.get<Competitor[]>(`/brands/${id}/competitors`), enabled: !!id });
}
