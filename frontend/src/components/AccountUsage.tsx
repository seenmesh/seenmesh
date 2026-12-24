import { creditAmount, creditWarning, useAccountUsage, usageLabels, remaining, type AccountUsage, type CreditActivity, type Meter } from "@/hooks/useAccountUsage";
import { ErrorBox, Loading } from "@/components/ui/misc";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

function amount(key: Meter, value: number) {
  if (key !== "storage_bytes") return value.toLocaleString();
  const scale = value >= 2 ** 30 ? 3 : value >= 2 ** 20 ? 2 : value >= 2 ** 10 ? 1 : 0;
  return `${(value / 1024 ** scale).toLocaleString(undefined, { maximumFractionDigits: 2 })} ${["B", "KiB", "MiB", "GiB"][scale]}`;
}

const activities: [CreditActivity, string, string][] = [
  ["crawl_urls", "Website crawling", "URL"],
  ["checks", "AI visibility checks", "check"],
  ["ai_calls", "AI analysis, chat and suggestions", "action"],
  ["content", "Content generation", "draft"],
  ["provider_requests", "Data lookups and page checks", "request"],
];

function brandCounts(data: AccountUsage) {
  const total = data.used.brands ?? 0;
  const active = data.enabled ? Math.min(total, data.limits.brands ?? total) : 0;
  return { active, paused: total - active };
}

function CreditUsage({ data, limit }: { data: AccountUsage; limit: number }) {
  const brands = brandCounts(data);
  const used = data.used.credits ?? 0;
  const reserved = data.reserved.credits ?? 0;
  const available = remaining(data, "credits");
  const warning = creditWarning(data);
  const percent = limit ? Math.min(100, 100 * used / limit) : 100;
  const { credit_rates: rates, credit_breakdown: breakdown = {} } = data;
  const entries = activities.filter(([key]) => breakdown[key]);
  return <div className="space-y-4 text-sm">
    <div>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 tabular-nums">
        <p><strong className="text-2xl font-semibold tracking-tight">{available.toLocaleString()}</strong> of {creditAmount(limit)} available</p>
        <span className="text-muted-foreground">{Math.floor(percent)}% used</span>
      </div>
      <div role="meter" aria-label="Credits used" aria-valuenow={percent} aria-valuetext={`${creditAmount(used)} used, ${creditAmount(reserved)} reserved`}
        aria-valuemin={0} aria-valuemax={100} className="my-2 flex h-2 overflow-hidden rounded-full bg-muted">
        <div className={percent >= 95 ? "bg-destructive" : percent >= 85 ? "bg-amber-600" : "bg-primary"} style={{ width: `${percent}%` }} />
        {!!reserved && <div className="bg-primary/40" style={{ width: `${Math.min(100 - percent, 100 * reserved / limit)}%` }} />}
      </div>
      <p className="text-xs text-muted-foreground">
        {creditAmount(used)} used{reserved > 0 && <> · {creditAmount(reserved)} reserved for work in progress</>}
      </p>
      {warning && <p role="status" className={`mt-3 rounded-md p-3 font-medium ${percent >= 95
        ? "bg-red-50 text-red-900 dark:bg-red-950/40 dark:text-red-200"
        : "bg-amber-50 text-amber-900 dark:bg-amber-950/40 dark:text-amber-200"}`}>{warning}</p>}
    </div>
    {entries.length > 0 && <section className="border-t pt-4">
      <h4 className="mb-2 font-medium">Credits used by activity</h4>
      <dl className="space-y-2">
        {entries.map(([key, label]) => <div key={key} className="flex justify-between gap-4">
          <dt className="text-muted-foreground">{label}</dt><dd className="tabular-nums">{breakdown[key]?.toLocaleString()}</dd>
        </div>)}
      </dl>
    </section>}
    <div className="flex justify-between gap-4 border-t pt-4">
      <span>Active brands</span><span className="tabular-nums">{brands.active} of {data.limits.brands}
        {brands.paused > 0 && <span className="text-muted-foreground"> · {brands.paused} paused</span>}
      </span>
    </div>
    {rates && <details className="border-t pt-3">
      <summary className="cursor-pointer font-medium text-primary">How much does each action cost?</summary>
      <dl className="mt-3 space-y-2">
        {activities.map(([key, label, unit]) => <div key={key} className="flex justify-between gap-3">
          <dt>{label}</dt><dd className="shrink-0 text-right tabular-nums text-muted-foreground">{creditAmount(rates[key])} per {unit}</dd>
        </div>)}
      </dl>
      <p className="mt-3 text-xs leading-5 text-muted-foreground">A visibility check samples one prompt on one model or search surface. A full website crawl costs at least 1 credit. Connecting providers and viewing reports are free.
        {data.limits.max_crawl_urls != null && <> Each crawl can cover up to {data.limits.max_crawl_urls.toLocaleString()} URLs.</>}
        {data.limits.concurrent_jobs != null && <> Your account runs up to {data.limits.concurrent_jobs} {data.limits.concurrent_jobs === 1 ? "task" : "tasks"} at a time.</>}
      </p>
    </details>}
  </div>;
}

export function AccountUsageCard() {
  const { data, isLoading, error } = useAccountUsage(true);
  if (isLoading) return <Loading />;
  if (!data) return <ErrorBox error={error} />;
  const { limits } = data;
  const periodDate = (iso: string) => new Date(iso).toLocaleDateString(undefined, { dateStyle: "medium" });
  return <Card>
    <CardHeader>
      <CardTitle>{limits.credits != null ? "Credit balance" : "Account usage"}</CardTitle>
      <p className="text-sm text-muted-foreground">Across all brands
        {data.starts_at && <> · {periodDate(data.starts_at)}</>}
        {data.ends_at && <> – {periodDate(data.ends_at)}</>}
      </p>
    </CardHeader>
    <CardContent>
      <ErrorBox error={error} />
      {!data.enabled && <p role="status" className="mb-3 text-sm font-medium">New runs are paused. Existing reports are available.</p>}
      {limits.credits != null ? <CreditUsage data={data} limit={limits.credits} /> : <UsageDetails data={data} />}
    </CardContent>
  </Card>;
}

function UsageDetails({ data }: { data: AccountUsage }) {
  const { limits } = data;
  const brands = brandCounts(data);
  return <>
    <dl className="divide-y">
      {(Object.keys(usageLabels) as Meter[]).map(key => {
        const used = key === "brands" ? brands.active : data.used[key] ?? 0;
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
              {key === "brands" && brands.paused > 0 && <span className="text-muted-foreground"> · {brands.paused} paused</span>}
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
  </>;
}
