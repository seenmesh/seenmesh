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
type Counters = Partial<Record<Meter | "credits", number>>;
export type CreditActivity = "crawl_urls" | "checks" | "ai_calls" | "content" | "provider_requests";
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
  credit_rates?: Record<CreditActivity, number>;
  credit_breakdown?: Partial<Record<CreditActivity, number>>;
  schedules: Record<string, number[]>;
  repeat_limits?: Record<string, Record<"day" | "week" | "month", number>>;
}

export function remaining(usage: AccountUsage, key: keyof Counters) {
  const limit = usage.limits[key];
  if (limit == null) return Infinity;
  const balance = limit - (usage.used[key] ?? 0) - (usage.reserved[key] ?? 0);
  // Avoid rejecting an affordable action after subtracting fractional credits.
  return Math.max(0, key === "credits" ? Number(balance.toFixed(6)) : balance);
}

export function creditAmount(amount: number) {
  return `${amount.toLocaleString()} ${amount === 1 ? "credit" : "credits"}`;
}

export function creditWarning(usage: AccountUsage) {
  const limit = usage.limits.credits;
  if (limit == null || !usage.enabled) return null;
  const used = usage.used.credits ?? 0;
  if (used >= limit) return "100% used. Tasks that need credits are paused. Existing reports are still available.";
  if (!remaining(usage, "credits")) return "Work in progress has reserved all remaining credits.";
  if (used * 100 >= limit * 95) return "95% or more used. Check your schedules to avoid interruptions.";
  if (used * 100 >= limit * 85) return "85% or more used. Review upcoming tasks and their credit costs.";
  return null;
}

export function estimatedCheckCredits(usage: AccountUsage | undefined, checks: number | null | undefined) {
  const rate = usage?.credit_rates?.checks;
  return rate != null && checks != null ? rate * checks : null;
}

export function useAccountUsage(enabled = hostedDashboard) {
  const account = useAppStore(s => s.accountId);
  const query = useQuery({
    queryKey: ["account-usage", organizationId ?? account],
    queryFn: () => api.get<AccountUsage>("/usage/workspace"),
    enabled,
    refetchInterval: 30_000,
    staleTime: 5_000,
    retry: 1,
  });
  // A disabled TanStack query can still return the account page's cached data or error.
  // Standalone controls and read-only views don't depend on that usage request.
  return enabled ? query : { data: undefined, error: null, isLoading: false, isError: false };
}
