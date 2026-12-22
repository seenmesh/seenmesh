import { useAccountUsage, usageLabels, remaining, type Meter } from "@/hooks/useAccountUsage";
import { ErrorBox, Loading } from "@/components/ui/misc";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

function amount(key: Meter, value: number) {
  if (key !== "storage_bytes") return value.toLocaleString();
  const scale = value >= 2 ** 30 ? 3 : value >= 2 ** 20 ? 2 : value >= 2 ** 10 ? 1 : 0;
  return `${(value / 1024 ** scale).toLocaleString(undefined, { maximumFractionDigits: 2 })} ${["B", "KiB", "MiB", "GiB"][scale]}`;
}

export function AccountUsageCard() {
  const { data, isLoading, error } = useAccountUsage(true);
  if (isLoading) return <Loading />;
  if (!data) return <ErrorBox error={error} />;
  const { limits } = data;
  return <Card>
    <CardHeader>
      <CardTitle>Account usage</CardTitle>
      <p className="text-sm text-muted-foreground">Across all brands
        {data.starts_at && <> · From {new Date(data.starts_at).toLocaleString()}</>}
        {data.ends_at && <> until {new Date(data.ends_at).toLocaleString()}</>}
      </p>
    </CardHeader>
    <CardContent>
      <ErrorBox error={error} />
      {!data.enabled && <p role="status" className="mb-3 text-sm font-medium">New runs are paused. Existing reports are available.</p>}
      <dl className="divide-y">
        {(Object.keys(usageLabels) as Meter[]).map(key => {
          const used = data.used[key] ?? 0;
          const reserved = data.reserved[key] ?? 0;
          const limit = limits[key];
          const available = remaining(data, key);
          const committed = used + reserved;
          const warn = key !== "brands" && limit != null && committed >= limit * 0.8;
          return <div key={key} className="py-3">
            <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 text-sm">
              <dt className="font-medium">{usageLabels[key]}</dt>
              <dd className="tabular-nums">
                {amount(key, used)}{limit != null && <> of {amount(key, limit)}</>}
                {reserved > 0 && <span className="text-muted-foreground"> · {amount(key, reserved)} reserved</span>}
              </dd>
            </div>
            {limit != null && <dd className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs tabular-nums">
              <div className="h-1.5 min-w-20 flex-1 overflow-hidden rounded-full bg-muted" aria-hidden="true">
                <div className={warn ? "h-full bg-amber-600" : "h-full bg-primary"}
                  style={{ width: `${limit ? Math.min(100, 100 * committed / limit) : 0}%` }} />
              </div>
              <span className="text-muted-foreground">{amount(key, available)} remaining</span>
            </dd>}
            {warn && <dd className="mt-1 text-xs font-medium text-amber-800 dark:text-amber-300">
              {available === 0 ? "No allowance left for new work." : "Approaching the limit. 20% or less remains."}
            </dd>}
          </div>;
        })}
      </dl>
      {(limits.max_crawl_urls != null || limits.concurrent_jobs != null) &&
        <div className="flex flex-wrap gap-x-5 gap-y-2 border-t pt-3 text-sm">
          {limits.max_crawl_urls != null && <span>{limits.max_crawl_urls.toLocaleString()} URLs per crawl</span>}
          {limits.concurrent_jobs != null && <span>{limits.concurrent_jobs} concurrent {limits.concurrent_jobs === 1 ? "task" : "tasks"}</span>}
        </div>}
      <p className="mt-3 text-xs leading-5 text-muted-foreground">
        A visibility check samples one prompt on one model in one locale. Task attempts include manual and scheduled runs, automatic tasks and retries.
        {data.managed && " Reservations hold capacity for work in progress."}
      </p>
    </CardContent>
  </Card>;
}
