import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Play } from "lucide-react";
import { api } from "@/lib/api";
import { useBrandId } from "@/hooks/useBrand";
import { useWorkerActivity } from "@/hooks/useJobs";
import { useBrandAccess } from "@/hooks/useBrandAccess";
import { creditAmount, estimatedCheckCredits, remaining, useAccountUsage } from "@/hooks/useAccountUsage";
import { hostedDashboard } from "@/lib/workspace";
import { AccountUsageNotice } from "@/edition";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTrigger } from "@/components/ui/dialog";
import { frequencyLabel, ScheduleFrequency, useScheduleControls } from "@/components/RecurringSchedules";
import { isFreeJob, JobWorkflow, type CatalogItem } from "@/components/job-workflow";

function JobPicker({ pid, runDisabled, jobsRunning, onDone }: { pid: string; runDisabled: boolean; jobsRunning: boolean; onDone: () => void }) {
  const qc = useQueryClient();
  const { canManage } = useBrandAccess();
  const controls = useScheduleControls(canManage);
  const { setSchedule } = controls;
  const { data: usage, isError: usageFailed } = useAccountUsage();
  // Only store explicit choices. A background catalog refresh must not undo the user's selection.
  const [choices, setChoices] = useState<Record<string, boolean>>({});
  const { data: catalog, isPending, isError, refetch } = useQuery({
    queryKey: ["job-catalog", pid],
    queryFn: () => api.get<CatalogItem[]>(`/brands/${pid}/jobs/catalog`),
    // Active prompts, sample counts and connected models can all change between runs.
    gcTime: 0,
    retry: false,
  });
  const run = useMutation({
    mutationFn: (task_types: string[]) => api.post(`/brands/${pid}/jobs/run-selected`, { task_types }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["jobs", pid] });
      void qc.invalidateQueries({ queryKey: ["job-runs", pid] });  // the new pipeline must appear on the Jobs page
      void qc.invalidateQueries({ queryKey: ["account-usage"] });
      onDone();
    },
  });
  const items = catalog ?? [];
  const checked = (job: CatalogItem) => choices[job.task_type] ?? (job.default && isFreeJob(job));
  const selected = items.filter(checked);
  const paidCount = selected.filter((job) => !isFreeJob(job)).length;
  const visibility = selected.find(job => job.task_type === "run_ai_visibility");
  const expectedChecks = visibility?.estimated_checks;
  const checkCredits = estimatedCheckCredits(usage, expectedChecks);
  const crawl = selected.some(job => job.task_type === "crawl_domain");
  const pageSpeed = selected.some(job => job.task_type === "measure_performance");
  const available = usage ? remaining(usage, "credits") : 0;
  const minimum = (checkCredits ?? 0) + (crawl ? 1 : 0) + (pageSpeed ? usage?.credit_rates?.provider_requests ?? 1 : 0);
  const blocked = usage?.enabled && (
    checkCredits != null && checkCredits > available ? "AI visibility checks exceed your available credits. Reduce active prompts or samples per run." :
    minimum > available || (paidCount > 0 && available < 1) ? "There aren’t enough credits for this selection. Choose Free only to run included tasks." : null
  );
  const select = (mode: "all" | "free" | "none") => setChoices(Object.fromEntries(
    items.map((job) => [job.task_type, mode === "all" || (mode === "free" && isFreeJob(job))]),
  ));

  function schedule(job: CatalogItem) {
    const { task_type: task, scope, schedule_minutes: minutes } = job;
    const summary = (job.schedule_repeats ?? minutes?.map(interval_minutes => ({ interval_minutes })) ?? [])
      .map(frequencyLabel).join(", ") || "Never";
    const rows = controls.rowsFor(task, job.label, scope === "domain");
    return <div className="ml-9 mr-3 -mt-2 space-y-1 pb-2 text-xs text-muted-foreground">
      {canManage && controls.loading ? "Loading schedule…" : !canManage || controls.error || !rows.length
        ? <span>{summary}</span> : rows.map(row => (
          <div key={row.key} className="flex flex-wrap items-center gap-x-2">
            {row.domain && rows.length > 1 && <span className="max-w-[55%] truncate" title={row.domain.hostname}>{row.domain.hostname}</span>}
            <ScheduleFrequency compact controls={controls} row={row} disabled={run.isPending} checks={job.estimated_checks} />
          </div>
        ))}
    </div>;
  }

  return <>
    <hr className="my-4 shrink-0 border-t" />
    <div className="min-h-0 max-h-[55vh] overflow-y-auto">
      <AccountUsageNotice scope="manual" />
      {canManage && <p className="mb-3 text-xs text-muted-foreground">Check jobs to run now. Click a frequency to edit the schedule. Scheduled jobs may incur charges.</p>}
      {canManage && controls.error && <p role="alert" className="mb-3 text-sm text-destructive">Could not load schedule controls. Reopen Run jobs to retry.</p>}
      {expectedChecks != null && <p className="mb-3 text-sm">Estimated AI visibility checks for this run · {expectedChecks.toLocaleString()}
        {checkCredits != null && <> · {creditAmount(checkCredits)}</>}
        {visibility?.source_count != null && visibility.active_prompts != null && <span className="block text-xs text-muted-foreground">
          {visibility.source_count} {visibility.source_count === 1 ? "source" : "sources"} × {visibility.samples_per_prompt != null
            ? <>{visibility.active_prompts} active {visibility.active_prompts === 1 ? "prompt" : "prompts"} × {visibility.samples_per_prompt} {visibility.samples_per_prompt === 1 ? "sample" : "samples"} per prompt</>
            : <>{visibility.prompt_samples} samples across {visibility.active_prompts} active prompts</>}
        </span>}
      </p>}
      {crawl && usage?.credit_rates && <p className="mb-3 text-sm">Website crawl · {creditAmount(usage.credit_rates.crawl_urls)} per URL · 1 credit minimum per website</p>}
      {pageSpeed && usage?.credit_rates && <p className="mb-3 text-sm">Page speed · {creditAmount(usage.credit_rates.provider_requests)} per page · Up to 5 pages per website</p>}
      {isPending ? <p role="status" className="flex items-center justify-center gap-2 py-12 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Loading available jobs…</p>
        : isError ? <div role="alert" className="py-8 text-center text-sm"><p>Could not load available jobs.</p><Button className="mt-3" variant="outline" onClick={() => refetch()}>Try again</Button></div>
        : items.length ? <JobWorkflow schedule={schedule} items={items} checked={checked} disabled={run.isPending}
          onChange={(task, value) => setChoices((current) => ({ ...current, [task]: value }))} />
        : <p className="py-12 text-center text-sm text-muted-foreground">No runnable jobs. Add a website or ask your administrator to configure providers.</p>}
    </div>
    <hr className="my-4 shrink-0 border-t" />
    {setSchedule.isError && <p role="alert" className="mb-3 text-sm text-destructive">Could not save schedule. {setSchedule.error.message}</p>}
    {setSchedule.isPending && <p role="status" className="mb-3 text-xs">Saving schedule…</p>}
    {setSchedule.isSuccess && <p role="status" className="mb-3 text-xs">Schedule saved.</p>}
    {blocked && <p role="status" className="mb-3 shrink-0 text-sm text-destructive">{blocked}</p>}
    {run.isError && <p role="alert" className="mt-3 shrink-0 text-sm text-destructive">Could not start jobs. {run.error.message}</p>}
    <div className="flex shrink-0 flex-wrap items-center justify-between gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex shrink-0 gap-1">
          <Button variant="ghost" size="sm" disabled={!items.length || run.isPending} onClick={() => select("free")}>Free only</Button>
          <Button variant="ghost" size="sm" disabled={!items.length || run.isPending} onClick={() => select("all")}>Select all</Button>
          <Button variant="ghost" size="sm" disabled={!items.length || run.isPending} onClick={() => select("none")}>Clear all</Button>
        </div>
        <div aria-live="polite" className="text-sm">
          <span className="font-medium">{selected.length} selected</span>
          <span className="text-muted-foreground"> · {paidCount} {hostedDashboard ? "may use credits" : "paid"}</span>
        </div>
      </div>
      <div className="flex gap-2">
        <Button variant="outline" onClick={onDone}>{setSchedule.isSuccess ? "Done" : "Cancel"}</Button>
        <Button onClick={() => run.mutate(selected.map((job) => job.task_type))}
          disabled={runDisabled || setSchedule.isPending || !selected.length || run.isPending || isError || !!blocked || (hostedDashboard && (!usage?.enabled || usageFailed))}>
          {jobsRunning || run.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
          {jobsRunning ? "Running..." : run.isPending ? "Starting…" : `Run ${selected.length} job${selected.length === 1 ? "" : "s"}`}
        </Button>
      </div>
    </div>
  </>;
}

/** A fresh picker on each open keeps paid jobs opt-in, including after a previous run. */
export function RunJobsButton() {
  const pid = useBrandId();
  const { canEdit } = useBrandAccess();
  const [open, setOpen] = useState(false);
  const activity = useWorkerActivity(canEdit);
  const activeCount = activity.data?.active ?? 0;
  const label = activeCount > 0 ? `Running (${activeCount})` : "Run";
  if (!canEdit) return null;
  return <Dialog open={open} onOpenChange={(nextOpen) => { setOpen(nextOpen); if (nextOpen) void activity.refetch(); }}>
    <DialogTrigger asChild>
      <Button type="button" size="icon" variant="ghost" className="h-8 w-8 shrink-0" aria-label={label} aria-live="polite"
        data-tooltip={activeCount > 0 ? label : "Run jobs"}>
        {activeCount > 0 ? <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" /> : <Play aria-hidden="true" className="h-4 w-4" />}
      </Button>
    </DialogTrigger>
    <DialogContent className="flex w-[calc(100%-1.5rem)] max-w-6xl flex-col overflow-hidden p-4 sm:p-6" bodyClassName="mt-0 flex min-h-0 flex-col" title="Run jobs"
      description="Select jobs to run." inlineDescription>
      {open && <JobPicker pid={pid} jobsRunning={activeCount > 0} runDisabled={activeCount > 0 || activity.isPending || activity.isError} onDone={() => setOpen(false)} />}
    </DialogContent>
  </Dialog>;
}
