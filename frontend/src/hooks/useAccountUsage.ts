import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { hostedDashboard, organizationId } from "@/lib/workspace";
import { useAppStore } from "@/store/app";

export const usageLabels = {
  brands: "Active brands",
  crawl_urls: "Crawled URLs",
  checks: "AI visibility checks",
  ai_calls: "Other AI calls",
  provider_requests: "Provider requests",
  jobs: "Task attempts",
  storage_bytes: "Raw data written",
};

export type Meter = keyof typeof usageLabels;
type Counters = Partial<Record<Meter, number>>;
export interface AccountUsage {
  managed: boolean;
  enabled: boolean;
  starts_at: string | null;
  ends_at: string | null;
  limits: Counters & {
    max_crawl_urls?: number;
    concurrent_jobs?: number;
  };
  used: Counters;
  reserved: Counters;
  schedules: Record<string, number[]>;
}

export function remaining(usage: AccountUsage, key: Meter) {
  const limit = usage.limits[key];
  return limit == null ? Infinity : Math.max(0, limit - (usage.used[key] ?? 0) - (usage.reserved[key] ?? 0));
}

export function useAccountUsage(enabled = hostedDashboard) {
  const account = useAppStore(s => s.accountId);
  const query = useQuery({
    queryKey: ["account-usage", organizationId ?? account],
    queryFn: () => api.get<AccountUsage>("/usage/account"),
    enabled,
    refetchInterval: 30_000,
    staleTime: 5_000,
    retry: 1,
  });
  // A disabled TanStack query can still return the account page's cached data or error.
  // Standalone controls and read-only views don't depend on that usage request.
  return enabled ? query : { data: undefined, error: null, isLoading: false, isError: false };
}
