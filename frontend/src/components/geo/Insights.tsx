import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useBrandAccess } from "@/hooks/useBrandAccess";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { CsvExportButton, type CsvColumn } from "@/components/ui/csv-export";
import { EmptyState, ErrorBox, InfoHint, Loading } from "@/components/ui/misc";
import { useColumnFilters } from "@/components/ui/header-filter";
import { useNumericSort } from "@/components/ui/numeric-sort";
import { Pagination, usePaged } from "@/components/ui/pagination";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { cn, fmtInt, fmtPct } from "@/lib/utils";

export interface SourceType { type: string; label: string; citations: number; domains: number; share: number }
export interface Demand { score: number; volume: number; keyword: string }

/** Share of citations per source type. Selecting one filters the table below to that type. */
export function SourceTypes({ types, active, onPick }: { types: SourceType[]; active: string; onPick: (label: string) => void }) {
  if (!types.length) return null;
  return (
    <div className="mb-4 flex flex-wrap gap-2" role="group" aria-label="Citations by source type">
      {types.map((t) => {
        const on = active.toLowerCase() === t.label.toLowerCase();
        return (
          <button key={t.type} type="button" aria-pressed={on} onClick={() => onPick(on ? "" : t.label)}
            className={cn("rounded-md border px-3 py-2 text-left text-sm hover:bg-muted", on && "border-primary bg-muted")}>
            <div className="font-medium">{t.label} <span className="tabular-nums">{fmtPct(t.share, 0)}</span></div>
            <div className="text-xs text-muted-foreground">{fmtInt(t.citations)} citations · {fmtInt(t.domains)} {t.domains === 1 ? "site" : "sites"}</div>
          </button>
        );
      })}
    </div>
  );
}

/** A 1 to 5 demand estimate with the keyword it came from. */
export function DemandCell({ demand }: { demand?: Demand | null }) {
  if (!demand) return <span className="text-muted-foreground" data-tooltip="No tracked or ranked keyword is close enough to this prompt.">—</span>;
  return (
    <span className="whitespace-nowrap" aria-label={`Demand ${demand.score} of 5`}
      data-tooltip={`Closest keyword: “${demand.keyword}” · ${fmtInt(demand.volume)} searches a month`}>
      <span aria-hidden className="tracking-tight text-primary">{"●".repeat(demand.score)}</span>
      <span aria-hidden className="tracking-tight text-muted-foreground/40">{"●".repeat(5 - demand.score)}</span>
      <span className="ml-1 text-xs text-muted-foreground tabular-nums">{demand.score}/5</span>
    </span>
  );
}

interface FanoutQuery { query: string; answers: number; providers: string[]; tracked: boolean; brand_mentioned: number; own_domain_cited: number; prompt_count: number; prompts: { id: string; text: string }[] }
interface Fanouts { run_id: string | null; answers: number; answers_with_searches: number; reporting_answers: number; queries: FanoutQuery[]; methodology?: Record<string, string> }
const FANOUT_COLUMNS: CsvColumn<FanoutQuery>[] = [
  { key: "query", label: "Search", value: (r) => r.query }, { key: "answers", label: "Answers", value: (r) => r.answers },
  { key: "prompts", label: "Prompts", value: (r) => r.prompts.map((p) => p.text).join("\n") },
  { key: "brand", label: "Answers naming the brand", value: (r) => r.brand_mentioned },
  { key: "cited", label: "Answers citing own site", value: (r) => r.own_domain_cited },
  { key: "providers", label: "Providers", value: (r) => r.providers.join(", ") }, { key: "tracked", label: "Tracked keyword", value: (r) => r.tracked },
];

/** The web searches assistants ran before answering. Ranking for these is how a page gets read and cited. */
export function FanoutsCard({ pid }: { pid: string }) {
  const qc = useQueryClient();
  const { canEdit } = useBrandAccess();
  const filters = useColumnFilters<FanoutQuery>();
  const sort = useNumericSort<FanoutQuery>({ answers: (r) => r.answers, prompts: (r) => r.prompt_count, brand: (r) => r.brand_mentioned, cited: (r) => r.own_domain_cited });
  const { data } = useQuery({ queryKey: ["fanouts", pid], queryFn: () => api.get<Fanouts>(`/brands/${pid}/geo/fanouts`) });
  const track = useMutation({
    mutationFn: (text: string) => api.post(`/brands/${pid}/keywords`, [{ text }]),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["fanouts", pid] }); qc.invalidateQueries({ queryKey: ["keywords", pid] }); },
  });
  const rows = sort.apply(filters.apply(data?.queries, {
    query: (r) => r.query, answers: (r) => r.answers, prompts: (r) => r.prompts.map((p) => p.text),
    brand: (r) => r.brand_mentioned, cited: (r) => r.own_domain_cited, keyword: (r) => (r.tracked ? "tracked" : "not tracked"),
  }));
  const paged = usePaged(rows);
  if (!data?.run_id) return null;
  const notes = data.methodology ?? {};
  return (
    <section className="mt-8">
      <CardHeader><CardTitle info={notes.what}>Searches AI ran before answering</CardTitle></CardHeader>
      <CardContent>
        {!data.queries.length ? (
          <p role="status" className="text-sm text-muted-foreground">
            {data.reporting_answers
              ? "The answers in the latest run did not report any searches."
              : "No source in the latest run reports its searches."} {notes.coverage}
          </p>
        ) : <>
          <div className="mb-3 flex flex-wrap items-center gap-3">
            <p className="text-sm text-muted-foreground">{fmtInt(data.answers_with_searches)} of {fmtInt(data.answers)} answers in the latest run reported their searches.<InfoHint width="w-80" className="ml-1 align-middle">{notes.coverage}</InfoHint></p>
            <div className="ml-auto"><CsvExportButton filename="ai-searches.csv" rows={rows} columns={FANOUT_COLUMNS} /></div>
          </div>
          {track.error && <ErrorBox error={track.error} />}
          <Table><THead><TR>
            <TH>Search{filters.control("query", "Search")}</TH>
            {sort.header("answers", "Answers", filters.control("answers", "Answers"))}
            {sort.header("prompts", "Prompts", filters.control("prompts", "Prompts"))}
            {sort.header("brand", "Brand named", filters.control("brand", "Brand named"))}
            {sort.header("cited", "Your site cited", filters.control("cited", "Your site cited"))}
            <TH>Keyword{filters.control("keyword", "Keyword")}</TH>
          </TR></THead>
            <TBody>{paged.items.map((r) => (
              <TR key={r.query}>
                <TD className="max-w-md text-sm font-medium">{r.query}</TD>
                <TD className="tabular-nums">{r.answers}</TD>
                <TD className="max-w-sm text-xs text-muted-foreground">{r.prompts.slice(0, 2).map((p) => <div key={p.id} className="truncate">{p.text}</div>)}{r.prompt_count > 2 && <div>and {r.prompt_count - 2} more</div>}</TD>
                <TD className="tabular-nums">{r.brand_mentioned}/{r.answers}</TD>
                <TD className="tabular-nums">{r.own_domain_cited}/{r.answers}</TD>
                <TD className="whitespace-nowrap">{r.tracked ? <Badge variant="muted">Tracked</Badge>
                  : canEdit && <Button size="sm" variant="outline" aria-label={`Track “${r.query}” as a keyword`} disabled={track.isPending} onClick={() => track.mutate(r.query)}>Track keyword</Button>}</TD>
              </TR>
            ))}</TBody></Table>
          <Pagination state={paged} label="searches" />
        </>}
      </CardContent>
    </section>
  );
}

interface PerceptionLabel { label: string; count: number; snippet?: string | null; observation_id?: string }
interface PerceptionEntity { name: string; type: string; answers: number; positive: number; neutral: number; negative: number; attributes: PerceptionLabel[]; objections: PerceptionLabel[] }
interface Perception { days: number; analysed_answers: number; pending_answers: number; model_ready: boolean; entities: PerceptionEntity[]; methodology: Record<string, string> }
const labels = (items: PerceptionLabel[]) => items.map((i) => `${i.label} (${i.count})`).join(", ");
const PERCEPTION_COLUMNS: CsvColumn<PerceptionEntity>[] = [
  { key: "company", label: "Company", value: (r) => r.name }, { key: "type", label: "Type", value: (r) => r.type },
  { key: "answers", label: "Answers", value: (r) => r.answers }, { key: "positive", label: "Positive", value: (r) => r.positive },
  { key: "neutral", label: "Neutral", value: (r) => r.neutral }, { key: "negative", label: "Negative", value: (r) => r.negative },
  { key: "attributes", label: "Credited for", value: (r) => labels(r.attributes) }, { key: "objections", label: "Objections", value: (r) => labels(r.objections) },
];

/** How analysed AI answers present the brand and its competitors: sentiment, credited qualities and objections. */
export function PerceptionTab({ pid, days }: { pid: string; days: number }) {
  const qc = useQueryClient();
  const { canEdit } = useBrandAccess();
  const { data, isLoading } = useQuery({ queryKey: ["perception", pid, days], queryFn: () => api.get<Perception>(`/brands/${pid}/geo/perception?days=${days}`), refetchInterval: 15000 });
  // The count waiting when the job was started. Once it changes the job has made progress and can be started again.
  const [startedWith, setStartedWith] = useState<number | null>(null);
  const analyse = useMutation({
    mutationFn: () => api.post(`/brands/${pid}/geo/perception/analyze`, {}),
    onSuccess: () => { setStartedWith(data?.pending_answers ?? null); qc.invalidateQueries({ queryKey: ["jobs", pid] }); },
  });
  if (isLoading || !data) return <Loading />;
  const waiting = data.pending_answers;
  const running = startedWith !== null && startedWith === waiting;
  const action = canEdit && waiting > 0 && (
    <Button variant="outline" disabled={!data.model_ready || analyse.isPending || running} onClick={() => analyse.mutate()}>
      Analyse {fmtInt(waiting)} {waiting === 1 ? "answer" : "answers"}
    </Button>
  );
  const status = (
    <div className="mb-4 flex flex-wrap items-center gap-3 text-sm text-muted-foreground">
      <span>{fmtInt(data.analysed_answers)} {data.analysed_answers === 1 ? "answer" : "answers"} analysed in the last {data.days} days.
        {waiting > 0 && ` ${fmtInt(waiting)} in the latest run ${waiting === 1 ? "is" : "are"} waiting.`}
        <InfoHint width="w-80" className="ml-1 align-middle">{Object.entries(data.methodology).map(([k, v]) => <p key={k} className="mt-1 first:mt-0">{v}</p>)}</InfoHint></span>
      <div className="ml-auto flex items-center gap-2">{data.entities.length > 0 && <CsvExportButton filename="ai-brand-perception.csv" rows={data.entities} columns={PERCEPTION_COLUMNS} />}{action}</div>
    </div>
  );
  const notices = <>
    {running && <p role="status" className="mb-3 text-sm">Analysis started. Results appear here when the job finishes. It uses one model call for every four answers.</p>}
    {analyse.error && <ErrorBox error={analyse.error} />}
    {canEdit && waiting > 0 && !data.model_ready && <p role="note" className="mb-3 text-sm text-muted-foreground">Ask your administrator to select a model that supports writing before analysing answers.</p>}
  </>;
  if (!data.entities.length) return (
    <div>{status}{notices}
      <EmptyState title="No answers analysed yet">
        {waiting > 0
          ? "Analyse the latest run to see how AI answers describe you and your competitors: the sentiment, what each company is credited for and the objections raised."
          : "Run AI visibility first. Answers that name you or a tracked competitor can then be analysed here."}
      </EmptyState>
    </div>
  );
  return (
    <div>{status}{notices}
      <Table><THead><TR><TH>Company</TH><TH>Answers</TH><TH>Sentiment</TH><TH>Credited for</TH><TH>Objections raised</TH></TR></THead>
        <TBody>{data.entities.map((e) => (
          <TR key={e.type + e.name}>
            <TD className="font-medium whitespace-nowrap">{e.name} {e.type === "brand" && <Badge>You</Badge>}</TD>
            <TD className="tabular-nums">{e.answers}</TD>
            <TD className="whitespace-nowrap text-xs">
              <Badge variant={e.positive * 2 >= e.answers ? "success" : e.negative * 2 >= e.answers ? "danger" : "muted"}>{fmtPct(e.answers ? e.positive / e.answers : 0, 0)} positive</Badge>
              <div className="mt-1 text-muted-foreground">{e.positive} positive · {e.neutral} neutral · {e.negative} negative</div>
            </TD>
            <TD className="max-w-xs"><div className="flex flex-wrap gap-1">{e.attributes.length ? e.attributes.map((a) => <Badge key={a.label} variant="muted">{a.label} · {a.count}</Badge>) : <span className="text-xs text-muted-foreground">Nothing specific</span>}</div></TD>
            <TD className="max-w-xs"><div className="flex flex-wrap gap-1">{e.objections.length ? e.objections.map((o) => <Badge key={o.label} variant="warning" data-tooltip={o.snippet ?? undefined}>{o.label} · {o.count}</Badge>) : <span className="text-xs text-muted-foreground">None raised</span>}</div></TD>
          </TR>
        ))}</TBody></Table>
    </div>
  );
}
