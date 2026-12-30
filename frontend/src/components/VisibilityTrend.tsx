import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Metric } from "@/components/ui/misc";
import { TimeSeriesChart } from "@/components/ui/timeseries-chart";
import { delta, fmtPct } from "@/lib/utils";

interface WindowRates {
  date: string; runs: number; days: number; samples: number;
  brand_mention_rate: number; own_domain_cited_rate: number; competitors: Record<string, number>;
}

export interface VisibilityTrend {
  current: WindowRates | null;
  previous: WindowRates | null;
  history: WindowRates[];
}

export function VisibilityRates({ trend }: { trend?: VisibilityTrend }) {
  const current = trend?.current, previous = trend?.previous;
  const source = current
    ? `${current.runs} ${current.runs === 1 ? "run" : "runs"} · ${current.samples} samples${previous ? " · vs previous 4 weeks" : ""}`
    : "No valid samples in the last 4 weeks";
  return <>
    <Metric label="Brand mentions · 4 weeks" value={fmtPct(current?.brand_mention_rate, 0)}
      change={delta(current?.brand_mention_rate, previous?.brand_mention_rate)} source={source}
      hint="Average share of samples mentioning your brand across runs in the last 28 days. Each run has equal weight. Failed requests are excluded." />
    <Metric label="Own site cited · 4 weeks" value={fmtPct(current?.own_domain_cited_rate, 0)}
      change={delta(current?.own_domain_cited_rate, previous?.own_domain_cited_rate)} source={source}
      hint="Average share of samples citing your domain. Comparisons require results on at least two days in each four-week period." />
  </>;
}

/** Competitor lines shown before the reader expands the chart; the brand's own line is always shown. */
const TOP_COMPETITORS = 5;

export function VisibilityTrendChart({ trend, brand, compare = false }: {
  trend?: VisibilityTrend; brand?: string; compare?: boolean;
}) {
  const history = trend?.history ?? [];
  if (history.length < 2) return null;
  // Competitors ranked by their latest mention rate, so the chart can open on the leaders only.
  const latest = history[history.length - 1].competitors;
  const names = compare
    ? Array.from(new Set([...history].reverse().flatMap(point => Object.keys(point.competitors))))
      .sort((a, b) => (latest[b] ?? 0) - (latest[a] ?? 0))
    : [];
  const series = [
    { key: "brand", label: brand ?? "Your brand", color: "#7c3aed", width: 3 },
    ...names.map((label, i) => ({ key: `competitor_${i}`, label,
      color: ["#f59e0b", "#0ea5e9", "#10b981", "#ef4444", "#8b5cf6", "#ec4899", "#14b8a6", "#64748b"][i % 8] })),
  ];
  const points = history.map(row => ({
    date: row.date, brand: Math.round(row.brand_mention_rate * 1000) / 10,
    ...Object.fromEntries(names.map((name, i) => [`competitor_${i}`, Math.round((row.competitors[name] ?? 0) * 1000) / 10])),
  }));
  return <Card className="mb-6">
    <CardHeader><CardTitle info="Each point averages the run mention rates over the 28 days ending on that date. Only days with valid results are plotted.">
      Mention rate · 4-week moving average
    </CardTitle></CardHeader>
    <CardContent>
      <TimeSeriesChart data={points} xKey="date" height={180} leftMaxCap={100} collapsedCount={TOP_COMPETITORS + 1}
        xTickFormatter={value => String(value).slice(5)} leftTickFormatter={value => `${value}%`}
        tooltipFormatter={(value, name) => [`${value}%`, compare ? name : undefined]} series={series} />
    </CardContent>
  </Card>;
}
