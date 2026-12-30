import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft } from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { BrandLink as Link } from "@/components/BrandLink";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { HeaderFilter } from "@/components/ui/header-filter";
import { Select } from "@/components/ui/input";
import { EmptyState, ErrorBox, Loading, PageHeader } from "@/components/ui/misc";
import { Pagination } from "@/components/ui/pagination";
import { SearchBox } from "@/components/ui/search-box";
import { Table, TableRefreshButton, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useBrandId } from "@/hooks/useBrand";
import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/time";

interface PlanEvent {
  id: string;
  event: string;
  occurred_at: string;
  title: string;
  actor: string | null;
  plan_item_id: string;
  code: number | null;
  task_exists: boolean;
  details: Record<string, unknown>;
}

interface ActivityPage {
  events: PlanEvent[];
  total: number;
}

export function PlanActivityPage() {
  const brandId = useBrandId();
  const [search] = useSearchParams();
  const item = search.get("item");
  return <ActivityTable key={`${brandId}:${item ?? ""}`} brandId={brandId} item={item} />;
}

function ActivityTable({ brandId, item }: { brandId: string; item: string | null }) {
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(25);
  const [filters, setFilters] = useState<Record<string, string>>({});
  const offset = (page - 1) * size;
  const filtered = Object.keys(filters).length > 0;
  const activity = useQuery({
    queryKey: ["plan", brandId, "activity", item, filters, offset, size],
    queryFn: () => {
      const params = new URLSearchParams({ ...filters, limit: String(size), offset: String(offset) });
      if (item) params.set("item_id", item);
      return api.get<ActivityPage>(`/brands/${brandId}/plan/activity?${params}`);
    },
    refetchInterval: 30_000,
    enabled: !!brandId,
  });
  const events = activity.data?.events ?? [];
  const total = activity.data?.total ?? events.length;
  const pages = Math.max(1, Math.ceil(total / size));
  useEffect(() => { if (activity.data && page > pages) setPage(pages); }, [activity.data, page, pages]);

  function setFilter(key: string, value: string) {
    const next = { ...filters };
    if (value) next[key] = value; else delete next[key];
    setFilters(next);
    setPage(1);
  }
  function textFilter(key: string, label: string, placeholder: string) {
    return <HeaderFilter column={label} active={!!filters[key]} onClear={() => setFilter(key, "")}>
      <SearchBox value={filters[key] ?? ""} onSearch={value => setFilter(key, value)} placeholder={placeholder} />
    </HeaderFilter>;
  }

  return <div>
    <Link to="/plan" className="mb-1 inline-flex h-8 items-center gap-1 text-sm text-primary hover:underline">
      <ChevronLeft aria-hidden="true" className="h-4 w-4" /> Back to plan
    </Link>
    <PageHeader title={item ? "Task activity" : "Growth Plan activity"} actions={<>
      {item && <Link to="/plan/activity" className="self-center text-sm text-primary hover:underline">All plan activity</Link>}
      {filtered && <Button variant="ghost" size="sm" onClick={() => { setFilters({}); setPage(1); }}>Clear filters</Button>}
      <TableRefreshButton refreshing={activity.isFetching} disabled={!brandId} onRefresh={() => activity.refetch()} />
    </>} />
    {item && events[0] && <p className="mb-4 text-sm">
      {events[0].code != null && `#${events[0].code} · `}
      {events[0].task_exists
        ? <Link to={`/plan/${item}`} className="font-medium text-primary hover:underline">{events[0].title}</Link>
        : <span>{events[0].title} · Deleted task</span>}
    </p>}
    <ErrorBox error={activity.error} />
    <Table aria-label="Activity, newest first" aria-busy={activity.isFetching} containerClassName="rounded-md border">
      <THead><TR>
        <TH aria-sort="descending">Time</TH>
        {!item && <>
          <TH className="whitespace-nowrap">Code{textFilter("code", "Code", "Code or prefix, e.g. #203 or 2xx")}</TH>
          <TH>Task{textFilter("task", "Task", "Search tasks…")}</TH>
        </>}
        <TH className="whitespace-nowrap">Activity<HeaderFilter column="Activity" active={!!filters.event} onClear={() => setFilter("event", "")}>
          <Select aria-label="Activity type" value={filters.event ?? ""} onChange={e => setFilter("event", e.target.value)}>
            <option value="">All</option>
            {Object.entries(eventLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </Select>
        </HeaderFilter></TH>
        <TH className="whitespace-nowrap">Actor{textFilter("actor", "Actor", "Search actors…")}</TH>
        <TH>Details</TH>
      </TR></THead>
      <TBody>
        {events.map(event => <ActivityRow key={event.id} event={event} showTask={!item} />)}
      </TBody>
    </Table>
    {activity.isLoading && <Loading label="Loading activity…" />}
    {activity.isSuccess && !total && <EmptyState title={filtered ? "No matching activity" : "No recorded activity"}>
      {filtered ? "Change or clear the filters to see more activity." : item ? "This task has no saved activity yet." : "Activity will appear here as tasks are created and updated."}
    </EmptyState>}
    <Pagination label="activities" state={{ page, pages, size, total, from: offset + 1, to: offset + events.length,
      setPage, setSize: value => { setSize(value); setPage(1); } }} />
  </div>;
}

const eventLabels: Record<string, string> = {
  placement_updated: "Placement saved", placement_checked: "Placement checked", placement_removed: "Stopped tracking placement",
  merged: "Task merged",
  created: "Task created", completed: "Completion recorded", reopened: "Task reopened",
  completion_undone: "Completion undone", auto_resolved: "Completion verified",
  legacy_resolution: "Resolution recorded", status_changed: "Status changed",
  assigned: "Assignment updated", result_updated: "Result updated", deleted: "Task deleted",
  tracking_started: "Result tracking started", tracking_updated: "Result tracking updated",
  tracking_removed: "Result tracking removed", rescored: "Priority recalculated",
  measurement_requested: "Checked for new data",
  audit_requested: "Website audit requested", rechecked: "Re-checked task", checklist_updated: "Checklist updated",
  draft_requested: "Content draft requested", draft_created: "Content draft created",
  draft_updated: "Content draft edited", draft_published: "Draft marked published", draft_deleted: "Content draft deleted",
};

const detailLabels: Record<string, string> = {
  note: "Note", previous_note: "Previous note", previous_due_date: "Previous due date", due_date: "Due date",
  observed_at: "Evidence observed", undone_at: "Completion date", from: "Before", to: "After",
  evidence: "Evidence", source: "Source", target_urls: "Target pages", target_keywords: "Target queries",
  target_prompt_ids: "Target prompts",
};

function ActivityRow({ event, showTask }: { event: PlanEvent; showTask: boolean }) {
  return <TR>
    <TD className="min-w-24 text-xs text-muted-foreground sm:whitespace-nowrap">
      <time dateTime={event.occurred_at}>{fmtDateTime(event.occurred_at)}</time>
    </TD>
    {showTask && <>
      <TD><Badge variant="muted" className="tabular-nums">{event.code != null ? `#${event.code}` : "—"}</Badge></TD>
      <TD className="min-w-48 max-w-sm [overflow-wrap:anywhere]">
        <Link to={`/plan/activity?item=${event.plan_item_id}`} className="font-medium text-primary hover:underline"
          aria-label={event.code != null ? `#${event.code} · ${event.title}` : event.title}>{event.title}</Link>
        {!event.task_exists && <span className="ml-1 text-xs text-muted-foreground">Deleted task</span>}
      </TD>
    </>}
    <TD className="min-w-36">{eventLabels[event.event] ?? event.event.replaceAll("_", " ")}</TD>
    <TD className="min-w-40 max-w-56 text-xs text-muted-foreground [overflow-wrap:anywhere]">{event.actor || "Actor unrecorded"}</TD>
    <TD className="min-w-44 max-w-sm text-xs [overflow-wrap:anywhere]"><EventDetails details={event.details ?? {}} /></TD>
  </TR>;
}

function EventDetails({ details }: { details: PlanEvent["details"] }) {
  const fields = Object.entries(details).filter(([key]) => !["legacy", "at", "actor", "event"].includes(key));
  const text = [details.note, details.evidence, details.reason, details.destination].find((v): v is string => typeof v === "string" && !!v);
  const change = "from" in details && "to" in details
    ? `${detailValue("from", details.from)} → ${detailValue("to", details.to)}` : null;
  const summary = text || change || (typeof details.step === "string" ? details.step : null);
  return <>
    {summary && <div className="line-clamp-2 whitespace-pre-wrap">{summary}</div>}
    {fields.length === 1 && fields[0][0] === "cadence"
      ? <span className="text-muted-foreground">{fields[0][1] === "once" ? "One-time" : detailValue("cadence", fields[0][1])}</span>
      : fields.length > 0 && <details>
        <summary className="cursor-pointer text-primary hover:underline">Event details</summary>
        <dl className="mt-2 grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] items-baseline gap-x-2 gap-y-1">
          {fields.map(([key, value]) => <div key={key} className="contents">
            <dt className="text-muted-foreground">{detailLabels[key] ?? key.replaceAll("_", " ")}</dt>
            <dd className="whitespace-pre-wrap">{detailValue(key, value)}</dd>
          </div>)}
        </dl>
      </details>}
    {details.legacy === true && <div className="text-muted-foreground">From earlier task history</div>}
    {!fields.length && !details.legacy && "—"}
  </>;
}

function detailValue(key: string, value: unknown): string {
  if (value === null || value === undefined) return "None";
  if (Array.isArray(value)) return value.map(v => detailValue("", v)).join(", ") || "None";
  if (typeof value === "object") return Object.entries(value).map(([k, v]) =>
    `${detailLabels[k] ?? k.replaceAll("_", " ")} · ${detailValue(k, v)}`).join("\n");
  if (typeof value === "string" && (key.endsWith("_at") || key.endsWith("due_date"))) return fmtDateTime(value);
  if (value === "in_progress" && ["from", "to", "status"].includes(key)) return "in progress";
  return String(value);
}
