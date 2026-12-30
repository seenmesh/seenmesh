import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { fmtDate, fmtDateTime } from "@/lib/time";
import { fmtInt, fmtPct } from "@/lib/utils";
import { useBrandAccess } from "@/hooks/useBrandAccess";
import { BrandLink } from "@/components/BrandLink";
import { Button } from "@/components/ui/button";
import { CopyButton } from "@/components/ui/copy-button";
import { Field, Input, Select } from "@/components/ui/input";
import { ErrorBox, Loading } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";

interface Publication { id: string; day: string; name: string; url?: string }
interface Period { days: number; sessions: number | null; conversions: number | null; revenue?: number | null }
interface Undated { name: string; kind: "placement" | "draft"; missing: "date" | "url" }
interface Summary extends Period { ga4: boolean; event: string; publications: Publication[]; undated?: Undated[] }
interface Sample { samples: number; mentions: number; citations: number }
interface Report {
  ready: boolean; available_on?: string; days: number; scope: string; start: string; end: string; overlaps: number;
  before: Period | null; after: Period | null; ai: { groups: number; before: Sample; after: Sample } | null;
}
interface Realtime { events: number | null; key_events: number | null; checked_at: string; event: string; thresholded: boolean }
const path = (pid: string) => "/brands/" + pid + "/marketing/";
const count = (num?: number | null) => num == null ? "No data" : fmtInt(num);
const rate = (p?: Period | null) => p?.sessions && p.conversions != null ? fmtPct(p.conversions / p.sessions, 2) : "—";

function ConversionCheck({ pid, summary }: { pid: string; summary: Summary }) {
  const { canEdit, canManage } = useBrandAccess();
  const check = useMutation({ mutationFn: () => api.post<Realtime>(path(pid) + "event") });
  const result = check.data;
  return <section className="space-y-2">
    <h3 className="font-medium">Conversion tracking</h3>
    <p className="text-xs text-muted-foreground">Last 28 complete days · {summary.days} days with data</p>
    {summary.days > 0 ? <p>{count(summary.sessions)} sessions · {count(summary.conversions)} conversions · {rate(summary)} per session</p>
      : <p className="text-muted-foreground">No analytics rows yet. Connect a property or import landing page data.</p>}
    {(!summary.ga4 || !summary.event) ? <p className="text-muted-foreground text-xs">
      {!summary.ga4 && "Choose a GA4 property for the primary website. "}
      {!summary.event && "Add the intended event to the marketing profile. "}
      {canManage && <BrandLink className="text-primary hover:underline" to="/settings/marketing-profile">Brand settings</BrandLink>}
    </p> : <>
      <ol className="list-decimal ml-5 space-y-1 text-xs">
        <li>Open a test session and complete the action once.</li>
        <li>Look for <code>{summary.event}</code> in GA4 DebugView. Check its parameters and confirm one event fired.</li>
        <li>Check whether GA4 has received this event across the property.</li>
      </ol>
      <details className="text-xs">
        <summary className="cursor-pointer font-medium">Count <code>{summary.event}</code> as a key event in GA4</summary>
        <ol className="mt-2 list-decimal ml-5 space-y-1">
          <li>In GA4, open Admin → Data display → Events and choose Create event.</li>
          <li>Event name: enter <code>{summary.event}</code> exactly as your site sends it.</li>
          <li>Turn on Mark as key event.</li>
          <li>Default key event value: keep “Don’t set a default key event value” unless every conversion is worth the same known amount.</li>
          <li>Counting method: keep Once per event.</li>
          <li>Choose Create with code when your site already sends the event. GA4 shows a snippet that you don’t need to add again. Use Create without code only to count visits to a confirmation page.</li>
          <li>Save. GA4 counts key events from then on, so earlier events stay uncounted.</li>
        </ol>
      </details>
      {canEdit && <Button size="sm" variant="outline" disabled={check.isPending} onClick={() => check.mutate()}>{check.isPending ? "Reading GA4…" : "Check GA4 event"}</Button>}
      <p className="text-xs text-muted-foreground">GA4 can take a minute to show a new event. Check again if the first result is empty.</p>
      <ErrorBox error={check.error} />
      {result && <div className="text-xs space-y-1" role="status">
        <p className="font-medium">{result.event} · {result.events == null ? "No matching row reported" :
          count(result.events) + " events · " + count(result.key_events) + " key events"}</p>
        <p className="text-muted-foreground">Checked {fmtDateTime(result.checked_at)} · Last 30 minutes, all users. Use DebugView to isolate your test. {result.thresholded && "GA4 may withhold small counts."}</p>
      </div>}
    </>}
    <p className="text-xs text-muted-foreground">Historical conversions include all imported key events. The selected event is checked separately.</p>
  </section>;
}

/** Before and after one publication. The ID is a placement, a draft or "launch". */
export function Comparison({ pid, publication }: { pid: string; publication: Pick<Publication, "id"> }) {
  const { data: r, error, isLoading } = useQuery({ queryKey: ["marketing-results", pid, publication.id],
    queryFn: () => api.get<Report>(path(pid) + "results/" + publication.id) });
  if (isLoading) return <Loading />;
  if (!r) return <ErrorBox error={error} />;
  if (!r.ready) return <p className="text-xs text-muted-foreground">First comparison available {fmtDate(r.available_on)} after seven days of results and a three-day reporting delay.</p>;
  const row = (name: string, before: string | number, after: string | number) => <TR>
    <TD>{name}</TD><TD className="text-right tabular-nums">{before}</TD><TD className="text-right tabular-nums">{after}</TD>
  </TR>;
  return <div className="space-y-2">
    <p className="text-xs text-muted-foreground">{r.scope} · {fmtDate(r.start)} – {fmtDate(r.end)} · {r.days} days each side, excluding publication day</p>
    <Table><THead><TR><TH>Metric</TH><TH className="text-right">Before</TH><TH className="text-right">After</TH></TR></THead>
      <TBody>
        {row("Days with matching data", count(r.before?.days), count(r.after?.days))}
        {row("Sessions", count(r.before?.sessions), count(r.after?.sessions))}
        {row("Conversions", count(r.before?.conversions), count(r.after?.conversions))}
        {row("Conversions per session", rate(r.before), rate(r.after))}
        {(r.before?.revenue != null || r.after?.revenue != null) && row("Revenue", count(r.before?.revenue), count(r.after?.revenue))}
        {r.ai && <>
          {row("AI answers", r.ai.before.samples, r.ai.after.samples)}
          {row("Brand mention rate", fmtPct(r.ai.before.mentions), fmtPct(r.ai.after.mentions))}
          {row("Website citation rate", fmtPct(r.ai.before.citations), fmtPct(r.ai.after.citations))}
        </>}
      </TBody>
    </Table>
    {(r.before?.days !== r.days || r.after?.days !== r.days) && <p className="text-xs text-amber-700 dark:text-amber-300">Some days have no matching analytics rows. Totals may have different coverage.</p>}
    <p className="text-xs text-muted-foreground">{r.ai ? "Brand-wide AI rates use " + r.ai.groups + " matched prompt, provider, model and locale combinations." : "No comparable AI answers in both periods."}</p>
    <p className="text-xs text-muted-foreground">{!!r.overlaps && <b>{r.overlaps} other recorded changes overlap. </b>}A change in results alone cannot establish what caused it.</p>
  </div>;
}

export function CampaignLink() {
  const [fields, setFields] = useState({ url: "", source: "", medium: "", campaign: "" });
  const names = ["source", "medium", "campaign"] as const;
  const invalid = names.some(k => fields[k] && !/^[a-z0-9][a-z0-9_.-]*$/.test(fields[k]));
  let link = "";
  if (!invalid && names.every(k => fields[k])) {
    try {
      const url = new URL(fields.url);
      if (/^https?:$/.test(url.protocol) && !url.username && !url.password) {
        for (const k of names) url.searchParams.set("utm_" + k, fields[k]);
        link = url.toString();
      }
    } catch { /* Keep the preview empty until the user has typed a URL. */ }
  }
  return <details className="text-sm">
    <summary className="cursor-pointer font-medium">Campaign link</summary>
    <div className="mt-2 space-y-2">
      <Field label="Landing page"><Input type="url" aria-label="Landing page URL" placeholder="https://example.com/pricing" value={fields.url} onChange={e => setFields({ ...fields, url: e.target.value })} /></Field>
      <div className="grid gap-2 sm:grid-cols-3">
        {names.map((k, i) => <Field key={k} label={"utm_" + k}><Input aria-label={"utm_" + k} placeholder={["publisher.com", "referral", "winter-launch"][i]} value={fields[k]} onChange={e => setFields({ ...fields, [k]: e.target.value })} /></Field>)}
      </div>
      {invalid && <p role="alert" className="text-xs text-destructive">Use lowercase letters, numbers, periods, underscores or hyphens. Start with a letter or digit.</p>}
      {link && <div className="flex gap-2 items-center"><p className="break-all text-xs">{link}</p><CopyButton text={link} label="Copy campaign link" copiedLabel="Copied" /></div>}
      <p className="text-xs text-muted-foreground">Use the referring domain as the source for placement comparisons. The preview replaces these three tags and keeps the rest of the URL.</p>
    </div>
  </details>;
}

export function MarketingResults({ pid }: { pid: string }) {
  const [selected, setSelected] = useState("");
  const { data, isLoading, error } = useQuery({ queryKey: ["marketing-results", pid], queryFn: () => api.get<Summary>(path(pid) + "results") });
  if (isLoading) return <Loading />;
  if (!data) return <ErrorBox error={error} />;
  const publication = data.publications.find(p => p.id === selected) || data.publications[0];
  return <div className="text-sm space-y-5 mt-2">
    <ConversionCheck pid={pid} summary={data} />
    <CampaignLink />
    <section className="space-y-2">
      <h3 className="font-medium">Results after publication</h3>
      {!publication ? <p className="text-xs text-muted-foreground">Record a live URL and publication date on a placement or draft, or set a launch date.</p> : <>
        <Select aria-label="Publication" value={publication.id} onChange={e => setSelected(e.target.value)}>
          {data.publications.map(p => <option key={p.id} value={p.id}>{fmtDate(p.day)} · {p.name}</option>)}
        </Select>
        {publication.url && <a className="text-xs text-primary break-all hover:underline" href={publication.url} target="_blank" rel="noreferrer">{publication.url}</a>}
        <Comparison pid={pid} publication={publication} />
      </>}
      {!!data.undated?.length && <div className="text-xs text-amber-700 dark:text-amber-300">
        <p>Published without the details a comparison needs:</p>
        <ul className="ml-5 list-disc">{data.undated.map((u, i) => <li key={i}>{u.name} · {u.missing === "date" ? "add the publication date to its placement" : "record the live URL on its draft"}</li>)}</ul>
      </div>}
    </section>
  </div>;
}
