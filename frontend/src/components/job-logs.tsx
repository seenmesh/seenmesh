import { fmtClock } from "@/lib/time";
import { useQuery } from "@tanstack/react-query";
import { CopyButton } from "@/components/ui/copy-button";
import { api, type JobLog } from "@/lib/api";

/** Live log tail for one job, shown in the pipeline diagram when a job box is opened. */
export function JobLogs({ jobId }: { jobId: string }) {
  const { data } = useQuery({ queryKey: ["job-logs", jobId], queryFn: () => api.get<JobLog[]>(`/jobs/${jobId}/logs`), refetchInterval: 3000 });
  const logText = (data ?? []).map((l) => `${fmtClock(l.ts)} [${l.level}] ${l.message}`).join("\n");
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-end gap-2">
        <CopyButton text={logText} label="Copy logs" copiedLabel="Logs copied" />
      </div>
      <pre className="max-h-96 overflow-auto rounded bg-slate-950 dark:bg-black p-3 text-xs text-slate-100">
        {logText || "No logs yet"}
      </pre>
    </div>
  );
}
