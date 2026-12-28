import { useQueries, useQuery } from "@tanstack/react-query";
import { api, type Member } from "@/lib/api";
import { useAppStore } from "@/store/app";
import { useBrandId, useBrands } from "./useBrand";

export const ADMIN_PAGES = new Set(["/jobs", "/settings"]);

/** Brand permissions follow the current route, including when switching brands. */
export function useBrandAccess() {
  const id = useBrandId();
  const user = useAppStore((s) => s.user);
  const systemAdmin = !user || user.role === "admin";
  const members = useQuery({
    queryKey: ["members", id],
    queryFn: () => api.get<Member[]>(`/brands/${id}/members`),
    enabled: !!id && !systemAdmin,
  });
  const role = systemAdmin ? "owner" : members.data?.find((m) => m.user_id === user.id)?.role;
  return {
    canManage: !!id && role === "owner",
    canEdit: !!id && (role === "owner" || role === "editor"),
    isLoading: !!id && !systemAdmin && members.isPending,
  };
}

/** The Team page is for workspace administrators and for people who are Admin of at least one brand. */
export function useTeamAccess(enabled = true) {
  const user = useAppStore((s) => s.user);
  const workspaceAdmin = !user || user.role === "admin";
  const brands = useBrands();
  const members = useQueries({ queries: (workspaceAdmin || !enabled ? [] : brands.data ?? []).map((brand) => ({
    queryKey: ["members", brand.id], queryFn: () => api.get<Member[]>(`/brands/${brand.id}/members`),
  })) });
  return {
    allowed: workspaceAdmin || members.some((q) => q.data?.some((m) => m.user_id === user.id && m.role === "owner")),
    isLoading: !workspaceAdmin && (brands.isLoading || members.some((q) => q.isLoading)),
  };
}
