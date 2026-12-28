import { useEffect, useId, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PenLine, Sparkles } from "lucide-react";
import { api, type ContentDraft, type Job, type Writer } from "@/lib/api";
import { fmtDateTime } from "@/lib/time";
import { hostedDashboard } from "@/lib/workspace";
import { creditAmount, remaining, useAccountUsage } from "@/hooks/useAccountUsage";
import { useBrandAccess } from "@/hooks/useBrandAccess";
import { RowSelection, SelectAllRows, SelectRow } from "@/components/ui/row-selection";
import { BatchActions } from "@/components/ui/batch-actions";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CopyButton } from "@/components/ui/copy-button";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { ErrorBox, Loading } from "@/components/ui/misc";
import type { PlanItem } from "@/pages/Plan";
import { Comparison } from "./Results";

const kinds = {
  article: "Article", page_copy: "Page copy", copy_review: "Review copy",
  lead_magnet: "Downloadable resource", social_post: "Social post", video_script: "Video script", pitch: "Outreach email",
};
type Kind = keyof typeof kinds;
const channels: Record<Kind, string[]> = {
  article: ["blog", "newsletter"], page_copy: ["landing_page", "homepage", "product_page"],
  copy_review: ["blog", "landing_page", "homepage", "product_page", "newsletter"], lead_magnet: ["landing_page"],
  social_post: ["linkedin", "x", "facebook", "instagram", "reddit", "newsletter"], video_script: ["youtube_short", "tiktok"],
  pitch: ["email"],
};
/** `target` is the page or site an outreach email is written for. */
export interface DraftSeed { topic: string; kind: Kind; source?: string; target?: string }
const contentPath = (pid: string) => "/brands/" + pid + "/content";
function useRefreshDrafts(pid: string) {
  const qc = useQueryClient();
  return () => {
    for (const group of ["drafts", "plan", "marketing-results"]) qc.invalidateQueries({ queryKey: [group, pid] });
    qc.invalidateQueries({ queryKey: ["account-usage"] });
  };
}

export function ContentPanel({ pid, item, seed }: { pid: string; item?: PlanItem; seed?: DraftSeed }) {
  const { canEdit } = useBrandAccess();
  const qc = useQueryClient();
  const refresh = useRefreshDrafts(pid);
  const [open, setOpen] = useState(!item);
  const [writing, setWriting] = useState<string>();
  const { data: usage } = useAccountUsage(open && hostedDashboard && canEdit);
  const draftCost = usage?.credit_rates?.content;
  const insufficient = usage && draftCost != null && remaining(usage, "credits") < draftCost;
  const topics: string[] = (item?.suggestions?.topics ?? []).map((t: { topic: string }) => t.topic)
    .concat((item?.suggestions?.pages_to_write ?? []).map((p: { title: string }) => p.title))
    .concat((item?.suggestions?.prompts ?? []).map((p: string | { prompt: string }) => typeof p === "string" ? p : p.prompt))
    .filter(Boolean);
  const initial = seed?.kind ?? (item?.category === "video" ? "video_script" : item?.code === 207 ? "lead_magnet" : "article");
  const [form, setForm] = useState({ kind: initial, channel: channels[initial][0], topic: seed?.topic ?? topics[0] ?? item?.title ?? "",
    notes: "", provider_key: "", source_text: seed?.source ?? "", target_url: seed?.target ?? "" });
  const topicList = useId();
  const heading = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!seed || !item) return;
    setForm(previous => ({ ...previous, kind: seed.kind, channel: channels[seed.kind][0], topic: seed.topic, source_text: "", target_url: seed.target ?? "" }));
    setOpen(true);
    heading.current?.scrollIntoView({ block: "nearest" });
  }, [seed, item?.id]);
  const writers = useQuery({ queryKey: ["writers", pid], queryFn: () => api.get<{ writers: Writer[] }>(contentPath(pid) + "/writers"), enabled: open && canEdit });
  const drafts = useQuery({ queryKey: ["drafts", pid, item?.id ?? "all"],
    queryFn: () => api.get<ContentDraft[]>(contentPath(pid) + (item ? "?plan_item_id=" + item.id : "")) });
  const generate = useMutation({
    mutationFn: () => api.post<Job>(contentPath(pid) + "/generate", { ...form, plan_item_id: item?.id, provider_key: form.provider_key || null,
      source_text: form.source_text || null, target_url: form.kind === "pitch" ? form.target_url.trim() : null }),
    onSuccess: job => { qc.invalidateQueries({ queryKey: ["jobs"] }); setWriting(job.id); },
  });
  const job = useQuery({ queryKey: ["draft-job", pid, writing], queryFn: () => api.get<Pick<Job, "status" | "error">>(contentPath(pid) + "/jobs/" + writing),
    enabled: !!writing, refetchInterval: q => !q.state.data || ["queued", "running"].includes(q.state.data.status) ? 2500 : false });
  const busy = generate.isPending || (!!writing && !job.error && (!job.data || ["queued", "running"].includes(job.data.status)));
  const status = job.data?.status;
  useEffect(() => {
    if (status === "succeeded" || status === "failed" || status === "cancelled") {
      qc.invalidateQueries({ queryKey: ["drafts", pid] });
      qc.invalidateQueries({ queryKey: ["plan", pid] });
      qc.invalidateQueries({ queryKey: ["account-usage"] });
    }
  }, [status, writing, pid, qc]);
  const adapt = (seed: DraftSeed) => {
    setForm({ ...form, topic: seed.topic, kind: seed.kind, source_text: seed.source ?? "", target_url: seed.target ?? "", channel: channels[seed.kind][0], notes: "" });
    setOpen(true);
    heading.current?.scrollIntoView({ block: "start" });
  };
  const noWriter = writers.data?.writers.length === 0;
  return <RowSelection rows={drafts.data ?? []} rowKey={r => r.id}><div ref={heading} className="min-w-0 scroll-mt-4 space-y-2">
    <div className="flex items-center justify-between">
      <div className="text-sm font-medium">AI drafts</div>
      {canEdit && <Button size="sm" variant="ghost" onClick={() => setOpen(!open)}><PenLine className="h-3 w-3" /> {open ? "Hide" : "Draft something"}</Button>}
    </div>
    {canEdit && open && <div className="space-y-3">
      <div className="grid sm:grid-cols-3 gap-2">
        <Select aria-label="Draft type" value={form.kind} onChange={e => {
          const kind = e.target.value as Kind;
          setForm({ ...form, kind, channel: channels[kind][0], source_text: "" });
        }}>
          {Object.entries(kinds).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </Select>
        <Select aria-label="Channel" value={form.channel} onChange={e => setForm({ ...form, channel: e.target.value })}>
          {channels[form.kind].map(c => <option key={c} value={c}>{c.replace(/_/g, " ")}</option>)}
        </Select>
        <Select aria-label="Writer" value={form.provider_key} onChange={e => setForm({ ...form, provider_key: e.target.value })}>
          <option value="">Default writer</option>
          {writers.data?.writers.map(w => <option key={w.provider_key} value={w.provider_key}>{w.display_name}{w.local ? " (local)" : ""}{w.model ? " · " + w.model : ""}</option>)}
        </Select>
      </div>
      {!!topics.length && <Select aria-label="Suggested topic" value={topics.includes(form.topic) ? form.topic : ""} onChange={e => setForm({ ...form, topic: e.target.value })}>
        <option value="">Custom topic</option>
        {topics.map((t, i) => <option key={i} value={t}>{t}</option>)}
      </Select>}
      <Field label="Topic or goal"><Input id={topicList} aria-label="Topic or goal" maxLength={400} placeholder="What should the reader learn or do?" value={form.topic} onChange={e => setForm({ ...form, topic: e.target.value })} /></Field>
      {(form.kind === "copy_review" || form.kind === "social_post" || form.kind === "video_script") &&
        <Field label={form.kind === "copy_review" ? "Original text" : "Source article (optional)"}>
          <Textarea aria-label="Source text" rows={5} maxLength={20000} value={form.source_text} onChange={e => setForm({ ...form, source_text: e.target.value })} />
        </Field>}
      {form.kind === "lead_magnet" && <p className="text-xs text-muted-foreground">Create a practical resource, signup copy and a measurement plan.</p>}
      {form.kind === "pitch" && <Field label="Website or page to contact" help="The email is written for this site, using AI answers that cite it and any mention of your brand there. Nothing is sent.">
        <Input aria-label="Website or page to contact" type="url" required placeholder="https://example.com/article" maxLength={2000} value={form.target_url} onChange={e => setForm({ ...form, target_url: e.target.value })} />
      </Field>}
      <Textarea aria-label="Writing instructions" maxLength={4000} rows={2} className="min-h-14" placeholder="Details to include (optional)" value={form.notes} onChange={e => setForm({ ...form, notes: e.target.value })} />
      <p className="text-xs text-muted-foreground">The writer receives this material, approved brand facts and relevant evidence. Check claims and sources before publishing.</p>
      {noWriter && <p className="text-xs text-amber-700 dark:text-amber-300">Ask an administrator to configure a writing model.</p>}
      <Button size="sm" onClick={() => generate.mutate()} disabled={busy || form.topic.trim().length < 3 || form.topic.length > 400 || noWriter || insufficient || (form.kind === "copy_review" && form.source_text.trim().length < 3) || (form.kind === "pitch" && !/^https?:\/\/\S+\.\S+/i.test(form.target_url.trim()))}>
        <Sparkles className="h-3 w-3" /> {busy ? "Writing…" : form.kind === "copy_review" ? "Suggest edits" : "Generate draft"}
        {draftCost != null && <> · {creditAmount(draftCost)}</>}
      </Button>
      {insufficient && <p role="status" className="text-xs text-destructive">You don’t have enough credits for this draft.</p>}
      <ErrorBox error={generate.error || writers.error || job.error} />
    </div>}
    {status === "succeeded" && <p className="text-xs text-primary" role="status">Draft ready</p>}
    {(status === "cancelled" || status === "failed") && <p role="alert" className="text-xs text-destructive">Writing {status}. {job.data?.error}</p>}
    <ErrorBox error={drafts.error} />
    {drafts.isLoading && <Loading />}
    {canEdit && !!drafts.data?.length && <><label className="inline-flex items-center gap-2 text-xs"><SelectAllRows />Select all</label> <BatchActions rows={drafts.data} actions={[
      { label: "Delete", confirm: true, run: async d => { await api.delete(contentPath(pid) + "/" + d.id); refresh(); } },
      { label: "Mark published", allowed: d => d.status !== "published" && d.kind !== "pitch", run: async d => { await api.patch(contentPath(pid) + "/" + d.id, { status: "published" }); refresh(); } },
    ]} /></>}
    <div className="divide-y">{drafts.data?.map(d => <DraftCard key={d.id} pid={pid} draft={d} adapt={adapt} />)}</div>
    {!item && !drafts.isLoading && !drafts.data?.length && <p className="text-xs text-muted-foreground">This brand has no saved drafts yet.</p>}
  </div></RowSelection>;
}

interface Edit { original: string; replacement: string; reason: string }

function DraftCard({ pid, draft, adapt }: { pid: string; draft: ContentDraft; adapt: (seed: DraftSeed) => void }) {
  const { canEdit } = useBrandAccess();
  const refresh = useRefreshDrafts(pid);
  const [open, setOpen] = useState(false);
  const [body, setBody] = useState(draft.body);
  const [published, setPublished] = useState({ url: draft.published_url ?? "", date: draft.published_at?.slice(0, 10) ?? "" });
  const [dismissed, setDismissed] = useState<number[]>(draft.assets?.dismissed_edits ?? []);
  const path = contentPath(pid) + "/" + draft.id;
  const save = useMutation({ mutationFn: (b: Record<string, unknown>) => api.patch<ContentDraft>(path, b), onSuccess: d => {
    setPublished({ url: d.published_url ?? "", date: d.published_at?.slice(0, 10) ?? "" });
    refresh();
  } });
  const del = useMutation({ mutationFn: () => api.delete(path), onSuccess: refresh });
  const a = draft.assets || {};
  const edits: Edit[] = a.edits ?? [];
  const hasChanges = body !== draft.body || dismissed.length !== (a.dismissed_edits ?? []).length;
  const update = { body, ...(edits.length ? { dismissed_edits: dismissed } : {}) };
  const approved = draft.status === "approved" || draft.status === "published";
  return <div className="py-2">
    <div className="flex flex-wrap items-center gap-2">
      {canEdit && <SelectRow row={draft} label={draft.title || draft.topic} />}
      <Badge variant="muted">{kinds[draft.kind as Kind] || draft.kind}</Badge>
      <Badge variant="outline">{draft.channel.replace(/_/g, " ")}</Badge>
      <button className="font-medium text-sm text-left hover:underline flex-1 min-w-24 truncate" aria-expanded={open} onClick={() => setOpen(!open)}>{draft.title || draft.topic}</button>
      <StatusBadge status={draft.status} />
    </div>
    {open && <div className="mt-3 space-y-3 text-xs break-words">
      <p className="text-muted-foreground">{draft.model} · {fmtDateTime(draft.created_at)}</p>
      {!!draft.evidence?.length && <p className="text-muted-foreground">{draft.evidence.map(e => e.summary).join(" · ")}</p>}
      {draft.kind === "copy_review" && !edits.length && <p>No unambiguous edits to apply.</p>}
      {edits.map((edit, i) => dismissed.includes(i) ? null : <div key={i} className="py-2 space-y-2">
        <div className="grid sm:grid-cols-2 gap-3 text-sm">
          <div><p className="text-xs text-muted-foreground">Original</p><p className="whitespace-pre-wrap">{edit.original}</p></div>
          <div><p className="text-xs text-muted-foreground">Suggested</p><p className="whitespace-pre-wrap">{edit.replacement || "(Remove)"}</p></div>
        </div>
        <p className="text-muted-foreground">{edit.reason}</p>
        {canEdit && <div className="flex items-center gap-2">
          <Button size="sm" variant="outline" disabled={body.split(edit.original).length !== 2} onClick={() => {
            setBody(body.replace(edit.original, () => edit.replacement)); setDismissed([...dismissed, i]);
          }}>Accept</Button>
          <Button size="sm" variant="ghost" onClick={() => setDismissed([...dismissed, i])}>Reject</Button>
        </div>}
      </div>)}
      <Textarea aria-label="Draft text" readOnly={!canEdit} rows={10} className="text-sm" value={body} onChange={e => setBody(e.target.value)} />
      <div className="flex flex-wrap gap-1">
        <CopyButton text={body} label="Copy text" copiedLabel="Copied" />
        {canEdit && <>
          <Button size="sm" variant="outline" onClick={() => save.mutate({ ...update, ...(hasChanges && approved ? { status: "draft" } : {}) })} disabled={!hasChanges || save.isPending}>Save</Button>
          {hasChanges && <Button size="sm" variant="ghost" onClick={() => { setBody(draft.body); setDismissed(a.dismissed_edits ?? []); }}>Undo changes</Button>}
          {!approved && <Button size="sm" variant="outline" disabled={save.isPending} onClick={() => save.mutate({ ...update, status: "approved" })}>Approve</Button>}
          {approved && !hasChanges && draft.kind !== "social_post" && draft.kind !== "pitch" && body.length <= 20000 && <Button size="sm" variant="outline"
            onClick={() => adapt({ kind: "social_post", topic: draft.title || draft.topic, source: body })}>Adapt for social</Button>}
          <Button size="sm" variant="ghost" onClick={() => { if (window.confirm("Delete this draft?")) del.mutate(); }}>Delete</Button>
        </>}
        {a.srt && <CopyButton text={a.srt} label="Copy captions (SRT)" copiedLabel="Copied" />}
      </div>
      {hasChanges && <p className="text-muted-foreground">Save to keep your changes.{approved && " Saving will return this item to draft."}</p>}
      {draft.kind === "pitch" && <p>{typeof a.target_url === "string" && /^https?:\/\//i.test(a.target_url) && <>For <a className="text-primary hover:underline break-all" href={a.target_url} target="_blank" rel="noreferrer">{a.target_url}</a> · </>}Send it yourself from your own mailbox. Seenmesh does not send email.</p>}
      {typeof a.angle === "string" && <p><b>Why this site:</b> {a.angle}</p>}
      {canEdit && draft.kind !== "pitch" && <details>
        <summary className="cursor-pointer font-medium text-sm">{draft.status === "published" ? "Publication details" : "Record publication"}</summary>
        <form className="mt-2 space-y-2" onSubmit={e => { e.preventDefault(); save.mutate({ ...update, status: "published", published_url: published.url, published_on: published.date || null }); }}>
          <Field label="Published URL"><Input aria-label="Published URL" type="url" required value={published.url} onChange={e => setPublished({ ...published, url: e.target.value })} /></Field>
          <Field label="Publication date" help="Defaults to today. Recording this URL enables comparisons under Results."><Input aria-label="Publication date" type="date" value={published.date} onChange={e => setPublished({ ...published, date: e.target.value })} /></Field>
          <Button size="sm" variant="outline" disabled={save.isPending}>Save publication</Button>
        </form>
      </details>}
      {draft.published_url && /^https?:\/\//i.test(draft.published_url) && <a className="text-primary hover:underline break-all" href={draft.published_url} target="_blank" rel="noreferrer">{draft.published_url}</a>}
      {draft.status === "published" && (draft.published_url ? <details>
        <summary className="cursor-pointer font-medium text-sm">Results since publication</summary>
        <div className="mt-2 text-sm"><Comparison pid={pid} publication={draft} /></div>
      </details> : <p className="text-muted-foreground">Record the published URL to compare results before and after.</p>)}
      {[["signup_copy", "Signup copy"], ["delivery", "Delivery message"], ["measurement", "Measure results"]].map(([k, name]) =>
        typeof a[k] === "string" && <div key={k} className="flex gap-2 items-start">
          <div className="flex-1"><b>{name}</b><p className="whitespace-pre-line">{a[k]}</p></div>
          <CopyButton text={a[k]} label={"Copy " + name} copiedLabel="Copied" />
        </div>)}
      {Array.isArray(a.checks) && <p>{draft.kind === "pitch" ? "Check before sending" : "Check before publishing"} · {a.checks.join(" · ")}</p>}
          {a.meta_description && <p><b>Meta description:</b> {a.meta_description}</p>}
          {a.key_takeaway && <p><b>Key takeaway:</b> {a.key_takeaway}</p>}
          {Array.isArray(a.posts) && a.posts.length > 1 && <div><b>Variants:</b>{a.posts.map((p: any, i: number) => <div key={i} className="mt-1 rounded bg-slate-50 dark:bg-slate-800/60 p-2"><div className="text-muted-foreground">{p.channel}</div>{p.text}</div>)}</div>}
          {Array.isArray(a.beats) && <div><b>Shot-by-shot:</b><ul className="list-disc pl-4">{a.beats.map((b: any, i: number) => <li key={i}><span className="text-muted-foreground">{b.t}</span> — say: {b.say} · show: {b.show}</li>)}</ul></div>}
          {Array.isArray(a.shot_list) && <p><b>Shots:</b> {a.shot_list.join(" · ")}</p>}
          {Array.isArray(a.hashtags) && <p><b>Hashtags:</b> {a.hashtags.join(" ")}</p>}
          {a.render_hint && <p className="text-muted-foreground">{a.render_hint}</p>}
          {a.warning && <p className="text-amber-700 dark:text-amber-300">{a.warning}</p>}
      <ErrorBox error={save.error || del.error} />
    </div>}
  </div>;
}
