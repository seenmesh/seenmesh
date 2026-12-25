import { useColumnFilters } from "@/components/ui/header-filter";
import { fmtRelative } from "@/lib/time";
import { RowSelection, SelectAllRows, SelectRow } from "@/components/ui/row-selection";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Domain } from "@/lib/api";
import { useBrandId, useDomains } from "@/hooks/useBrand";
import { creditAmount, estimatedCheckCredits, useAccountUsage, type AccountUsage } from "@/hooks/useAccountUsage";
import { hostedDashboard } from "@/lib/workspace";
import { jobView } from "@/edition";
import { jobDetails } from "@/lib/job-stages";
import { ErrorBox, InfoHint, Loading } from "@/components/ui/misc";
import { Select } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { TimeAgo } from "@/components/ui/time";
import { CsvExportButton, type CsvColumn } from "@/components/ui/csv-export";

interface Schedule { id: string; task_type: string; params: Record<string, unknown>; interval_minutes: number; is_enabled: boolean; next_run_at: string; last_enqueued_at: string | null; label: string | null; estimated_checks?: number | null }
const SCHEDULE_COLUMNS: CsvColumn<Schedule>[] = [
  { key: "task", label: "Task", value: (r) => r.task_type }, { key: "params", label: "Parameters", value: (r) => JSON.stringify(r.params) },
  { key: "interval", label: "Interval minutes", value: (r) => r.interval_minutes }, { key: "enabled", label: "Enabled", value: (r) => r.is_enabled },
  { key: "next", label: "Next run", value: (r) => r.next_run_at }, { key: "last", label: "Last run", value: (r) => r.last_enqueued_at },
];
const DOMAIN_TASKS = new Set(["crawl_domain", "measure_performance", "sync_search_console", "sync_bing_webmaster", "sync_analytics", "sync_backlinks"]);
export const FREQUENCIES = [
  { value: 0, label: "Never" },
  { value: 360, label: "Every 6 hours" },
  { value: 1440, label: "Daily" },
  { value: 10080, label: "Weekly" },
  { value: 43200, label: "Monthly" },
];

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
  const allowed = (row: ScheduleRow, minutes: number) =>
    !minutes || !hostedDashboard || !!(!usageError && usage?.enabled && usage.schedules[row.taskType]?.includes(minutes));
  const { data: domains, isLoading: domainsLoading, error: domainsError } = useDomains(enabled);
  const { data: schedules, isLoading: schedulesLoading, error: schedulesError } = useQuery({
    queryKey: ["schedules", pid],
    queryFn: () => api.get<Schedule[]>(`/brands/${pid}/schedules`),
    enabled: !!pid && enabled,
    retry: false,
    gcTime: 0,
  });
  const setSchedule = useMutation({
    mutationFn: ({ row, interval }: { row: ScheduleRow; interval: number }) => {
      if (!row.schedule && interval === 0) return Promise.resolve();
      const payload = {
        task_type: row.taskType,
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
  return { rowsFor, primaryDomains, usage, usageError, flexible, allowed, setSchedule,
    loading: domainsLoading || schedulesLoading || usageLoading, error: domainsError || schedulesError };
}

type ScheduleControls = ReturnType<typeof useScheduleControls>;

export function ScheduleFrequency({ row, controls, compact, disabled }: {
  row: ScheduleRow; controls: ScheduleControls; compact?: boolean; disabled?: boolean;
}) {
  const { usage, allowed, setSchedule } = controls;
  return <Select aria-label={`Frequency for ${taskLabel(row.taskType)}${row.domain ? ` on ${row.domain.hostname}` : ""}`} className={compact ? "h-7 min-w-0 flex-1 pl-2 text-xs shadow-none" : hostedDashboard ? "w-60" : "w-40"} value={row.schedule?.is_enabled ? row.schedule.interval_minutes : 0}
            disabled={disabled || setSchedule.isPending || (!row.schedule?.is_enabled && !FREQUENCIES.some(f => f.value && allowed(row, f.value)))}
            onChange={(event) => setSchedule.mutate({ row, interval: Number(event.target.value) })}>
            {row.schedule?.is_enabled && !FREQUENCIES.some(f => f.value === row.schedule?.interval_minutes && allowed(row, f.value)) &&
              <option disabled value={row.schedule.interval_minutes}>Unavailable · {row.schedule.interval_minutes} min</option>}
            {FREQUENCIES.filter(f => allowed(row, f.value)).map(f => <option key={f.value} value={f.value}>
              {f.label}{!compact && hostedDashboard && f.value > 0 && ` · ${estimate(row, f.value, usage)}`}
            </option>)}
          </Select>;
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
    every: row => FREQUENCIES.find(f => f.value === (row.schedule?.is_enabled ? row.schedule.interval_minutes : 0))?.label,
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
        {usage && !usage.enabled ? "New runs are paused for this account." : jobView.scheduleIntro}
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
          <TD className="text-xs" data-label="Next run"><TimeAgo value={row.schedule?.is_enabled && allowed(row, row.schedule.interval_minutes) ? row.schedule.next_run_at : null} fallback="—" /></TD>
          <TD className="text-xs" data-label="Last run"><TimeAgo value={row.schedule?.last_enqueued_at} fallback="Never" /></TD>
        </TR>
      ))}</TBody></Table>
      {!primaryDomains.length && <p className="text-xs text-muted-foreground">Add a website in Settings to configure website-specific tasks.</p>}
    </div></RowSelection>
  );
}
