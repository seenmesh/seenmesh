import { integrationPaths } from "@/lib/integrationPaths";
import { CopyButton } from "@/components/ui/copy-button";
import { CsvExportButton, type CsvColumn } from "@/components/ui/csv-export";
import { RowSelection, SelectAllRows, SelectRow } from "@/components/ui/row-selection";
import { BatchActions } from "@/components/ui/batch-actions";
import { AddPlanTask } from "@/components/AddPlanTask";
import { PaidTrafficPlatforms } from "@/components/PaidTrafficPlatforms";
import { auditInProgress, completionEvidence, PlanItemResults, useTaskRecheck } from "@/components/PlanItemResults";
import { useBrandAccess } from "@/hooks/useBrandAccess";
import { creditAmount, remaining, useAccountUsage } from "@/hooks/useAccountUsage";
import { hostedDashboard } from "@/lib/workspace";
import { Children, Fragment, useId, useState, type ReactNode } from "react";
import * as Popover from "@radix-ui/react-popover";
import type { Components } from "react-markdown";
import { MarkdownText } from "@/components/MarkdownText";
import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { Navigate, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { BrandLink as Link } from "@/components/BrandLink";
import { CircleAlert, Check, ChevronDown, ChevronLeft, ChevronRight, Clock, Ellipsis, ExternalLink, History, Maximize2, Minus, RefreshCw, StickyNote, Target, Trash2, Undo2 } from "lucide-react";
import { api, type ContentDraft, type Job, type Writer } from "@/lib/api";
import { useBrandId, useBrandPath } from "@/hooks/useBrand";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Select, Textarea } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { HeaderFilter, useColumnFilters } from "@/components/ui/header-filter";
import { useNumericSort } from "@/components/ui/numeric-sort";
import { SearchBox } from "@/components/ui/search-box";
import { useAppStore } from "@/store/app";
import { PenLine, Sparkles as SparkIcon } from "lucide-react";
import { EmptyState, ErrorBox, InfoHint, Loading, PageHeader } from "@/components/ui/misc";
import { cn, fmtPct } from "@/lib/utils";
import { fmtDateTime } from "@/lib/time";
import { TimeAgo } from "@/components/ui/time";

export interface PlanItem {
  id: string; code: number | null; previous_code?: number | null; summary?: string | null; website?: string; key: string; section: "setup" | "business" | "strategy" | "fix" | "routine" | "manual"; cadence: keyof typeof FREQUENCY_LABEL; category: string; title: string; why: string;
  quick_steps?: string[] | null; original_title?: string | null;
  steps: string[]; suggestions: Record<string, any>; evidence: any[]; impact: number; effort: number; priority: number;
  status: string; completions: { at: string; note: string | null }[]; next_due_at: string | null; last_done_at: string | null;
  resolved_at: string | null; source: string; note: string | null; due: boolean;
  assignee_id: string | null; assignee: { id: string; email: string; name: string | null } | null; due_date: string | null;
  confidence: number; score_breakdown: Record<string, any>; origin: string; target_urls: string[]; target_keywords: string[];
  history: { at: string; event: string; actor?: string; from?: number; to?: number; source?: string; evidence?: string; observed_at?: string; record_id?: string }[];
  affects: { key: string; label: string }[];
  /** True when a developer can close it by changing the site's code, templates, headers or server config. */
  developer: boolean;
  auto_measurable?: boolean;
  result_mode?: "auto" | "manual";
  verification_source?: string | null;
}

interface ResultSchedule {
  status: "enabled" | "disabled" | "missing";
  task_type: string | null;
  next_run_at: string | null;
  interval_minutes: number | null;
}
export interface ResultSchedules { verification: ResultSchedule; measurement: ResultSchedule }

interface Plan { merged_items?: Record<string, string>; result_schedules?: ResultSchedules; summary: { open_fixes: number; setup_open: number; business_open: number; fix_open: number; routines_due: number; routines_total: number; done_total: number; last_generated_at: string | null; total: number }; setup: PlanItem[]; business: PlanItem[]; strategy?: PlanItem[]; fix: PlanItem[]; routine: PlanItem[]; manual?: PlanItem[]; members: { id: string; email: string; name: string | null }[] }

function allPlanItems(plan: Plan) {
  return [...plan.setup, ...(plan.business ?? []), ...(plan.strategy ?? []), ...plan.fix, ...plan.routine, ...(plan.manual ?? [])];
}

function usePlan(pid: string) {
  return useQuery({
    queryKey: ["plan", pid], queryFn: () => api.get<Plan>(`/brands/${pid}/plan`), enabled: !!pid,
    refetchInterval: query => query.state.data?.business?.some(auditInProgress) ? 2500 : 20000,
  });
}

function refreshPlan(qc: QueryClient, pid: string) {
  return Promise.all([
    qc.invalidateQueries({ queryKey: ["plan", pid] }),
    qc.invalidateQueries({ queryKey: ["linked-actions", pid] }),
    qc.invalidateQueries({ queryKey: ["outcomes", pid] }),
    qc.invalidateQueries({ queryKey: ["overview", pid] }),
    qc.invalidateQueries({ queryKey: ["scorecard", pid] }),
  ]);
}

const CATEGORY_LABEL: Record<string, string> = {
  1: "Setup", 2: "Business", 3: "Website", 4: "Backlinks & listings", 5: "Social & community",
  6: "Content", 7: "AI visibility", 8: "Analytics & growth", 9: "Custom",
};
const FREQUENCY_LABEL = { once: "One-time", daily: "Every day", weekly: "Every week", monthly: "Every month" };
const frequencyKey = (item: PlanItem) => FREQUENCY_LABEL[item.cadence] ? item.cadence : "once";
const frequencyLabel = (item: PlanItem) => FREQUENCY_LABEL[frequencyKey(item)];
function categoryKey(item: PlanItem) {
  return item.code == null ? "" : String(Math.floor(item.code / 100));
}
function categoryLabel(item: PlanItem) {
  return CATEGORY_LABEL[categoryKey(item)] ?? "—";
}
function matchesCode(item: PlanItem, query: string, partial = false) {
  const code = query.trim().toLowerCase().replace(/^#/, "");
  if (item.previous_code != null && code === String(item.previous_code)) return true;
  if (item.code == null) return false;
  if (code === categoryKey(item) + "xx") return true;
  return partial ? String(item.code).includes(code) : code === String(item.code);
}
function matchesTask(item: PlanItem, query: string) {
  const search = query.trim().toLowerCase();
  if (!search || [item.title, item.original_title].some(t => t?.toLowerCase().includes(search))) return true;
  return matchesCode(item, search);
}
const TASK_STATUS: Record<string, { label: string; variant: "muted" | "info" | "success" }> = {
  todo: { label: "To do", variant: "muted" },
  in_progress: { label: "In progress", variant: "info" },
  done: { label: "Done", variant: "success" },
  verified: { label: "Verified", variant: "success" },
  skipped: { label: "Skipped", variant: "muted" },
};

function taskStatus(item: PlanItem) {
  if (completionEvidence(item)) return TASK_STATUS.verified;
  return TASK_STATUS[item.status] ?? { label: item.status, variant: "muted" as const };
}

function TaskStatusBadge({ item, action }: { item: PlanItem; action?: ReactNode }) {
  const status = taskStatus(item);
  if (!action) return <Badge variant={status.variant}>{status.label}</Badge>;
  return (
    <Badge variant={status.variant} role="group" aria-label="Task status" className="shrink-0 whitespace-nowrap p-0">
      <span className="px-2" aria-live="polite">{status.label}</span>
      {action}
    </Badge>
  );
}

const resultMode = (item: PlanItem) => item.result_mode ?? (item.auto_measurable || item.verification_source ? "auto" : "manual");
const modeLabel = (item: PlanItem) => resultMode(item) === "auto" ? "Auto" : "Manual";
const hasImpactEstimate = (i: PlanItem) => i.section !== "manual" || Boolean(i.score_breakdown?.formula);

function affectedUrls(item: PlanItem): string {
  const suggestions = item.suggestions ?? {};
  const pages = Array.isArray(suggestions.pages) ? suggestions.pages : [];
  const verifiedPages = Array.isArray(suggestions.verification_urls) ? suggestions.verification_urls : [];
  const urls = [...(item.target_urls ?? []), ...verifiedPages, suggestions.page, ...pages.map(p => typeof p === "string" ? p : p?.url ?? p?.page)];
  return [...new Set(urls.filter((url): url is string => typeof url === "string" && url.length > 0))].join("\n");
}

const PLAN_COLUMNS: CsvColumn<PlanItem>[] = [
  { key: "code", label: "Code", value: i => i.code },
  { key: "title", label: "Title", value: i => i.title },
  { key: "website", label: "Website", value: i => i.website },
  { key: "frequency", label: "Frequency", value: frequencyLabel },
  { key: "category", label: "Category", value: categoryLabel },
  { key: "status", label: "Status", value: i => taskStatus(i).label },
  { key: "mode", label: "Result mode", value: modeLabel },
  { key: "verified", label: "Verified at", value: i => completionEvidence(i)?.at },
  { key: "evidence", label: "Verification evidence", value: i => completionEvidence(i)?.evidence },
  { key: "developer", label: "Website code fix", value: i => i.developer ? "Yes" : "No" },
  { key: "assignee", label: "Assignee", value: i => i.assignee?.name || i.assignee?.email },
  { key: "impact", label: "Impact", value: i => hasImpactEstimate(i) ? i.impact : null },
  { key: "why", label: "Description", value: i => i.why },
  { key: "steps", label: "Steps", value: i => i.steps?.join("\n") },
  { key: "urls", label: "Affected URLs", value: affectedUrls },
  { key: "keywords", label: "Target keywords", value: i => i.target_keywords?.join("\n") },
  { key: "note", label: "Note", value: i => i.note },
];

function CodeFixesRedirect() {
  const brandPath = useBrandPath();
  const [params] = useSearchParams();
  const next = new URLSearchParams(params);
  if (next.get("item") === "developer-fixes") next.delete("item");
  next.delete("codeFixes");
  return <Navigate replace to={{ pathname: brandPath("/plan"), search: next.toString() }} />;
}

/** The code identifies the task type. Links and row selection use the UUID. */
function TaskCode({ n }: { n: number | null }) {
  return <span title={n != null ? `Task code #${n}` : undefined} className="flex h-7 min-w-[1.75rem] shrink-0 items-center justify-center rounded-md bg-muted px-1.5 text-xs font-medium tabular-nums text-muted-foreground">{n != null ? `#${n}` : "—"}</span>;
}


/** In-app destinations referenced in "how to do it" steps, e.g. "SEO Performance → Run crawl & audit".
 *  Tabs are URL-addressable, so each reference can point at the exact tab. */
const APP_PAGES: { label: string; route: (step: string) => string }[] = [
  { label: "GEO AI Visibility", route: (s) => (/prompt/i.test(s) ? "/geo/prompts" : "/geo/visibility") },
  { label: "Growth Opportunities", route: () => "/opportunities/opportunities" },
  { label: "Overview", route: () => "/overview" },
  { label: "Growth Plan", route: () => "/plan" },
  { label: "Brand Monitoring", route: () => "/brand/mentions" },
  { label: "Brand Intelligence", route: () => "/brand/mentions" },
  { label: "SEO Performance", route: (s) => (/search console|search performance|property|sync/i.test(s) ? "/seo/search-performance"
      : /lighthouse|page performance|core web vitals/i.test(s) ? "/seo/page-performance" : "/seo/audit-and-pages") },
  { label: "SEO Intelligence", route: (s) => (/search console|search performance|property|sync/i.test(s) ? "/seo/search-performance"
      : /lighthouse|page performance|core web vitals/i.test(s) ? "/seo/page-performance" : "/seo/audit-and-pages") },
  { label: "Connections", route: () => integrationPaths.accounts },
  { label: "Integrations", route: () => integrationPaths.accounts },
  { label: "Account settings", route: () => "/account" },
  { label: "Account", route: () => "/account" },
  { label: "Competitors", route: (s) => (/change/i.test(s) ? "/competitors/page-changes" : "/competitors/competitors") },
  { label: "Settings", route: () => "/settings" },
];
const BARE_LINKS: Record<string, string> = {
  "business.google.com": "https://business.google.com",
  "opengraph.xyz": "https://www.opengraph.xyz",
  "search.google.com": "https://search.google.com/test/rich-results",
};
const URL_RE = new RegExp(`(https?://[^\\s)]+|${Object.keys(BARE_LINKS).join("|").replace(/\./g, "\\.")})`, "g");

// Markdown handles URLs and code first. Only add navigation to ordinary prose.
function stepLinks(text: string, step: string) {
  const nodes: React.ReactNode[] = [];
  let key = 0;

  const pushWithAppLinks = (chunk: string) => {
    // Older saved plans reference the former page name.
    const oldResultsPage = /website analytics|import.*csv/i.test(step) ? "Overview" : "Growth Plan";
    chunk = chunk.replace(/Integrations → Connected accounts|Account settings → Website data sources/g, "Integrations → Website data sources")
      .replace(/\bConfigurations\b/g, "Providers").replace(/\bActions & Results\b/g, oldResultsPage)
      .replace(/^(Results)\b|\bResults(?=\s*(?:→|->))/g, oldResultsPage)
      .replace(/\b(in|under|open|see) Results\b/g, `$1 ${oldResultsPage}`);
    // Accept a page name only where it is used as a destination: "Page → …", at the start of the step,
    // or after a preposition ("under Settings"). Never inside ordinary prose.
    type Hit = { start: number; end: number; label: string; to: string };
    const hits: Hit[] = [];
    for (const page of APP_PAGES) {
      const re = new RegExp(`(^|\\b(?:under|from|in|on|at|to|via|open|see|the)\\s+)(${page.label.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})(\\s*(?:→|->)|\\b)`, "gi");
      for (const m of chunk.matchAll(re)) {
        const at = (m.index ?? 0) + (m[1]?.length ?? 0);
        const isDestination = Boolean(m[3]?.trim()) || (m[1] ?? "").length > 0 || at === 0;
        if (isDestination) hits.push({ start: at, end: at + m[2].length, label: m[2], to: page.route(step) });
      }
    }
    hits.sort((a, b) => a.start - b.start);
    let cursor = 0;
    for (const hit of hits) {
      if (hit.start < cursor) continue; // skip overlapping matches
      if (hit.start > cursor) nodes.push(<span key={key++}>{chunk.slice(cursor, hit.start)}</span>);
      nodes.push(<Link key={key++} to={hit.to} className="text-primary font-medium hover:underline">{hit.label}</Link>);
      cursor = hit.end;
    }
    if (cursor < chunk.length) nodes.push(<span key={key++}>{chunk.slice(cursor)}</span>);
  };

  let last = 0;
  for (const m of text.matchAll(URL_RE)) {
    const at = m.index ?? 0;
    if (at > last) pushWithAppLinks(text.slice(last, at));
    const raw = m[0];
    nodes.push(<a key={key++} href={BARE_LINKS[raw] ?? raw} target="_blank" rel="noreferrer" className="text-primary hover:underline break-all">{raw}</a>);
    last = at + raw.length;
  }
  if (last < text.length) pushWithAppLinks(text.slice(last));
  return <>{nodes}</>;
}

const taskComponents: Components = {
  a: ({ href, children, title }) => href
    ? <a href={href} title={title} target="_blank" rel="noreferrer" className="hover:underline">{children}</a>
    : <>{children}</>,
  // Evidence can come from crawled pages. Never fetch embedded images.
  img: ({ alt }) => <>{alt}</>,
};

function TaskText({ text, step = false }: { text: string; step?: boolean }) {
  const linkProse = (children: ReactNode) => Children.map(children, child =>
    typeof child === "string" ? stepLinks(child, text) : child);
  const components: Components = step ? {
    ...taskComponents,
    p: ({ children }) => <p>{linkProse(children)}</p>,
    li: ({ children, className }) => <li className={className}>{linkProse(children)}</li>,
  } : taskComponents;
  return <MarkdownText text={text} components={components} showHtmlExamples />;
}

export function PlanPage() {
  const { canEdit } = useBrandAccess();
  const pid = useBrandId();
  const qc = useQueryClient();
  const { data, isLoading, error } = usePlan(pid);
  const generate = useMutation({ mutationFn: () => api.post<Job>(`/brands/${pid}/plan/generate`), onSuccess: () => { qc.invalidateQueries({ queryKey: ["jobs"] }); setTimeout(() => qc.invalidateQueries({ queryKey: ["plan", pid] }), 6000); } });
  const extraFilters = useColumnFilters<PlanItem>();
  const [frequency, setFrequency] = useState("");
  const [category, setCategory] = useState("");
  const [mode, setMode] = useState("");
  const [mineOnly, setMineOnly] = useState(false);
  const [q, setQ] = useState("");
  const sort = useNumericSort<PlanItem>({
    code: item => item.code, impact: item => hasImpactEstimate(item) ? item.impact : null,
  }, { key: "code", direction: "ascending" });
  // Selection lives in the URL (?item=<id>) so clicking a task navigates to it — shareable, and the back button
  // returns to the previous task or the list.
  const [searchParams, setSearchParams] = useSearchParams();
  const selectedId = searchParams.get("item");
  const location = useLocation();
  const statusF = searchParams.get("status") ?? "open";
  const setStatusF = (status: string) => setSearchParams(prev => {
    const next = new URLSearchParams(prev);
    if (status === "open") next.delete("status"); else next.set("status", status);
    return next;
  }, { replace: true });
  const openItem = (id: string) => {
    const next = new URLSearchParams(searchParams);
    next.set("item", id);
    setSearchParams(next, { state: { fromTaskList: true }, preventScrollReset: true });
  };
  const closeItem = () => {
    if (location.state?.fromTaskList) {
      navigate(-1);
    } else {
      const next = new URLSearchParams(searchParams);
      next.delete("item");
      setSearchParams(next, { replace: true, preventScrollReset: true });
    }
  };
  const navigate = useNavigate();
  const brandPath = useBrandPath();
  const me = useAppStore((st) => st.user);
  if (selectedId === "developer-fixes" || searchParams.has("codeFixes")) return <CodeFixesRedirect />;
  if (isLoading) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  if (!data) return null;
  const s = data.summary;
  const all = allPlanItems(data);
  const empty = all.length === 0;
  const selectedItem = all.find(i => i.id === (data?.merged_items?.[selectedId ?? ""] ?? selectedId));
  const isOpen = (i: PlanItem) => i.section === "routine" ? i.status !== "skipped" : (i.status === "todo" || i.status === "in_progress");
  const isDone = (i: PlanItem) => i.section === "routine" ? (i.completions?.length ?? 0) > 0 : i.status === "done";
  const categories = Array.from(new Set(all.map(categoryKey).filter(Boolean))).sort();
  const passes = (i: PlanItem) => {
    if (mode && resultMode(i) !== mode) return false;
    const cadence = frequencyKey(i);
    if (frequency && (frequency === "recurring" ? cadence === "once" : cadence !== frequency)) return false;
    if (category && categoryKey(i) !== category) return false;
    if (mineOnly && (!me?.id || i.assignee_id !== me.id)) return false;
    if (statusF === "open" && !isOpen(i)) return false;
    if (statusF === "done" && !isDone(i)) return false;
    if (extraFilters.values.code && !matchesCode(i, extraFilters.values.code, true)) return false;
    if (!matchesTask(i, q)) return false;
    return true;
  };
  const filtered = extraFilters.apply(all.filter(passes), {
    impact: i => hasImpactEstimate(i) ? Math.round(i.impact) : "—",
  });
  const rows = sort.apply(filtered, (a, b) => (a.code ?? Number.MAX_SAFE_INTEGER) - (b.code ?? Number.MAX_SAFE_INTEGER));
  const openCount = all.filter(isOpen).length;
  const doneCount = all.filter(isDone).length;
  const cards = [
    { show: true, label: "To do", value: openCount, hint: "Open tasks and active routines.", onSelect: () => { setFrequency(""); setStatusF("open"); } },
    { show: true, label: "Completed", value: doneCount, hint: "Items finished and routines logged.", onSelect: () => { setFrequency(""); setStatusF("done"); } },
    { show: true, label: "Total", value: all.length, hint: "Every item in the plan.", onSelect: () => { setFrequency(""); setCategory(""); setMode(""); setMineOnly(false); setQ(""); extraFilters.clear(); setSearchParams({ status: "all" }, { replace: true }); } },
  ].filter((c) => c.show);

  return (
    <RowSelection rows={rows} rowKey={r => r.id}><div>
      <PageHeader
        title="Your growth plan"
        info="Work through recommended tasks or add your own. Open a task to see its evidence, completion and measured results."
        actions={<>
          <Link to="/plan/activity" className={buttonVariants({ size: "sm", variant: "outline" })}>
            <History aria-hidden="true" className="h-4 w-4" /> Activity
          </Link>
          {canEdit && <>
            <AddPlanTask key={pid} pid={pid} onCreated={openItem} />
            <Button type="button" size="sm" variant="outline" onClick={() => generate.mutate()} disabled={generate.isPending}
              data-tooltip="Rebuild the plan from your latest data">
              <RefreshCw aria-hidden="true" className={cn("h-4 w-4", generate.isPending && "animate-spin")} /> Refresh plan
            </Button>
          </>}
        </>}
      />
      <ErrorBox error={generate.error} />
      {generate.isSuccess && <div className="mb-4 rounded-md border border-sky-200 bg-sky-50 px-3 py-2 text-sm text-sky-900 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-200">Rebuilding your plan…</div>}

      <div className={cn("workspace-metrics grid grid-cols-2 gap-3 mb-6", STAT_COLS[cards.length] ?? "lg:grid-cols-5")}>
        {cards.map((c) => <Stat key={c.label} label={c.label} value={c.value} hint={c.hint} onSelect={c.onSelect} />)}
      </div>

      {!empty && <div className="mb-3 flex flex-wrap items-center gap-2">
        {me && <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={mineOnly} onChange={e => setMineOnly(e.target.checked)} /> Only mine
        </label>}
        <div className="ml-auto flex max-w-full flex-wrap items-center gap-1">
          <CsvExportButton filename="growth-plan.csv" rows={rows} columns={PLAN_COLUMNS}
            actions={canEdit ? [
              { label: "Mark complete", allowed: i => !i.verification_source && (!isDone(i) || i.section === "routine"), run: async i => { await api.post(`/brands/${pid}/plan/items/${i.id}/complete`, {}); await refreshPlan(qc, pid); } },
              { label: "Skip", allowed: i => i.status !== "skipped", run: async i => { await api.post(`/brands/${pid}/plan/items/${i.id}/status`, { status: "skipped" }); await refreshPlan(qc, pid); } },
            ] : []} />
        </div>
      </div>}
      {empty ? (
        <EmptyState title="No plan yet">{canEdit ? "Add a task or refresh the plan to generate recommendations from your data." : "Tasks will appear here when your team creates or generates a plan."}</EmptyState>
      ) : (
        <Table containerClassName="rounded-md border">
          <THead><TR><TH className="w-10"><SelectAllRows /></TH>
            {sort.header("code", "Code", extraFilters.control("code", "Code"))}
            <TH>Task <HeaderFilter column="Task" active={!!q} onClear={() => setQ("")}>
              <SearchBox placeholder="Search tasks or code…" value={q} onSearch={setQ} />
            </HeaderFilter></TH>
            <TH>Frequency <HeaderFilter column="Frequency" active={!!frequency} onClear={() => setFrequency("")}>
              <Select aria-label="Frequency" value={frequency} onChange={e => setFrequency(e.target.value)}>
                <option value="">All</option><option value="recurring">Recurring</option>
                {Object.entries(FREQUENCY_LABEL).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </Select>
            </HeaderFilter></TH>
            <TH>Category <HeaderFilter column="Category" active={!!category} onClear={() => setCategory("")}>
              <Select aria-label="Category" value={category} onChange={e => setCategory(e.target.value)}>
                <option value="">All</option>
                {categories.map(c => <option key={c} value={c}>{c}xx · {CATEGORY_LABEL[c]}</option>)}
              </Select>
            </HeaderFilter></TH>
            <TH>Status <HeaderFilter column="Status" active={statusF !== "all"} onClear={() => setStatusF("all")}>
              <Select aria-label="Status" value={statusF} onChange={e => setStatusF(e.target.value)}>
                <option value="all">All</option><option value="open">Open</option><option value="done">Completed</option>
              </Select>
            </HeaderFilter></TH>
            <TH>Result mode <HeaderFilter column="Result mode" active={!!mode} onClear={() => setMode("")}>
              <Select aria-label="Result mode" value={mode} onChange={e => setMode(e.target.value)}>
                <option value="">All</option><option value="auto">Auto</option><option value="manual">Manual</option>
              </Select>
            </HeaderFilter></TH>
            {sort.header("impact", "Impact", extraFilters.control("impact", "Impact"), "text-right", "descending")}
          </TR></THead>
          <TBody>
            {rows.length === 0
              ? <TR><TD colSpan={8} className="py-6 text-center text-sm text-muted-foreground">No tasks match these filters.</TD></TR>
              : rows.map((i) => <Item key={i.id} item={i} onSelect={openItem} />)}
          </TBody>
        </Table>
      )}
      <Dialog open={!!selectedItem} onOpenChange={open => { if (!open) closeItem(); }}>
        {selectedItem && <DialogContent drawer title={selectedItem.title}
          onCloseAutoFocus={e => {
            e.preventDefault();
            document.getElementById(`open-task-${selectedItem.id}`)?.focus({ preventScroll: true });
          }}
          headerAction={<Button size="icon" variant="outline" className="h-8 w-8 shrink-0" aria-label="Expand" data-tooltip="Expand" onClick={() => navigate(brandPath(`/plan/${selectedItem.id}`))}>
            <Maximize2 className="h-3.5 w-3.5" aria-hidden="true" />
          </Button>}>
          <ItemDetail key={selectedItem.id} drawer item={selectedItem} pid={pid} members={data.members} schedules={data.result_schedules} onDeleted={closeItem} />
        </DialogContent>}
      </Dialog>
      {s.last_generated_at && <p className="mt-8 text-xs text-muted-foreground">Plan last rebuilt <TimeAgo value={s.last_generated_at} />.</p>}
    </div></RowSelection>
  );
}

const STAT_COLS: Record<number, string> = { 1: "lg:grid-cols-1", 2: "lg:grid-cols-2", 3: "lg:grid-cols-3", 4: "lg:grid-cols-4", 5: "lg:grid-cols-5" };

function Stat({ label, value, hint, onSelect }: { label: string; value: number; hint: string; onSelect: () => void }) {
  return (
    <Card className="cursor-pointer transition-colors hover:border-primary/50 hover:bg-slate-50 dark:hover:bg-slate-800/50" onClick={onSelect}>
      <CardContent className="pt-5">
        <div className="text-xs font-medium text-muted-foreground flex items-center gap-1">{label}<InfoHint>{hint}</InfoHint></div>
        <div className="mt-1 text-3xl font-semibold tabular-nums">{value}</div>
      </CardContent>
    </Card>
  );
}

/** Each row opens its task in the drawer. The title also works as a keyboard trigger. */
function Item({ item, onSelect }: { item: PlanItem; onSelect: (id: string) => void }) {
  const routine = item.section === "routine";
  const done = item.status === "done";
  return (
    <TR className={cn("cursor-pointer align-top", done && "opacity-60", item.due && routine && "bg-primary/5")} onClick={() => onSelect(item.id)}><TD><SelectRow row={item} label={item.title} /></TD>
      <TD className="whitespace-nowrap"><TaskCode n={item.code} /></TD>
      <TD>
        <button id={`open-task-${item.id}`} type="button" aria-haspopup="dialog" className="text-left font-medium hover:underline">{item.title}</button>
        {item.website && <div className="text-xs text-muted-foreground">{item.website}</div>}
      </TD>
      <TD className="whitespace-nowrap text-xs text-muted-foreground">
        <Badge variant={routine && item.due ? "info" : "outline"}>{frequencyLabel(item)}</Badge>
      </TD>
      <TD className="whitespace-nowrap text-xs text-muted-foreground">{categoryLabel(item)}</TD>
      <TD><TaskStatusBadge item={item} /></TD>
      <TD><Badge variant={resultMode(item) === "auto" ? "info" : "muted"}>{modeLabel(item)}</Badge></TD>
      <TD className="whitespace-nowrap text-right align-middle text-lg font-semibold tabular-nums text-primary">{hasImpactEstimate(item) ? Math.round(item.impact) : <span className="text-muted-foreground" data-tooltip="Impact has not been estimated">—</span>}</TD>
    </TR>
  );
}

/** The dedicated page for one plan item — its full "working": why, steps, evidence and the controls to do it. */
export function PlanItemPage() {
  const pid = useBrandId();
  const { itemId } = useParams<{ itemId: string }>();
  const navigate = useNavigate();
  const brandPath = useBrandPath();
  const { data, isLoading, error } = usePlan(pid);
  if (itemId === "developer-fixes") return <CodeFixesRedirect />;
  if (isLoading) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  const all = data ? allPlanItems(data) : [];
  const item = all.find(i => i.id === (data?.merged_items?.[itemId ?? ""] ?? itemId));
  const back = <Link to="/plan" className="mb-4 inline-flex items-center gap-1 text-sm text-primary hover:underline"><ChevronLeft className="h-4 w-4" /> Back to plan</Link>;
  if (!item) return <div>{back}<EmptyState title="Task not found">It may have been completed or rebuilt. <Link className="text-primary underline" to="/plan">Open the plan</Link>.</EmptyState></div>;
  return (
    <div>
      {back}
      <ItemDetail key={item.id} item={item} pid={pid} members={data!.members} schedules={data?.result_schedules} onDeleted={() => navigate(brandPath("/plan"), { replace: true })} />
    </div>
  );
}

/** Task details are shared by the full page and the drawer. */
type ItemDetailProps = { item: PlanItem; pid: string; members: Plan["members"]; schedules?: ResultSchedules; onDeleted: () => void };

function ItemDetail({ item, pid, members, schedules, onDeleted, drawer = false }: ItemDetailProps & { drawer?: boolean }) {
  const { canEdit } = useBrandAccess();
  const qc = useQueryClient();
  const recheck = useTaskRecheck(item, pid, canEdit, () => refreshPlan(qc, pid));
  return (
    <div className="max-w-3xl [container-type:inline-size]">
      <section aria-label="Task overview" className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="flex min-w-0 flex-[1_1_15rem] items-start gap-2">
          <TaskCode n={item.code} />
          <div className="min-w-0 space-y-2">
            {!drawer && <h1 className="text-xl font-semibold [overflow-wrap:anywhere]">{item.title}</h1>}
            <div className="flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
              <Badge variant="muted">{frequencyLabel(item)}</Badge>
              <Badge variant="muted">{categoryLabel(item)}</Badge>
              <Link to={`/plan/activity?item=${item.id}`} className="inline-flex shrink-0 items-center gap-1 text-primary hover:underline">
                <History aria-hidden="true" className="h-3.5 w-3.5" /> Task activity
              </Link>
              {item.origin === "ai" && <span>Added by the AI analyst</span>}
              {item.section === "routine" && item.completions?.length > 0 && (
                <span>{item.completions.length} {item.completions.length === 1 ? "completion" : "completions"}</span>
              )}
              {item.website && <span className="[overflow-wrap:anywhere]">{item.website}</span>}
            </div>
          </div>
        </div>
        <div className="task-status-impact ml-auto flex items-center gap-3">
          <TaskStatusBadge item={item} action={recheck.button} />
          {hasImpactEstimate(item) && <InfoHint hover label={`Impact score ${Math.round(item.impact)} out of 100`}
            icon={Math.round(item.impact)} tone="cursor-help rounded text-2xl font-semibold tabular-nums text-primary focus-visible:ring-2 focus-visible:ring-ring">
            <span className="mb-1 block font-semibold text-foreground">Impact score · {Math.round(item.impact)}/100</span>
            Higher scores mean a greater expected benefit for your business.
            {item.score_breakdown?.effort_factor != null && <span className="mt-2 block">
              Priority {item.priority} = impact {Math.round(item.impact)} × confidence {fmtPct(item.confidence, 0)} × effort factor {item.score_breakdown.effort_factor}
            </span>}
          </InfoHint>}
        </div>
        {recheck.feedback && <div className="w-full">{recheck.feedback}</div>}
      </section>
      <ItemWorking item={item} pid={pid} members={members} schedules={schedules} onDeleted={onDeleted} />
    </div>
  );
}

/** Keep primary actions in reach even in a narrow, resized drawer. */
function SecondaryTaskActions({ children }: { children: ReactNode }) {
  const actions = Children.toArray(children);
  if (!actions.length) return null;
  return <>
    <div className="task-secondary items-center gap-1">{actions}</div>
    <Popover.Root>
      <Popover.Trigger asChild>
        <Button type="button" variant="ghost" size="icon" className="task-more h-8 w-8 shrink-0" aria-label="More task actions">
          <Ellipsis aria-hidden="true" className="h-4 w-4" />
        </Button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content align="end" sideOffset={4} collisionPadding={8} aria-label="More task actions"
          className="z-50 grid min-w-40 gap-1 rounded-md border bg-card p-1 shadow-md [&>button]:justify-start">
          {actions.map((action, i) => <Popover.Close key={i} asChild>{action}</Popover.Close>)}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  </>;
}

function ItemWorking({ item, pid, members, schedules, onDeleted }: ItemDetailProps) {
  const { canEdit } = useBrandAccess();
  const routine = item.section === "routine";
  const qc = useQueryClient();
  const noteId = useId();
  const [noteOpen, setNoteOpen] = useState(false);
  const [draft, setDraft] = useState<string | null>(null);
  const refresh = () => refreshPlan(qc, pid);
  const resetNote = () => { setDraft(null); setNoteOpen(false); };
  const saved = () => { resetNote(); return refresh(); };
  const complete = useMutation({
    mutationFn: () => api.post<PlanItem>(`/brands/${pid}/plan/items/${item.id}/complete`, { note: draft?.trim() || null }),
    onSuccess: saved,
  });
  const status = useMutation({
    mutationFn: (st: string) => api.post<PlanItem>(`/brands/${pid}/plan/items/${item.id}/status`, { status: st, note: draft?.trim() || undefined }),
    onSuccess: saved,
  });
  const assign = useMutation({ mutationFn: (userId: string | null) => api.post<PlanItem>(`/brands/${pid}/plan/items/${item.id}/assign`, { user_id: userId }), onSuccess: refresh });
  const uncomplete = useMutation({ mutationFn: () => api.post<PlanItem>(`/brands/${pid}/plan/items/${item.id}/uncomplete`, {}), onSuccess: saved });
  const remove = useMutation({
    mutationFn: () => api.delete(`/brands/${pid}/plan/items/${item.id}`),
    onSuccess: async () => { onDeleted(); await refresh(); },
  });
  const manualResult = resultMode(item) === "manual" && !routine;
  const saveResult = useMutation({
    mutationFn: (text: string) => api.put<PlanItem>(`/brands/${pid}/plan/items/${item.id}/manual-result`, { note: text }),
    onSuccess: saved,
  });
  const writable = ["content", "video", "community", "backlinks", "ai_visibility", "brand"].includes(item.category);
  const done = item.status === "done";
  const sugg = item.suggestions || {};
  const journey = item.key === "business:closed_loop";
  const editResult = canEdit && done && manualResult;
  const canAddNote = canEdit && !done && !item.verification_source;
  const recorded = routine ? item.completions?.at(-1)?.note ?? item.note : item.note;
  const noteLabel = editResult ? (item.note ? "Edit result" : "Add result") : "Result note";
  const noteValue = draft ?? (editResult ? item.note ?? "" : "");
  return (
    <div className="space-y-4 text-sm">
      <TaskSummary text={item.summary || item.why} />
      {!journey && sugg.page && !sugg.pages && <div className="!mt-1 text-xs"><PathLink url={String(sugg.page)} showHost /></div>}
      {journey ? <JourneyReview item={item} pid={pid} canEdit={canEdit} />
        : <PlanItemResults item={item} pid={pid} schedules={schedules} />}
      {item.section === "manual" && !done && (item.target_urls?.length > 0 || item.target_keywords?.length > 0) && (
        <p className="text-xs text-muted-foreground [overflow-wrap:anywhere]">Targets · {[...item.target_urls, ...item.target_keywords].join(", ")}</p>
      )}
      {!journey && <TaskDetails item={item} />}
      {item.key === "strategy:paid_traffic" && <PaidTrafficPlatforms />}
      {item.source === "business:listings" && <details className="min-w-0">
        <summary className="cursor-pointer font-medium">Where to submit</summary>
        <DestinationsPanel pid={pid} />
      </details>}
      {!journey && <Suggestions s={sugg} />}
      {writable && <ContentPanel pid={pid} item={item} />}
      <div className="space-y-2 border-t pt-4">
        <div role="group" aria-label="Task actions" className="task-actions flex items-center gap-1.5">
          <Select aria-label="Assigned to" disabled={!canEdit || assign.isPending} className="h-8 min-w-0 max-w-44 flex-1 truncate text-xs"
            value={item.assignee_id ?? ""} onChange={e => assign.mutate(e.target.value || null)}>
            <option value="">Assigned to</option>
            {members.map(m => <option key={m.id} value={m.id}>{m.name || m.email}</option>)}
          </Select>
          {(canAddNote || editResult || recorded) && (
            <Button type="button" size="sm" variant="ghost" aria-label={noteLabel} aria-expanded={noteOpen}
              aria-controls={noteOpen ? noteId : undefined} data-tooltip={noteLabel}
              className={cn("task-note-button gap-1.5 px-2", (noteOpen || draft?.trim() || recorded) && "bg-muted text-primary")}
              onClick={() => setNoteOpen(open => !open)}>
              <StickyNote aria-hidden="true" className="h-4 w-4" /><span>{noteLabel}</span>
            </Button>
          )}
          {canEdit && <>
            {routine ? <Button size="sm" onClick={() => complete.mutate()} disabled={complete.isPending}>Mark done today</Button>
             : item.verification_source ? null
             : done ? <Button size="sm" variant="outline" onClick={() => uncomplete.mutate()} disabled={uncomplete.isPending}><Undo2 className="h-3.5 w-3.5" /> Undo</Button>
             : <Button size="sm" onClick={() => status.mutate("done")} disabled={status.isPending}>Mark done</Button>}
            <SecondaryTaskActions>
              {routine && item.completions?.length > 0 && <Button size="sm" variant="outline" onClick={() => uncomplete.mutate()} disabled={uncomplete.isPending} data-tooltip="Remove the most recent entry and restore the previous due date"><Undo2 className="h-3.5 w-3.5" /> Undo last</Button>}
              {!journey && !routine && item.status === "todo" && <Button size="sm" variant="outline" onClick={() => status.mutate("in_progress")} disabled={status.isPending}>Start task</Button>}
              {item.status === "skipped" ? <Button size="sm" variant="outline" onClick={() => status.mutate("todo")} disabled={status.isPending}>Reopen</Button>
                : !done && <Button size="sm" variant="ghost" onClick={() => status.mutate("skipped")} disabled={status.isPending}>{journey ? "Skip" : "Not relevant"}</Button>}
              {item.section === "manual" && <Button size="sm" variant="ghost" className="task-remove gap-1.5 px-2 text-red-700 dark:text-red-300"
                aria-label="Remove task" data-tooltip="Remove task" disabled={remove.isPending}
                onClick={() => { if (window.confirm(`Remove “${item.title}” and its recorded results?`)) remove.mutate(); }}>
                <Trash2 aria-hidden="true" className="h-4 w-4" /><span>Remove task</span>
              </Button>}
            </SecondaryTaskActions>
          </>}
        </div>
        {noteOpen && <div id={noteId} className="space-y-2">
          {recorded && !editResult && <p className="whitespace-pre-wrap break-words">
            {canAddNote && <span className="text-muted-foreground">{routine ? "Last result" : "Saved note"} · </span>}{recorded}
          </p>}
          {(canAddNote || editResult) && <Textarea autoFocus rows={2} aria-label={editResult ? "Result note" : "Result note (optional)"}
            className="min-h-16" placeholder={routine ? "What did you do? (link, title…)" : "Result note (optional)"}
            value={noteValue} onChange={e => setDraft(e.target.value)} />}
          {editResult && <div className="flex gap-2">
            <Button size="sm" disabled={saveResult.isPending || !noteValue.trim()} onClick={() => saveResult.mutate(noteValue.trim())}>Save result</Button>
            <Button size="sm" variant="ghost" disabled={saveResult.isPending} onClick={resetNote}>Cancel</Button>
          </div>}
          <ErrorBox error={saveResult.error} />
        </div>}
        <ErrorBox error={assign.error || complete.error || status.error || uncomplete.error || remove.error} />
      </div>
    </div>
  );
}

interface Destination { slug: string; name: string; type: string; website_url: string | null; submission_url: string | null; logo_url: string | null; description: string | null; audience: string | null; pricing: string | null; pricing_note: string | null; link_type: string | null; domain_rating: number | null; monthly_traffic: number | null; categories: string[]; subreddit: any }
interface Listings { available: boolean; total: number; filtered?: boolean; matched_tags?: string[]; destinations: Destination[]; reddit: { count: number; subreddits: Destination[] }; audiences: string[] }

/** Recommended places to submit/claim a listing, synced from the awesome-submitlist dataset and matched to the
 *  brand by audience. Subreddits are collapsed into one expandable group. */
function DestinationsPanel({ pid }: { pid: string }) {
  const [audience, setAudience] = useState("");
  const [q, setQ] = useState("");
  const filters = useColumnFilters<Destination>();
  const sort = useNumericSort<Destination>({ rating: d => d.domain_rating });
  const [showReddit, setShowReddit] = useState(false);
  const params = new URLSearchParams();
  if (audience) params.set("audience", audience);
  if (q.trim()) params.set("q", q.trim());
  const { data, isLoading, isPlaceholderData } = useQuery({ queryKey: ["plan-listings", pid, audience, q], placeholderData: previous => previous, queryFn: () => api.get<Listings>(`/brands/${pid}/plan/listings?${params}`) });
  const fields = {
    place: (d: Destination) => [d.name, d.description],
    type: (d: Destination) => d.type, rating: (d: Destination) => d.domain_rating ?? "—", pricing: (d: Destination) => d.pricing ?? "—",
  };
  const places = sort.apply(filters.apply(isPlaceholderData ? [] : data?.destinations, fields));
  const subreddits = sort.apply(filters.apply(isPlaceholderData ? [] : data?.reddit.subreddits, fields));
  const destinations = [...places, ...subreddits];
  const link = (d: Destination) => d.submission_url || d.website_url || undefined;
  return (
    <div className="mt-3">
      {isLoading ? <Loading /> : !data?.available ? (
        <p className="text-xs text-muted-foreground">The submission list is waiting for its first sync.</p>
      ) : (
        <RowSelection rows={destinations} rowKey={d => d.slug}>
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <SearchBox placeholder="Search places…" value={q} onSearch={setQ} />
          <CsvExportButton filename="submission-destinations.csv" rows={destinations} columns={[
            { key: "name", label: "Place", value: d => d.name }, { key: "type", label: "Type", value: d => d.type },
            { key: "audience", label: "Audience", value: d => d.audience }, { key: "rating", label: "DR", value: d => d.domain_rating },
            { key: "pricing", label: "Pricing", value: d => d.pricing }, { key: "url", label: "URL", value: link },
          ]} />
        </div>
        <Table containerClassName="rounded-md border bg-white dark:bg-slate-900">
          <THead><TR><TH className="w-10"><SelectAllRows /></TH>
            <TH>Place {filters.control("place", "Place")}</TH>
            <TH>Type {filters.control("type", "Type")}</TH>
            <TH>Audience <HeaderFilter column="Audience" active={!!audience} onClear={() => setAudience("")}>
              <Select aria-label="Audience" value={audience} onChange={e => setAudience(e.target.value)}>
                <option value="">All</option>
                {data.audiences.map(a => <option key={a} value={a}>{a}</option>)}
              </Select>
            </HeaderFilter></TH>
            {sort.header("rating", "DR", filters.control("rating", "DR"), "text-right")}
            <TH>Pricing {filters.control("pricing", "Pricing")}</TH><TH /></TR></THead>
          <TBody>
            {!destinations.length && !isPlaceholderData && <TR><TD colSpan={7} className="text-center text-muted-foreground">No matching places.</TD></TR>}
            {places.map((d) => (
              <TR key={d.slug}><TD><SelectRow row={d} label={d.name} /></TD>
                <TD><div className="font-medium">{d.name}</div>{d.description && <div className="max-w-md truncate text-xs text-muted-foreground" data-tooltip={d.description}>{d.description}</div>}</TD>
                <TD className="whitespace-nowrap text-xs text-muted-foreground">{d.type}</TD>
                <TD className="max-w-xs text-xs text-muted-foreground"><span className="line-clamp-2" data-tooltip={d.audience ?? ""}>{d.audience ?? "—"}</span></TD>
                <TD className="text-right tabular-nums text-xs">{d.domain_rating ?? "—"}</TD>
                <TD className="whitespace-nowrap text-xs text-muted-foreground">{d.pricing ?? "—"}</TD>
                <TD className="text-right">{link(d) && <a className="inline-flex items-center gap-1 text-xs text-primary hover:underline" href={link(d)} target="_blank" rel="noreferrer">Submit <ExternalLink className="h-3 w-3" /></a>}</TD>
              </TR>
            ))}
            {subreddits.length > 0 && (
              <Fragment>
                <TR className="cursor-pointer" onClick={() => setShowReddit((v) => !v)}>
                  <TD colSpan={7}>
                    <div className="flex items-center gap-1.5 font-medium">
                      {showReddit ? <ChevronDown className="h-4 w-4 text-muted-foreground" /> : <ChevronRight className="h-4 w-4 text-muted-foreground" />}
                      Reddit communities <span className="text-muted-foreground">({filters.active ? subreddits.length : data.reddit.count})</span>
                    </div>
                  </TD>
                </TR>
                {showReddit && subreddits.map((d) => (
                  <TR key={d.slug} className="bg-slate-50/60 dark:bg-slate-800/40"><TD><SelectRow row={d} label={d.name} /></TD>
                    <TD className="pl-9"><div className="font-medium">{d.name}</div>{d.description && <div className="max-w-md truncate text-xs text-muted-foreground" data-tooltip={d.description}>{d.description}</div>}</TD>
                    <TD className="text-xs text-muted-foreground">subreddit</TD>
                    <TD className="max-w-xs text-xs text-muted-foreground"><span className="line-clamp-2" data-tooltip={d.audience ?? ""}>{d.audience ?? "—"}</span></TD>
                    <TD className="text-right tabular-nums text-xs">{d.domain_rating ?? "—"}</TD>
                    <TD className="text-xs text-muted-foreground">—</TD>
                    <TD className="text-right">{link(d) && <a className="inline-flex items-center gap-1 text-xs text-primary hover:underline" href={link(d)} target="_blank" rel="noreferrer">Open <ExternalLink className="h-3 w-3" /></a>}</TD>
                  </TR>
                ))}
              </Fragment>
            )}
          </TBody>
        </Table></RowSelection>
      )}
    </div>
  );
}

function TaskSummary({ text }: { text?: string }) {
  const [expanded, setExpanded] = useState(false);
  if (!text) return null;
  const long = text.length > 125 || text.split("\n").length > 2;
  const preview = text.split("\n", 2).join("\n").slice(0, 125).replace(/\s+\S*$/, "");
  return <p className="whitespace-pre-line text-muted-foreground [overflow-wrap:anywhere]">
    {long && !expanded ? preview + "…" : text}
    {long && <button type="button" className="ml-2 text-primary hover:underline" aria-expanded={expanded}
      onClick={() => setExpanded(!expanded)}>{expanded ? "Show less" : "Show more"}</button>}
  </p>;
}

function TaskDetails({ item }: { item: PlanItem }) {
  const ev = item.evidence || [];
  const explanation = item.summary && item.why !== item.summary ? item.why : null;
  const steps = item.quick_steps?.length ? item.quick_steps : item.steps ?? [];
  const originalSteps = item.quick_steps?.length ? item.steps ?? [] : [];
  const { success_criteria: criteria, measurement } = item.suggestions || {};
  const targets = item.section === "manual" && item.status !== "done" ? [] : [...(item.target_urls ?? []), ...(item.target_keywords ?? [])];
  const background = explanation || originalSteps?.length || ev.length || criteria?.length ||
    measurement || targets.length || item.affects?.length || item.original_title;
  const instructions = <ol className="mt-2 list-decimal space-y-1.5 pl-5">
    {steps.map((step, i) => <li key={i}><TaskText text={step} step /></li>)}
  </ol>;
  const heading = `How to do it (${steps.length} ${steps.length === 1 ? "step" : "steps"})`;
  return <>
    {steps.length > 0 && (item.quick_steps?.length ? (
      <section>
        <h2 className="font-medium">{heading}</h2>
        {instructions}
      </section>
    ) : (
      <details>
        <summary className="cursor-pointer font-medium">{heading}</summary>
        {instructions}
      </details>
    ))}
    {Boolean(background) && (
      <details className="text-xs [overflow-wrap:anywhere]">
        <summary className="cursor-pointer font-medium text-muted-foreground">Background and evidence</summary>
        <div className="mt-2 space-y-3">
          {item.original_title && <p className="font-medium">{item.original_title}</p>}
          {explanation && <div className="text-muted-foreground"><TaskText text={explanation} /></div>}
          {originalSteps?.length > 0 && <ol className="list-decimal space-y-1 pl-5">
            {originalSteps.map((step, i) => <li key={i}><TaskText text={step} step /></li>)}
          </ol>}
          {Array.isArray(criteria) && criteria.length > 0 && <div><b>Done when</b>
            <ul className="list-disc pl-5">{criteria.map((v: string, i: number) => <li key={i}><TaskText text={v} /></li>)}</ul></div>}
          {measurement && <div><b>How to measure</b><TaskText text={measurement} /></div>}
          {item.affects?.length > 0 && <p className="flex items-center gap-1 text-xs text-muted-foreground">
            <Target className="h-3 w-3" /> Related indices · {item.affects.map(a => a.label).join(", ")}</p>}
          {ev.length > 0 && (
            <div>
              <div className="font-medium mb-1">Evidence ({ev.length})</div>
              <ul className="space-y-1">{ev.map((e: any, i: number) => (
                <li key={i} className="py-1">
                  <div className="flex gap-2 items-center">
                    <Badge variant={e.measurement_type === "first_party" ? "success" : "muted"}>{String(e.measurement_type || "observed").replace("_", " ")}</Badge>
                    <span className="text-muted-foreground">{e.table} · {(e.record_ids || []).length} record(s)</span>
                  </div>
                  {e.summary && <div className="mt-1"><TaskText text={e.summary} /></div>}
                </li>))}</ul>
            </div>
          )}
          {targets.length > 0 && <p className="text-xs text-muted-foreground">Targets · {targets.join(", ")}</p>}
        </div>
      </details>
    )}
  </>;
}

function ContentPanel({ pid, item }: { pid: string; item: PlanItem }) {
  const { canEdit } = useBrandAccess();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const { data: usage } = useAccountUsage(open && hostedDashboard);
  const draftCost = usage?.credit_rates?.content;
  const insufficient = usage && draftCost != null && remaining(usage, "credits") < draftCost;
  const topics: string[] = (item.suggestions?.topics ?? []).map((t: any) => t.topic)
    .concat((item.suggestions?.prompts ?? []).map((p: any) => (typeof p === "string" ? p : p.prompt)))
    .filter(Boolean);
  const [form, setForm] = useState({ kind: item.category === "video" ? "video_script" : "article", channel: item.category === "video" ? "youtube_short" : "blog", topic: topics[0] ?? item.title, notes: "", provider_key: "" });
  const { data: writers } = useQuery({ queryKey: ["writers", pid], queryFn: () => api.get<{ writers: Writer[]; kinds: string[]; channels: string[] }>(`/brands/${pid}/content/writers`), enabled: open });
  const { data: drafts } = useQuery({ queryKey: ["drafts", pid, item.id], queryFn: () => api.get<ContentDraft[]>(`/brands/${pid}/content?plan_item_id=${item.id}`), refetchInterval: (q) => (q.state.data?.length ? false : 5000) });
  const generate = useMutation({
    mutationFn: () => api.post<Job>(`/brands/${pid}/content/generate`, { ...form, plan_item_id: item.id, provider_key: form.provider_key || null }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["jobs"] }); setTimeout(() => qc.invalidateQueries({ queryKey: ["drafts", pid, item.id] }), 8000); },
  });
  return (
    <RowSelection rows={drafts ?? []} rowKey={r => r.id}><div className="min-w-0">
      <div className="flex items-center justify-between">
        <div className="text-sm font-medium">AI drafts</div>
        {canEdit && <Button size="sm" variant="ghost" onClick={() => setOpen(!open)}><PenLine className="h-3 w-3" /> {open ? "Hide" : "Draft something"}</Button>}
      </div>
      {open && (
        <div className="mt-2 space-y-2">
          <div className="grid md:grid-cols-3 gap-2">
            <Select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value, channel: e.target.value === "video_script" ? "youtube_short" : e.target.value === "social_post" ? "linkedin" : "blog" })}>
              <option value="article">Article</option><option value="social_post">Social post</option><option value="video_script">Video script</option>
            </Select>
            <Select value={form.channel} onChange={(e) => setForm({ ...form, channel: e.target.value })}>
              {(writers?.channels ?? ["blog"]).map((c) => <option key={c} value={c}>{c.replace(/_/g, " ")}</option>)}
            </Select>
            <Select value={form.provider_key} onChange={(e) => setForm({ ...form, provider_key: e.target.value })}>
              <option value="">best available writer</option>
              {(writers?.writers ?? []).map((w) => <option key={w.provider_key} value={w.provider_key}>{w.display_name}{w.local ? " (local, open source)" : ""}{w.model ? ` · ${w.model}` : ""}</option>)}
            </Select>
          </div>
          {topics.length > 0 && (
            <Select value={form.topic} onChange={(e) => setForm({ ...form, topic: e.target.value })}>
              {topics.map((t) => <option key={t} value={t}>{t}</option>)}
            </Select>
          )}
          <Textarea readOnly={!canEdit} rows={2} placeholder="Anything specific to include? (optional)" value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
          {writers && writers.writers.length === 0 && <p className="text-xs text-amber-700 dark:text-amber-300">No AI provider configured. Ask your administrator to configure a writing model.</p>}
          <Button size="sm" onClick={() => generate.mutate()} disabled={generate.isPending || !form.topic || insufficient}><SparkIcon className="h-3 w-3" /> {generate.isPending ? "Writing…" : "Generate draft"}
            {draftCost != null && <> · {creditAmount(draftCost)}</>}
          </Button>
          {insufficient && <p role="status" className="text-xs text-destructive">You don’t have enough credits for this draft.</p>}
          {generate.isSuccess && <span className="ml-2 text-xs text-muted-foreground">Writing…</span>}
          <ErrorBox error={generate.error} />
        </div>
      )}
      {canEdit && !!drafts?.length && <><label className="inline-flex items-center gap-2 text-xs"><SelectAllRows />Select all</label> <BatchActions rows={drafts} actions={[
        { label: "Delete", confirm: true, run: async d => { await api.delete(`/brands/${pid}/content/${d.id}`); await qc.invalidateQueries({ queryKey: ["drafts", pid, item.id] }); } },
        { label: "Mark published", allowed: d => d.status !== "published", run: async d => { await api.patch(`/brands/${pid}/content/${d.id}`, { status: "published" }); await qc.invalidateQueries({ queryKey: ["drafts", pid, item.id] }); } },
      ]} /></>}
      {(drafts ?? []).length > 0 && <div className="mt-3 divide-y">{drafts!.map((d) => <DraftCard key={d.id} pid={pid} draft={d} itemId={item.id} />)}</div>}
    </div></RowSelection>
  );
}

function DraftCard({ pid, draft, itemId }: { pid: string; draft: ContentDraft; itemId: string }) {
  const { canEdit } = useBrandAccess();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [body, setBody] = useState(draft.body);
  const refresh = () => qc.invalidateQueries({ queryKey: ["drafts", pid, itemId] });
  const save = useMutation({ mutationFn: (b: Record<string, unknown>) => api.patch<ContentDraft>(`/brands/${pid}/content/${draft.id}`, b), onSuccess: refresh });
  const del = useMutation({ mutationFn: () => api.delete(`/brands/${pid}/content/${draft.id}`), onSuccess: refresh });
  const copy = (text: string) => navigator.clipboard?.writeText(text);
  const a = draft.assets || {};
  return (
    <div className="py-1">
      <div className="flex flex-wrap items-center gap-2"><SelectRow row={draft} label={draft.title || draft.topic} />
        <Badge variant="muted">{draft.kind.replace("_", " ")}</Badge>
        <Badge variant="outline">{draft.channel.replace("_", " ")}</Badge>
        <button className="font-medium text-sm text-left hover:underline flex-1 min-w-0 truncate" onClick={() => setOpen(!open)}>{draft.title || draft.topic}</button>
        <span className="text-xs text-muted-foreground">{draft.model}</span>
        <StatusBadge status={draft.status} />
      </div>
      {open && (
        <div className="mt-2 space-y-2 text-xs">
          {draft.evidence?.length > 0 && <p className="text-muted-foreground">Why this topic: {draft.evidence.map((e) => e.summary).join(" · ")}</p>}
          <Textarea readOnly={!canEdit} rows={10} className="font-mono text-xs" value={body} onChange={(e) => setBody(e.target.value)} />
          <div className="flex flex-wrap gap-1">
            <Button size="sm" variant="outline" onClick={() => copy(body)}>Copy text</Button>
            {canEdit && <Button size="sm" variant="outline" onClick={() => save.mutate({ body })} disabled={body === draft.body}>Save</Button>}
            {a.srt && <Button size="sm" variant="outline" onClick={() => copy(a.srt)}>Copy captions (SRT)</Button>}
            {canEdit && draft.status !== "published" && <Button size="sm" variant="ghost" onClick={() => save.mutate({ status: "published" })}>Mark published</Button>}
            {canEdit && <Button size="sm" variant="ghost" onClick={() => del.mutate()}>Delete</Button>}
          </div>
          {a.meta_description && <p><b>Meta description:</b> {a.meta_description}</p>}
          {a.key_takeaway && <p><b>Key takeaway:</b> {a.key_takeaway}</p>}
          {Array.isArray(a.posts) && a.posts.length > 1 && <div><b>Variants:</b>{a.posts.map((p: any, i: number) => <div key={i} className="mt-1 rounded bg-slate-50 dark:bg-slate-800/60 p-2"><div className="text-muted-foreground">{p.channel}</div>{p.text}</div>)}</div>}
          {Array.isArray(a.beats) && <div><b>Shot-by-shot:</b><ul className="list-disc pl-4">{a.beats.map((b: any, i: number) => <li key={i}><span className="text-muted-foreground">{b.t}</span> — say: {b.say} · show: {b.show}</li>)}</ul></div>}
          {Array.isArray(a.shot_list) && <p><b>Shots:</b> {a.shot_list.join(" · ")}</p>}
          {Array.isArray(a.hashtags) && <p><b>Hashtags:</b> {a.hashtags.join(" ")}</p>}
          {a.render_hint && <p className="text-muted-foreground">{a.render_hint}</p>}
          {a.warning && <p className="text-amber-700 dark:text-amber-300">{a.warning}</p>}
          <ErrorBox error={save.error || del.error} />
        </div>
      )}
    </div>
  );
}

/** A link that never widens its container: one line, ellipsis, full URL on hover. */
function PathLink({ url, showHost = false }: { url: string; showHost?: boolean }) {
  const shown = (showHost ? url : url.replace(/^https?:\/\/[^/]+/, "")) || "/";
  return (
    <a className="inline-block max-w-full truncate align-bottom text-primary hover:underline" href={url} target="_blank" rel="noreferrer" data-tooltip={url}>
      {shown}
    </a>
  );
}

interface JourneyPage { area: string; label?: string; stage: string; found: boolean; examples?: string[]; why?: string }
interface JourneyStep { id: string; label: string; checked: boolean }

function JourneyCheckbox({ step, pid, itemId, canEdit }: { step: JourneyStep; pid: string; itemId: string; canEdit: boolean }) {
  const qc = useQueryClient();
  const [pending, setPending] = useState<boolean | null>(null);
  const save = useMutation({
    mutationFn: (checked: boolean) => api.put<void>(`/brands/${pid}/plan/items/${itemId}/checks/${step.id}`, { checked }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["plan", pid] }),
    onSettled: () => setPending(null),
  });
  return <div>
    <label className={cn("flex items-start gap-2.5 py-1.5", canEdit && "cursor-pointer")}>
      <input type="checkbox" className="mt-0.5 h-4 w-4 shrink-0 accent-primary" disabled={!canEdit || pending !== null}
        checked={pending ?? step.checked} onChange={e => {
          setPending(e.target.checked);
          save.mutate(e.target.checked);
        }} />
      {step.label}
    </label>
    <ErrorBox error={save.error} />
  </div>;
}

function JourneyReview({ item, pid, canEdit }: {
  item: PlanItem; pid: string; canEdit: boolean;
}) {
  const { coverage = [], checklist = [], audit_at }: {
    coverage?: JourneyPage[]; checklist?: JourneyStep[]; audit_at?: string;
  } = item.suggestions;
  const { data: usage } = useAccountUsage(hostedDashboard && canEdit);
  const rate = usage?.credit_rates?.crawl_urls;
  const rows = [...coverage].sort((a, b) => Number(a.found) - Number(b.found));
  const text = rows.map(c => {
    const detail = c.found ? ["Found", ...(c.examples ?? [])].join(" · ") : ["Not found", c.why].filter(Boolean).join(" — ");
    return `${c.area} (${c.stage}) · ${detail}`;
  }).join("\n");
  return <>
    <section aria-label="Website coverage" className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-semibold">Website coverage</h2>
            <Badge variant="muted">{rows.filter(row => row.found).length}/{rows.length} found</Badge>
          </div>
          {audit_at && <p className="mt-1 text-xs text-muted-foreground">Last audit <time dateTime={audit_at}>{fmtDateTime(audit_at)}</time></p>}
        </div>
        <CopyButton text={text} label="Copy site findings" copiedLabel="Site findings copied" />
        {hostedDashboard && canEdit && <p className="w-full text-xs text-muted-foreground">
          {rate == null ? "Re-check uses normal website crawl credits." : `Re-check · ${creditAmount(rate)} per URL · 1 credit minimum`}
        </p>}
      </div>
      {rows.some(row => !row.found) && <p className="text-xs text-muted-foreground">
        Publish missing pages and link them from your footer.
      </p>}
      {rows.length ? <table className="w-full table-fixed text-left text-sm">
        <thead className="sr-only"><tr><th>Page</th><th>Status</th></tr></thead>
        <tbody>{rows.map(row => (
          <tr key={row.area} className="border-t">
            <th scope="row" className="pr-3 py-1.5 font-normal">{row.label ?? row.area}</th>
            <td className="py-1.5">
              {row.found ? <span className="flex min-w-0 items-center gap-1.5">
                <Check aria-hidden="true" className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
                {row.examples?.[0] ? <><span className="sr-only">Found </span><PathLink url={row.examples[0]} /></> : "Found"}
              </span> : <span className="inline-flex items-center gap-1.5 text-amber-700 dark:text-amber-400" data-tooltip={row.why}>
                <CircleAlert aria-hidden="true" className="h-3.5 w-3.5" /> Missing
              </span>}
            </td>
          </tr>
        ))}</tbody>
      </table> : <p className="text-xs text-muted-foreground">Run a website audit to check these pages.</p>}
    </section>
    <fieldset className="min-w-0">
      <legend className="mb-1 flex items-center gap-2 font-semibold">Manual checklist
        <Badge variant="muted">{checklist.filter(step => step.checked).length}/{checklist.length}</Badge>
      </legend>
      {checklist.map(step => <JourneyCheckbox key={step.id} step={step} pid={pid} itemId={item.id} canEdit={canEdit} />)}
    </fieldset>
  </>;
}

interface SearchSuggestion { query: string; page?: string; impressions?: number; position?: number; title_placeholder?: string }

function Suggestions({ s }: { s: Record<string, any> }) {
  const filters = useColumnFilters<SearchSuggestion>();
  const sort = useNumericSort<SearchSuggestion>({ impressions: q => q.impressions, position: q => q.position });
  const blocks: JSX.Element[] = [];
  const panel = (title: string, body: JSX.Element, key: string) => (
    <details key={key} className="min-w-0">
      <summary className="cursor-pointer font-medium">{title}</summary>
      <div className="mt-2 max-h-56 overflow-auto [overflow-wrap:anywhere]">{body}</div>
    </details>
  );
  if (Array.isArray(s.topics) && s.topics.length) {
    blocks.push(panel(`Topics (${s.topics.length})`, <div className="space-y-3">{s.topics.map((t: any, i: number) => (
      <div key={i} className="space-y-1">
        <div className="font-medium">{t.topic}</div>
        <div className="text-xs text-muted-foreground">{t.source}: {t.reason}</div>
        {(t.outline || t.script) && <ul className="mt-1 list-disc pl-4 text-xs text-muted-foreground">{(t.outline || t.script).map((o: string, n: number) => <li key={n}>{o}</li>)}</ul>}
        {t.page && <a className="text-xs text-primary hover:underline" href={t.page} target="_blank" rel="noreferrer">{t.page}</a>}
      </div>))}</div>, "topics"));
  }
  if (Array.isArray(s.queries) && s.queries.length) {
    const queries = sort.apply(filters.apply(s.queries, {
      query: q => q.query, page: q => q.page, impressions: q => q.impressions, position: q => q.position, title: q => q.title_placeholder ?? "—",
    }));
    blocks.push(panel(`Searches (${s.queries.length})`, <RowSelection rows={queries} rowKey={q => JSON.stringify([q.query, q.page])}>
      <CsvExportButton filename="plan-searches.csv" rows={queries} columns={[
        { key: "query", label: "Search", value: q => q.query }, { key: "page", label: "Page", value: q => q.page },
        { key: "impressions", label: "Impressions", value: q => q.impressions }, { key: "position", label: "Position", value: q => q.position },
        { key: "title", label: "New title idea", value: q => q.title_placeholder },
      ]} />
      <div className="overflow-auto"><table className="w-full text-xs"><thead className="sticky top-0 z-20 bg-white text-muted-foreground shadow-[0_1px_0_0_hsl(var(--border))] dark:bg-slate-900"><tr>
        <th className="w-10"><SelectAllRows /></th>
        <th className="text-left py-1">Search {filters.control("query", "Search")}</th>
        <th className="text-left">Page {filters.control("page", "Page")}</th>
        {sort.header("impressions", "Impr.", filters.control("impressions", "Impr."), "h-auto px-0 text-right")}
        {sort.header("position", "Pos.", filters.control("position", "Pos."), "h-auto px-0 text-right")}
        <th className="text-left pl-3">New title idea {filters.control("title", "New title idea")}</th>
      </tr></thead>
      <tbody>{!queries.length && <tr><td colSpan={6} className="py-2 text-center text-muted-foreground">No matching searches.</td></tr>}
        {queries.map((q, i) => <tr key={i} className="border-t"><td><SelectRow row={q} label={q.query} /></td><td className="py-1 pr-2">{q.query}</td><td className="max-w-[14rem] truncate"><a className="text-primary hover:underline" href={q.page} target="_blank" rel="noreferrer">{q.page?.replace(/^https?:\/\/[^/]+/, "")}</a></td><td className="text-right tabular-nums">{q.impressions}</td><td className="text-right tabular-nums">{q.position}</td><td className="pl-3 text-muted-foreground">{q.title_placeholder ?? "—"}</td></tr>)}</tbody></table></div></RowSelection>, "queries"));
  }
  if (Array.isArray(s.prompts) && s.prompts.length && typeof s.prompts[0] !== "string") {
    blocks.push(panel(`Missed AI mentions (${s.prompts.length})`, <div className="space-y-3">{s.prompts.map((p: any, i: number) => (
      <div key={i} className="space-y-1">
        <div className="font-medium">{p.prompt}</div>
        <div className="text-xs text-muted-foreground">{p.providers?.join(", ")}{p.competitors && Object.keys(p.competitors).length ? ` · recommends instead: ${Object.entries(p.competitors).map(([n, r]: any) => `${n} ${fmtPct(r, 0)}`).join(", ")}` : ""}</div>
        {p.outline && <ul className="mt-1 list-disc pl-4 text-xs text-muted-foreground">{p.outline.map((o: string, n: number) => <li key={n}>{o}</li>)}</ul>}
      </div>))}</div>, "prompts"));
  }
  if (Array.isArray(s.pages) && s.pages.length) {
    blocks.push(panel(`Pages to change (${s.count ?? s.pages.length})`, <ul className="space-y-1 text-xs max-h-64 overflow-auto">{s.pages.map((p: any, i: number) => (
      <li key={i} className="flex gap-2 min-w-0"><PathLink url={String(p.url ?? p.page ?? "")} />
        <span className="text-muted-foreground truncate min-w-0">{p.detail ?? (p.score != null ? `score ${p.score}` : "")}{p.drop_pct ? ` — down ${p.drop_pct}% (${p.clicks_before} → ${p.clicks_now} clicks)` : ""}{p.audits ? ` — ${p.audits.join(", ")}` : ""}</span></li>))}</ul>, "pages"));
  }
  if (Array.isArray(s.threads) && s.threads.length) {
    blocks.push(panel("Conversations to join", <ul className="space-y-1 text-xs">{s.threads.map((t: any, i: number) => (
      <li key={i}><a className="text-primary hover:underline" href={t.url} target="_blank" rel="noreferrer">{t.title} <ExternalLink className="inline h-3 w-3" /></a> <span className="text-muted-foreground">· {t.source} · {String(t.intent).replace(/_/g, " ")}</span></li>))}</ul>, "threads"));
  }
  if (Array.isArray(s.search_phrases) && s.search_phrases.length) {
    blocks.push(panel("Or search these phrases", <div className="flex flex-wrap gap-1 text-xs">{s.search_phrases.map((p: string, i: number) => <code key={i} className="rounded bg-muted px-1.5 py-0.5">{p}</code>)}</div>, "phrases"));
  }
  if (Array.isArray(s.ai_cited_domains) && s.ai_cited_domains.length) {
    blocks.push(panel("Sites AI assistants cite", <ul className="space-y-1 text-xs">{s.ai_cited_domains.map((d: any, i: number) => (
      <li key={i}><b>{d.domain}</b> <span className="text-muted-foreground">· cited {d.cited}× · {d.why}</span>{d.example && <> · <a className="text-primary hover:underline" href={d.example} target="_blank" rel="noreferrer">example</a></>}</li>))}</ul>, "cited"));
  }
  if (Array.isArray(s.generic_targets) && s.generic_targets.length) {
    blocks.push(panel("Other places worth a link", <ul className="list-disc pl-4 space-y-1 text-xs">{s.generic_targets.map((t: any, i: number) => <li key={i}><b>{t.domain}</b> — <span className="text-muted-foreground">{t.why}</span></li>)}</ul>, "generic"));
  }
  if (Array.isArray(s.missing) && s.missing.length) {
    blocks.push(panel("Pages to create", <ul className="space-y-1 text-xs">{s.missing.map((c: any, i: number) => (
      <li key={i}><b>{c.area}</b> <span className="text-muted-foreground">({c.stage}) — {c.why}</span></li>))}</ul>, "missing"));
  }
  if (Array.isArray(s.found) && s.found.length) {
    blocks.push(panel("Addresses found on your site", <div className="flex flex-wrap gap-1 text-xs">{s.found.map((e: string, i: number) => <code key={i} className="rounded bg-muted px-1.5 py-0.5">{e}</code>)}</div>, "found"));
  }
  if (s.suggested) {
    blocks.push(panel("Suggested instead", <div className="flex flex-wrap gap-1 text-xs">{(Array.isArray(s.suggested) ? s.suggested : [s.suggested]).map((e: string, i: number) => <code key={i} className="rounded bg-muted px-1.5 py-0.5">{e}</code>)}</div>, "suggested"));
  }
  if (s.detected) {
    blocks.push(panel("What we checked", <ul className="text-xs space-y-0.5">{Object.entries(s.detected).map(([k, v]: any) => (
      <li key={k}><span className={v ? "text-emerald-600" : "text-amber-600"}>{v ? <Check className="inline h-3.5 w-3.5" /> : <Minus className="inline h-3.5 w-3.5" />}</span> {k.replace(/_/g, " ")}{typeof v === "string" ? <span className="text-muted-foreground"> · {v}</span> : ""}</li>))}</ul>, "detected"));
  }
  if (s.outreach_template) blocks.push(panel("Outreach template", <p className="text-xs whitespace-pre-wrap text-muted-foreground">{s.outreach_template}</p>, "outreach"));
  if (Array.isArray(s.changes) && s.changes.length) {
    blocks.push(panel("Competitor changes detected", <ul className="space-y-1 text-xs">{s.changes.map((c: any, i: number) => (
      <li key={i} className="min-w-0"><b>{c.competitor ?? "Competitor"}</b> <PathLink url={String(c.url ?? "")} showHost /> <span className="text-muted-foreground">· <TimeAgo value={c.when} />{c.prices_added?.length ? ` · new prices: ${c.prices_added.join(", ")}` : ""}</span></li>))}</ul>, "changes"));
  }
  if (s.share_of_voice) {
    blocks.push(panel("Share of voice in AI answers", <ul className="text-xs space-y-0.5">{Object.entries(s.share_of_voice).map(([n, r]: any) => <li key={n} className={n === "you" ? "font-semibold" : ""}>{n === "you" ? "You" : n}: {fmtPct(r, 0)}</li>)}</ul>, "sov"));
  }
  // Two producers fill `keywords`: the setup rule sends plain phrases from search data, the content-gap rule sends
  // {keyword, importance} rows for the target keywords with no page yet.
  if (Array.isArray(s.keywords) && s.keywords.length) {
    const objects = typeof s.keywords[0] === "object";
    blocks.push(panel(objects ? "Keywords with no page yet" : "Suggested from your own search data",
      <div className="flex flex-wrap gap-1 text-xs">{s.keywords.map((k: any, i: number) => (
        <code key={i} className="rounded bg-muted px-1.5 py-0.5"
              data-tooltip={k?.importance != null ? `importance ${k.importance}` : undefined}>
          {typeof k === "string" ? k : String(k?.keyword ?? "")}
        </code>))}</div>, "kw"));
  }
  if (Array.isArray(s.prompts) && typeof s.prompts[0] === "string") blocks.push(panel("Prompts to add", <ul className="list-disc pl-4 text-xs">{s.prompts.map((p: string, i: number) => <li key={i}>{p}</li>)}</ul>, "pr"));
  if (s.new_in_last_24h != null) blocks.push(panel("New mentions", <p className="text-xs">{s.new_in_last_24h} new in the last 24 hours — <Link className="text-primary hover:underline" to="/brand">open Brand Monitoring</Link></p>, "nm"));
  if (s.note) blocks.push(panel("Note", <p className="text-xs text-muted-foreground">{s.note}</p>, "note"));
  if (s.watched_pages_hint) blocks.push(panel("Tip", <p className="text-xs text-muted-foreground">{s.watched_pages_hint}</p>, "hint"));
  if (s.last_run) blocks.push(panel("Last run", <p className="text-xs text-muted-foreground flex items-center gap-1"><Clock className="h-3 w-3" /> <TimeAgo value={s.last_run.observed_at} fallback="never" /> · {s.last_run.samples ?? 0} samples · you appear in {fmtPct(s.last_run.brand_mention_rate, 0)}</p>, "lr"));
  return blocks.length ? <div className="space-y-2">{blocks}</div> : null;
}
