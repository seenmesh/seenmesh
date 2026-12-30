import { useState } from "react";
import { Area, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { cn } from "@/lib/utils";

export interface ChartSeries {
  key: string;
  label: string;
  color: string;
  /** Which y-axis this series is measured against. Defaults to the left axis. */
  axis?: "left" | "right";
  /** Draw as a filled area instead of a plain line. */
  area?: boolean;
  /** Start out toggled off — for a series that is present but has nothing to show (e.g. a metric at zero all period). */
  defaultHidden?: boolean;
  fill?: string;
  width?: number;
}

interface Props {
  data: Record<string, any>[];
  xKey: string;
  series: ChartSeries[];
  height?: number;
  xTickFormatter?: (value: any) => string;
  leftTickFormatter?: (value: any) => string;
  rightTickFormatter?: (value: any) => string;
  tooltipLabelFormatter?: (value: any) => string;
  tooltipFormatter?: (value: any, name: any) => any;
  /** Clamp the computed left-axis maximum, e.g. a percentage that should never exceed 100. */
  leftMaxCap?: number;
  /** Show only the first N series until the reader expands the chart with the "more" link. Put the series
   *  that matter most first. */
  collapsedCount?: number;
}

/** Round a value up to a tidy axis maximum (1/2/5 × 10ⁿ) with ~10% headroom, optionally capped. */
function niceMax(max: number, cap?: number): number {
  if (max <= 0) return cap ?? 1;
  let target = max * 1.1;
  if (cap != null) target = Math.min(target, cap);
  const mag = Math.pow(10, Math.floor(Math.log10(target)));
  const n = target / mag;
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10;
  const result = step * mag;
  return cap != null ? Math.min(result, cap) : result;
}

/** A time-series line/area chart whose y-axes rescale to the lines that are currently shown. Each series has
 *  a toggle button beneath the chart (shown only when there is more than one), so a dominant line can be
 *  hidden to read the rest. Supports a second, right-hand axis for series on a different scale.
 *
 *  `defaultHidden` is read once, when the chart mounts: it picks the starting state, and a later change to the
 *  series does not override what the reader has since toggled. */
export function TimeSeriesChart({
  data, xKey, series, height = 200,
  xTickFormatter, leftTickFormatter, rightTickFormatter, tooltipLabelFormatter, tooltipFormatter, leftMaxCap, collapsedCount,
}: Props) {
  const [expanded, setExpanded] = useState(false);
  const extra = collapsedCount != null ? Math.max(0, series.length - collapsedCount) : 0;
  const shown = extra > 0 && !expanded ? series.slice(0, collapsedCount) : series;
  const [hidden, setHidden] = useState<Set<string>>(() => new Set(series.filter((s) => s.defaultHidden).map((s) => s.key)));
  const toggle = (key: string) => setHidden((prev) => {
    const next = new Set(prev);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });
  const visible = shown.filter((s) => !hidden.has(s.key));
  const hasRight = series.some((s) => s.axis === "right");
  const maxFor = (axis: "left" | "right") => Math.max(0, ...data.flatMap((point) =>
    visible.filter((s) => (s.axis ?? "left") === axis)
      .map((s) => point[s.key]).filter((v): v is number => typeof v === "number")));
  const leftDomain: [number, number] = [0, niceMax(maxFor("left"), leftMaxCap)];
  const rightDomain: [number, number] = [0, niceMax(maxFor("right"))];
  return (
    <>
      <ResponsiveContainer width="100%" height={height}>
        <ComposedChart data={data}>
          <CartesianGrid strokeDasharray="3 3" stroke="#eef2f7" />
          <XAxis dataKey={xKey} tick={{ fontSize: 11 }} tickFormatter={xTickFormatter} />
          <YAxis yAxisId="left" domain={leftDomain} allowDataOverflow tick={{ fontSize: 11 }} allowDecimals={false} tickFormatter={leftTickFormatter} />
          {hasRight && <YAxis yAxisId="right" orientation="right" domain={rightDomain} allowDataOverflow tick={{ fontSize: 11 }} allowDecimals={false} tickFormatter={rightTickFormatter} />}
          {/* Above the sticky table headers (z-20) that can sit right under a chart. */}
          <Tooltip labelFormatter={tooltipLabelFormatter} formatter={tooltipFormatter} wrapperStyle={{ zIndex: 30 }}
            itemSorter={(item) => -(Number(item.value) || 0)} itemStyle={{ padding: 0, fontSize: 12 }} labelStyle={{ fontSize: 12 }} />
          {shown.map((s) => s.area
            ? <Area key={s.key} yAxisId={s.axis ?? "left"} type="monotone" dataKey={s.key} name={s.label} stroke={s.color} fill={s.fill ?? s.color} dot={false} connectNulls hide={hidden.has(s.key)} />
            : <Line key={s.key} yAxisId={s.axis ?? "left"} type="monotone" dataKey={s.key} name={s.label} stroke={s.color} strokeWidth={s.width ?? 2} dot={false} connectNulls hide={hidden.has(s.key)} />)}
        </ComposedChart>
      </ResponsiveContainer>
      {series.length > 1 && (
        <div role="group" aria-label="Chart series" className="mt-2 flex flex-wrap gap-2 text-xs text-muted-foreground">
          {shown.map((s) => (
            <button key={s.key} type="button" aria-pressed={!hidden.has(s.key)} onClick={() => toggle(s.key)}
              className={cn("inline-flex items-center gap-1.5 rounded px-2 py-1 hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary", hidden.has(s.key) && "opacity-50 line-through")}>
              <span aria-hidden="true" className="inline-block w-3 border-t-2" style={{ borderColor: s.color }} />
              {s.label}
            </button>
          ))}
          {extra > 0 && (
            <button type="button" aria-expanded={expanded} onClick={() => setExpanded((v) => !v)}
              className="rounded px-2 py-1 font-medium text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary">
              {expanded ? "Show less" : `+${extra} more`}
            </button>
          )}
        </div>
      )}
    </>
  );
}
