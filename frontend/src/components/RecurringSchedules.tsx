import { displayTimeZone, fmtDateTime, fmtRelative } from "@/lib/time";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTrigger } from "@/components/ui/dialog";
import { useColumnFilters } from "@/components/ui/header-filter";
import { RowSelection, SelectAllRows, SelectRow } from "@/components/ui/row-selection";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Domain } from "@/lib/api";
import { useBrandId, useDomains } from "@/hooks/useBrand";
import { creditAmount, estimatedCheckCredits, useAccountUsage, type AccountUsage } from "@/hooks/useAccountUsage";
import { hostedDashboard } from "@/lib/workspace";
import { jobView } from "@/edition";
import { jobDetails } from "@/lib/job-stages";
import { ErrorBox, InfoHint, Loading } from "@/components/ui/misc";
import { Input, Select } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { TimeAgo } from "@/components/ui/time";
import { CsvExportButton, type CsvColumn } from "@/components/ui/csv-export";

type Period = "day" | "week" | "month";
type Repeat = { repeat_count: number; repeat_period: Period; weekdays?: number[]; repeat_timezone?: string };
export interface Frequency { interval_minutes: number; repeat_count?: number | null; repeat_period?: Period | null; weekdays?: number[] | null; repeat_timezone?: string | null }
interface Schedule extends Frequency { id: string; task_type: string; params: Record<string, unknown>; is_enabled: boolean; next_run_at: string; last_enqueued_at: string | null; label: string | null; estimated_checks?: number | null }
const SCHEDULE_COLUMNS: CsvColumn<Schedule>[] = [
  { key: "task", label: "Task", value: (r) => r.task_type }, { key: "params", label: "Parameters", value: (r) => JSON.stringify(r.params) },
  { key: "frequency", label: "Frequency", value: (r) => r.is_enabled ? frequencyLabel(r) : "Never" },
  { key: "interval", label: "Nominal interval minutes", value: (r) => r.interval_minutes }, { key: "enabled", label: "Enabled", value: (r) => r.is_enabled },
  { key: "next", label: "Next run", value: (r) => r.next_run_at }, { key: "last", label: "Last run", value: (r) => r.last_enqueued_at },
];
const DOMAIN_TASKS = new Set(["crawl_domain", "measure_performance", "sync_search_console", "sync_bing_webmaster", "sync_analytics", "sync_backlinks"]);
const FREQUENCIES = [
  { value: 0, label: "Never" },
  { value: 360, label: "Every 6 hours" },
  { value: 1440, label: "Daily" },
  { value: 10080, label: "Weekly" },
  { value: 43200, label: "Monthly" },
];

const spans = { day: 1440, week: 10080, month: 43200 };
const periods = Object.keys(spans) as Period[];
const days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const allDays = days.map((_, index) => index);


function weekdayRepeat(selected: number[], zone: string): Repeat {
  return { repeat_period: "week", repeat_count: selected.length, weekdays: selected, repeat_timezone: zone };
}

const labels = { day: "Daily", week: "Weekly", month: "Monthly" };
const coreLimits = { day: 96, week: 672, month: 2688 };

export function frequencyLabel(frequency: Frequency) {
  const { interval_minutes: minutes, repeat_count: count, repeat_period: period } = frequency;
  if (frequency.weekdays?.length) {
    if (frequency.weekdays.length === 7) return "Daily";
    return frequency.weekdays.map(day => days[day]).join(", ");
  }
  if (count && period) return count === 1 ? labels[period] : `${count}/${period}`;
  return FREQUENCIES.find(f => f.value === minutes)?.label ?? `Every ${minutes} min`;
}

interface ScheduleRow { key: string; taskType: string; description: string; domain?: Domain; schedule?: Schedule }

const scheduleKey = (taskType: string, domainId?: string) => `${taskType}:${domainId ?? ""}`;
const taskLabel = (taskType: string) => (hostedDashboard && jobDetails[taskType]?.title)
  || taskType.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());

function estimate(row: ScheduleRow, minutes: number, usage?: AccountUsage) {
  if (!minutes) return "";
  const runs = Math.ceil(43200 / minutes);
  const checks = row.schedule?.estimated_checks;
  const credits = estimatedCheckCredits(usage, checks);
  if (credits != null) return creditAmount(runs * credits);
  return checks != null
    ? `${(runs * checks).toLocaleString()} checks`
    : `${runs} ${runs === 1 ? "run" : "runs"}`;
}

export function useScheduleControls(enabled = true) {
  const pid = useBrandId();
  const qc = useQueryClient();
  const { data: usage, error: usageError, isLoading: usageLoading } = useAccountUsage();
  // Even when account limits cannot be read, users must be able to pause active schedules.
  const flexible = !hostedDashboard || Object.values(usage?.schedules ?? {}).some(options => options.length > 1);
  const limitsFor = (row: ScheduleRow) => !hostedDashboard ? coreLimits
    : !usageError && usage?.enabled ? usage.repeat_limits?.[row.taskType] : undefined;
  const allowed = (row: ScheduleRow, minutes: number) =>
    !minutes || !hostedDashboard || !!(!usageError && usage?.enabled && usage.schedules[row.taskType]?.includes(minutes));
  const currentAllowed = (row: ScheduleRow) => {
    const s = row.schedule;
    if (!s?.is_enabled) return false;
    const limits = limitsFor(row);
    return s.repeat_period && s.repeat_count && limits ? s.repeat_count <= limits[s.repeat_period] : allowed(row, s.interval_minutes);
  };
  const { data: domains, isLoading: domainsLoading, error: domainsError } = useDomains(enabled);
  const { data: schedules, isLoading: schedulesLoading, error: schedulesError } = useQuery({
    queryKey: ["schedules", pid],
    queryFn: () => api.get<Schedule[]>(`/brands/${pid}/schedules`),
    enabled: !!pid && enabled,
    retry: false,
    gcTime: 0,
  });
  const setSchedule = useMutation({
    mutationFn: ({ row, interval, repeat }: { row: ScheduleRow; interval: number; repeat?: Repeat }) => {
      if (!row.schedule && interval === 0) return Promise.resolve();
      const zone = row.schedule?.repeat_timezone || displayTimeZone();
      const preset = interval === 1440 ? weekdayRepeat(allDays, zone)
        : interval === 10080 ? weekdayRepeat([0], zone) : undefined;
      const payload = {
        task_type: row.taskType,
        ...(interval ? repeat ?? preset : {
          repeat_count: row.schedule?.repeat_count, repeat_period: row.schedule?.repeat_period,
          weekdays: row.schedule?.weekdays, repeat_timezone: row.schedule?.repeat_timezone,
        }),
        interval_minutes: interval || row.schedule?.interval_minutes || 1440,
        params: row.schedule?.params ?? (row.domain ? { domain_id: row.domain.id } : {}),
        label: row.schedule ? row.schedule.label : row.domain ? `${row.taskType} · ${row.domain.hostname}` : row.taskType,
        is_enabled: interval > 0,
      };
      return row.schedule
        ? api.patch(`/brands/${pid}/schedules/${row.schedule.id}`, payload)
        : api.post(`/brands/${pid}/schedules`, payload);
    },
    onSuccess: () => Promise.all(["schedules", "job-catalog"].map(key =>
      qc.invalidateQueries({ queryKey: [key, pid] }))),
  });
  const primaryDomains = (domains ?? []).filter((domain) => domain.role === "primary" && domain.is_active !== false);

  function rowsFor(taskType: string, description: string, perDomain: boolean): ScheduleRow[] {
    const rows: ScheduleRow[] = [];
    for (const domain of perDomain ? primaryDomains : [undefined]) {
      const key = scheduleKey(taskType, domain?.id);
      const matches = (schedules ?? []).filter(s => s.task_type === taskType && s.params.domain_id === domain?.id);
      if (!matches.length) rows.push({ key, taskType, description, domain });
      for (const schedule of matches) rows.push({ key: schedule.id, taskType, description, domain, schedule });
    }
    return rows;
  }
  return { rowsFor, primaryDomains, usage, usageError, flexible, allowed, limitsFor, currentAllowed, setSchedule,
    loading: domainsLoading || schedulesLoading || usageLoading, error: domainsError || schedulesError };
}

type ScheduleControls = ReturnType<typeof useScheduleControls>;

function FrequencyEditor({ row, controls, close, checks }: {
  row: ScheduleRow; controls: ScheduleControls; close: () => void; checks?: number | null;
}) {
  const { setSchedule, usage, limitsFor, allowed } = controls;
  const limits = limitsFor(row);
  const schedule = row.schedule;
  const minutes = schedule?.interval_minutes ?? 10080;
  const choices = FREQUENCIES.filter(f => f.value > 0 && allowed(row, f.value));
  const zone = schedule?.repeat_timezone || displayTimeZone();
  const [selected, setSelected] = useState(schedule?.weekdays ?? (minutes === 1440 ? allDays : [0]));
  const canPickDays = limits ? limits.week > 0 : allowed(row, 10080) || allowed(row, 1440);
  const canUseCount = !!limits || choices.some(f => ![10080, 1440].includes(f.value));
  const [byDay, setByDay] = useState(canPickDays && (!canUseCount || !!schedule?.weekdays
    || (!schedule?.repeat_count && [1440, 10080].includes(minutes))));
  const single = limits ? limits.week === 1 : allowed(row, 10080) && !allowed(row, 1440);
  const dailyOnly = !limits && allowed(row, 1440) && !allowed(row, 10080);
  const initialPeriod = schedule?.repeat_period ?? periods.find(p => spans[p] % minutes === 0) ?? "week";
  const [period, setPeriod] = useState<Period>(limits && !limits[initialPeriod]
    ? periods.find(p => limits[p]) ?? "month" : initialPeriod);
  const [count, setCount] = useState(String(schedule?.repeat_count ?? Math.max(1, Math.round(spans[period] / minutes))));
  const [preset, setPreset] = useState(choices.find(f => f.value === minutes)?.value ?? choices[0]?.value ?? 0);
  const n = Number(count);
  const dayInterval = Math.floor(10080 / selected.length);
  const valid = byDay ? selected.length > 0 && (limits ? selected.length <= limits.week : allowed(row, dayInterval))
    : limits ? Number.isInteger(n) && n >= 1 && n <= limits[period] : preset > 0;
  const interval = byDay ? dayInterval : limits ? Math.floor(spans[period] / n) : preset;
  const estimated = schedule?.estimated_checks ?? checks;
  const monthly = !byDay && limits && period === "month";
  const runs = monthly ? n : byDay ? selected.length * 4 + Math.min(2, selected.length) : Math.ceil(43200 / interval);
  const credits = estimatedCheckCredits(usage, estimated);
  const save = (pause = false) => setSchedule.mutate({
    row, interval: pause ? 0 : interval,
    repeat: byDay ? weekdayRepeat(selected, zone) : limits ? { repeat_count: n, repeat_period: period } : undefined,
  }, { onSuccess: close });
  function toggleDay(day: number) {
    setSelected(current => single ? [day] : current.includes(day)
      ? current.filter(d => d !== day) : [...current, day].sort((a, b) => a - b));
  }
  return <form className="space-y-4" onSubmit={event => { event.preventDefault(); if (valid && !setSchedule.isPending) save(); }}>
    {canPickDays && canUseCount && <div className="grid grid-cols-2 rounded-lg bg-muted p-1">
      {["Weekdays", "Run count"].map((mode, index) => <button key={mode} type="button"
        className="rounded-md py-1.5 text-sm text-muted-foreground aria-pressed:bg-background aria-pressed:font-medium aria-pressed:text-foreground aria-pressed:shadow-sm"
        aria-pressed={byDay === (index === 0)} onClick={() => setByDay(index === 0)}>{mode}</button>)}
    </div>}
    {byDay ? <fieldset className="min-w-0">
      <legend className="mb-2 text-sm font-medium">Repeat</legend>
      <div className="grid grid-cols-7 gap-1">
        {days.map((day, index) => <button key={day} type="button" aria-pressed={selected.includes(index)}
          onClick={() => toggleDay(index)} disabled={dailyOnly}
          className="aspect-square min-w-0 rounded-full bg-muted text-xs font-medium text-muted-foreground hover:ring-2 hover:ring-primary/40 focus-visible:ring-2 focus-visible:ring-ring aria-pressed:bg-primary aria-pressed:text-primary-foreground">
          {day}
        </button>)}
      </div>
      <div className="mt-3 flex items-center justify-between gap-2 text-xs">
        <span aria-live="polite">{dailyOnly ? "Daily preset" : single ? "Choose one day"
          : selected.length === 7 ? "Every day" : selected.length ? selected.map(d => days[d]).join(", ") : "Select at least one day"}</span>
        {!single && !dailyOnly && <button type="button" className="shrink-0 text-primary hover:underline"
          onClick={() => setSelected(selected.length === 7 ? [] : allDays)}>{selected.length === 7 ? "Clear" : "Every day"}</button>}
      </div>
      {!valid && selected.length > 0 && <p className="mt-2 text-xs text-destructive">This selection exceeds the available schedule options.</p>}
      <p className="mt-3 text-xs text-muted-foreground">{schedule?.next_run_at
        ? new Date(schedule.next_run_at).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", timeZone: zone }) + " · " : ""}{zone}</p>
      {schedule?.is_enabled && schedule.next_run_at && zone !== displayTimeZone() &&
        <p className="mt-1 text-xs text-muted-foreground">Next run in your time zone · {fmtDateTime(schedule.next_run_at)} ({displayTimeZone()})</p>}
    </fieldset> : limits ? <>
      <div className="flex items-end gap-3">
        <label className="w-24 text-sm font-medium">Runs
          <Input className="mt-1" type="number" required min={1} max={limits[period]} step={1} value={count}
            onChange={event => setCount(event.target.value)} />
        </label>
        <label className="flex-1 text-sm font-medium">Period
          <Select className="mt-1" value={period} onChange={event => setPeriod(event.target.value as Period)}>
            {periods.map(p => <option key={p} value={p} disabled={!limits[p]}>Per {p}</option>)}
          </Select>
        </label>
      </div>
      <p className="text-xs text-muted-foreground" aria-live="polite">
        {valid ? period === "month" ? "Runs are spread across each UTC calendar month."
          : `Runs every ${interval % 1440 === 0 ? interval / 1440 + (interval === 1440 ? " day" : " days")
            : interval % 60 === 0 ? interval / 60 + (interval === 60 ? " hour" : " hours") : "≈ " + interval + " minutes"}.`
          : `Enter a whole number from 1 to ${limits[period]} per ${period}.`}
      </p>
    </> : choices.length ? <label className="block text-sm font-medium">Frequency
      <Select className="mt-1" value={preset} onChange={e => setPreset(Number(e.target.value))}>
        {choices.map(f => <option key={f.value} value={f.value}>{f.label}</option>)}
      </Select>
    </label> : <p className="text-sm">Only pausing is available for this schedule.</p>}
    {valid && estimated != null && <p className="rounded-md bg-muted p-3 text-sm" aria-live="polite">
      {credits != null ? creditAmount(credits * runs) : (estimated * runs).toLocaleString() + " checks"}
      {monthly ? " per month" : " estimated over 30 days"}
    </p>}
    {setSchedule.isError && <p role="alert" className="text-sm text-destructive">{setSchedule.error.message}</p>}
    <div className="flex flex-wrap items-center justify-end gap-2">
      {schedule?.is_enabled && <Button className="mr-auto" type="button" variant="ghost" disabled={setSchedule.isPending}
        onClick={() => save(true)}>Pause</Button>}
      <Button type="button" variant="outline" disabled={setSchedule.isPending} onClick={close}>Cancel</Button>
      <Button disabled={!valid || setSchedule.isPending}>{setSchedule.isPending ? "Saving…" : "Save"}</Button>
    </div>
  </form>;
}

export function ScheduleFrequency({ row, controls, compact, disabled, checks }: {
  row: ScheduleRow; controls: ScheduleControls; compact?: boolean; disabled?: boolean; checks?: number | null;
}) {
  const [open, setOpen] = useState(false);
  const { usage, allowed, setSchedule, limitsFor } = controls;
  const schedule = row.schedule;
  const minutes = schedule?.is_enabled ? schedule.interval_minutes : 0;
  const label = schedule?.is_enabled ? frequencyLabel(schedule) : "Never";
  const name = (compact && jobDetails[row.taskType]?.title || taskLabel(row.taskType))
    + (row.domain ? ` on ${row.domain.hostname}` : "");
  const options = FREQUENCIES.filter(f => allowed(row, f.value));
  const locked = disabled || setSchedule.isPending || (!minutes && !options.some(f => f.value));
  const custom = schedule?.is_enabled && schedule.repeat_count
    && !(schedule.weekdays?.length === 7 || (schedule.weekdays?.length === 1 && schedule.weekdays[0] === 0));
  function toggle(next: boolean) {
    if (setSchedule.isPending) return;
    if (next) setSchedule.reset();
    setOpen(next);
  }
  return <Dialog open={open} onOpenChange={toggle}>
    {compact ? <DialogTrigger asChild>
      <button type="button" aria-label={`Edit frequency for ${name}: ${label}`} disabled={locked}
        className="rounded-sm py-0.5 text-xs font-medium text-primary underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:text-muted-foreground disabled:no-underline">
        {label}
      </button>
    </DialogTrigger> : <Select aria-label={`Frequency for ${name}`} className={hostedDashboard ? "w-60" : "w-40"}
      value={custom ? "current" : minutes} disabled={locked}
      onChange={e => e.target.value === "custom" ? toggle(true) : setSchedule.mutate({ row, interval: Number(e.target.value) })}>
      {custom ? <option value="current">{controls.currentAllowed(row) ? label : "Unavailable · " + label}</option>
        : !options.some(f => f.value === minutes) && <option disabled value={minutes}>Unavailable · {label}</option>}
      {options.map(f => <option key={f.value} value={f.value}>
        {f.label}{hostedDashboard && f.value > 0 && ` · ${estimate(row, f.value, usage)}`}
      </option>)}
      {(limitsFor(row) || allowed(row, 10080)) && <option value="custom">Custom…</option>}
    </Select>}
    {open && <DialogContent className="w-[calc(100%-2rem)] max-w-[26rem] p-4 sm:p-5" title="Edit frequency" description={name}>
      <FrequencyEditor row={row} controls={controls} checks={checks} close={() => setOpen(false)} />
    </DialogContent>}
  </Dialog>;
}

export function RecurringSchedules() {
  const controls = useScheduleControls();
  const { rowsFor, primaryDomains, usage, usageError, flexible, allowed, setSchedule } = controls;
  const { data: tasks, isLoading: tasksLoading, error: tasksError } = useQuery({ queryKey: ["tasks"], queryFn: () => api.get<Record<string, string>>("/tasks") });
  const allSchedules = Object.entries(tasks ?? {}).flatMap(([task, description]) =>
    rowsFor(task, description, DOMAIN_TASKS.has(task)));
  const filters = useColumnFilters<ScheduleRow>();
  const visible = allSchedules.filter(row => !hostedDashboard || row.schedule || usage?.schedules[row.taskType]?.length);
  const scheduleRows = filters.apply(visible, {
    task: row => taskLabel(row.taskType),
    scope: row => row.domain?.hostname ?? "Entire brand",
    every: row => row.schedule?.is_enabled ? frequencyLabel(row.schedule) : "Never",
    next: row => row.schedule?.is_enabled ? `${row.schedule.next_run_at} ${fmtRelative(row.schedule.next_run_at)}` : "—",
    last: row => row.schedule?.last_enqueued_at ? `${row.schedule.last_enqueued_at} ${fmtRelative(row.schedule.last_enqueued_at)}` : "Never",
  });
  if (controls.loading || tasksLoading) return <Loading />;
  const error = controls.error || tasksError;
  if (error) return <ErrorBox error={error} />;
  return (
    <RowSelection rows={scheduleRows} rowKey={r => r.key}><div className="space-y-3">
      <ErrorBox error={usageError} />
      <ErrorBox error={setSchedule.error} />
      {hostedDashboard && <p className="text-sm text-muted-foreground">
        {usage && !usage.enabled ? "New runs are paused for this workspace." : jobView.scheduleIntro}
      </p>}
      <div className="flex flex-wrap justify-end gap-2">
        <CsvExportButton filename="recurring-schedules.csv" rows={scheduleRows} defaultRows={scheduleRows.filter(row => row.schedule)}
          columns={SCHEDULE_COLUMNS.filter(column => jobView.diagnostics || column.key !== "params")
            .map(column => ({ ...column, value: (r: ScheduleRow) => r.schedule ? column.value(r.schedule) : column.key === "task" ? r.taskType : "" }))}
          actions={FREQUENCIES.filter(f => !f.value || (flexible && scheduleRows.some(row => allowed(row, f.value))))
            .map(f => ({ label: f.label, allowed: (row: ScheduleRow) => allowed(row, f.value),
              run: (row: ScheduleRow) => setSchedule.mutateAsync({ row, interval: f.value }) }))} /></div>
      <Table className="monitoring-schedules" containerClassName="lg:block"><THead><TR><TH className="w-10"><SelectAllRows /></TH><TH>Task {filters.control("task", "Task")}</TH><TH>Scope {filters.control("scope", "Scope")}</TH><TH>Every {filters.control("every", "Every")}</TH><TH>Next run {filters.control("next", "Next run")}</TH><TH>Last run {filters.control("last", "Last run")}</TH></TR></THead><TBody>
        {!scheduleRows.length && filters.active && <TR><TD colSpan={6} className="text-center text-muted-foreground">No matching schedules.</TD></TR>}
        {scheduleRows.map((row) => (
        <TR key={row.key}><TD><SelectRow row={row} label={hostedDashboard ? taskLabel(row.taskType) : row.taskType} /></TD>
          <TD><div className="flex items-center gap-1.5 text-sm font-medium">{taskLabel(row.taskType)}<InfoHint label={`${taskLabel(row.taskType)} description`} hover>{row.description}</InfoHint></div>
            {hostedDashboard && jobDetails[row.taskType]?.payment && <span className="text-xs text-muted-foreground">Provider charges may apply</span>}
          </TD>
          <TD className="text-xs text-muted-foreground">{row.domain?.hostname ?? "Entire brand"}</TD>
          <TD><ScheduleFrequency row={row} controls={controls} /></TD>
          <TD className="text-xs" data-label="Next run"><TimeAgo value={row.schedule && controls.currentAllowed(row) ? row.schedule.next_run_at : null} fallback="—" /></TD>
          <TD className="text-xs" data-label="Last run"><TimeAgo value={row.schedule?.last_enqueued_at} fallback="Never" /></TD>
        </TR>
      ))}</TBody></Table>
      {!primaryDomains.length && <p className="text-xs text-muted-foreground">Add a website in Settings to configure website-specific tasks.</p>}
    </div></RowSelection>
  );
}
