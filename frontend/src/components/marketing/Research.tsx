import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { fmtDate, fmtDateTime } from "@/lib/time";
import { useBrandAccess } from "@/hooks/useBrandAccess";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { ErrorBox, Loading } from "@/components/ui/misc";
import { BrandLink } from "@/components/BrandLink";
import type { DraftSeed } from "./Drafts";
import { CampaignLink, Comparison } from "./Results";

interface Source { text: string; url?: string; at: string; entity?: string }
interface Group { topic: string; intent: string; about?: "brand" | "competitors"; count: number; examples: Source[] }
interface Research {
  groups: Group[];
  questions: { query: string; impressions: number; page: string }[];
}
interface Competitor {
  name: string; id: string; topic: string; notes: string;
  pages: { url: string; title: string; observed_at: string; changed_at?: string; additions: string[]; prices_added: string[]; prices_removed: string[] }[];
}

function SourceLink({ url, label }: { url?: string; label: string }) {
  return url && /^https?:\/\//i.test(url) ? <a className="text-primary hover:underline break-words" href={url} target="_blank" rel="noreferrer">{label}</a> : <span>{label}</span>;
}

export function CustomerResearch({ pid, draft }: { pid: string; draft?: (seed: DraftSeed) => void }) {
  const { canEdit } = useBrandAccess();
  const { data, isLoading, error } = useQuery({ queryKey: ["customer-research", pid], queryFn: () => api.get<Research>("/brands/" + pid + "/marketing/research") });
  if (isLoading) return <Loading />;
  if (!data) return <ErrorBox error={error} />;
  return <div className="space-y-4 text-sm mt-2">
    <p className="text-muted-foreground text-xs">Last 90 days · Public conversations and searches are leads. Check the sources before using customer language in your profile.</p>
    {!data.groups.length && <section>
      <h3 className="font-medium">Customer questions and concerns</h3>
      <p className="text-muted-foreground text-xs mt-2">No relevant mentions collected. Run mention monitoring to find conversations.</p>
    </section>}
    {([["brand", "What people say about your brand"], ["competitors", "What people say about competitors"]] as const).map(([about, heading]) => {
      const groups = data.groups.filter(g => (g.about ?? "brand") === about);
      return !!groups.length && <section key={about}>
        <h3 className="font-medium">{heading}</h3>
        {about === "competitors" && <p className="text-muted-foreground text-xs mt-1">Complaints and questions about alternatives show what buyers want. Use them for positioning, not as claims about a competitor.</p>}
        <div className="divide-y">{groups.map(g => <details key={g.topic + g.intent} className="py-2">
          <summary className="cursor-pointer">{g.topic} · {g.intent.replaceAll("_", " ")} <span className="text-muted-foreground">({g.count})</span></summary>
          <ul className="list-disc ml-5 my-2 space-y-2">{g.examples.map((e, i) => <li key={i}>
            <SourceLink url={e.url} label={e.text} /> <span className="text-xs text-muted-foreground">{about === "competitors" && e.entity ? e.entity + " · " : ""}{fmtDate(e.at)}</span>
          </li>)}</ul>
        </details>)}</div>
      </section>;
    })}
    <section>
      <h3 className="font-medium">Questions in Search Console</h3>
      {!data.questions.length && <p className="text-muted-foreground text-xs mt-2">No search questions found. Check your Search Console property and latest import.</p>}
      <div className="divide-y">{data.questions.map((q, i) => <div className="flex flex-wrap items-center gap-2 py-2" key={i}>
        <div className="flex-1 min-w-40">
          <p>{q.query}</p>
          <p className="text-xs text-muted-foreground">{q.impressions} impressions · <SourceLink url={q.page} label="Review existing page" /></p>
        </div>
        {canEdit && draft && <Button variant="outline" size="sm" onClick={() => draft({ topic: q.query, kind: "lead_magnet" })}>Prepare resource</Button>}
      </div>)}</div>
    </section>
  </div>;
}

export function CompetitorProfiles({ pid, draft }: { pid: string; draft?: (seed: DraftSeed) => void }) {
  const { data, isLoading, error } = useQuery({ queryKey: ["competitor-profiles", pid], queryFn: () => api.get<Competitor[]>("/brands/" + pid + "/marketing/competitors") });
  const { canEdit } = useBrandAccess();
  if (isLoading) return <Loading />;
  if (!data) return <ErrorBox error={error} />;
  return <div className="space-y-3 text-sm mt-2">
    <p className="text-xs text-muted-foreground">Price and text changes are dated observations. Verify current claims on the linked page before publishing.</p>
    {!data.length && <p>Add a competitor and watch its product or pricing page to collect evidence.</p>}
    <div className="divide-y">{data.map(c => <details className="py-2" key={c.id}>
      <summary className="font-medium cursor-pointer">{c.name} <span className="text-muted-foreground text-xs font-normal">· {c.pages.length} observed pages</span></summary>
      {c.notes && <p className="my-2 whitespace-pre-line text-muted-foreground break-words">{c.notes}</p>}
      {!c.pages.length && <p className="mt-2 text-xs text-muted-foreground">No successful page observations yet.</p>}
      {c.pages.map(p => <div className="my-3 space-y-1" key={p.url}>
        <SourceLink url={p.url} label={p.title || p.url} />
        <p className="text-xs text-muted-foreground">Observed {fmtDateTime(p.observed_at)}{p.changed_at && " · Changed " + fmtDate(p.changed_at)}</p>
        {!!p.prices_added.length && <p>Appeared · {p.prices_added.join(", ")}</p>}
        {!!p.prices_removed.length && <p>Removed · {p.prices_removed.join(", ")}</p>}
        {!!p.additions.length && <ul className="pl-5 list-disc">{p.additions.map((s, i) => <li className="break-words" key={i}>{s}</li>)}</ul>}
      </div>)}
      {canEdit && draft && <Button size="sm" variant="outline" className="mt-2"
        onClick={() => draft({ topic: c.topic, kind: "article" })}>Prepare comparison</Button>}
    </details>)}</div>
  </div>;
}

interface Launch { name: string; day: string; completed: string[] }
interface Schedule extends Launch { steps: { key: string; task: string; due: string }[] }
export function LaunchPlan({ pid }: { pid: string }) {
  const { canEdit } = useBrandAccess();
  const qc = useQueryClient();
  const url = "/brands/" + pid + "/marketing/launch";
  const queryKey = ["launch-plan", pid];
  const { data, isLoading, error } = useQuery({ queryKey, queryFn: () => api.get<Schedule | null>(url) });
  const [edit, setEdit] = useState<Launch>();
  const save = useMutation({
    mutationFn: (value: Launch | null) => value ? api.put<Schedule>(url, value) : api.delete(url).then(() => null),
    onSuccess: schedule => {
      qc.setQueryData(queryKey, schedule);
      qc.invalidateQueries({ queryKey: ["marketing-results", pid] });
      setEdit(undefined);
    },
  });
  if (isLoading) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  const form = edit || { name: "", day: "", completed: [] };
  // Each step opens the task or page where that work is done.
  const shortcuts: Record<string, [string, string]> = {
    page: ["/plan", "Open plan"], kit: ["/plan?code=401", "Submission kit"], destinations: ["/plan?code=401", "Directories"],
    posts: ["/plan/drafts", "Drafts"], responses: ["/brand/mentions", "Mentions"],
  };
  return <div className="space-y-3 text-sm">
    {!data && <p className="text-muted-foreground">Set a launch date to see a checklist from two weeks before release through two weeks after. Steps are tracked here. No jobs or messages are scheduled.</p>}
    {canEdit && (edit || !data) ? <form className="space-y-3" onSubmit={e => { e.preventDefault(); save.mutate(form); }}>
      <Field label="Launch name"><Input aria-label="Launch name" required maxLength={140} value={form.name} onChange={e => setEdit({ ...form, name: e.target.value })} /></Field>
      <Field label="Launch date"><Input aria-label="Launch date" type="date" required value={form.day} onChange={e => setEdit({ ...form, day: e.target.value })} /></Field>
      <Button size="sm" disabled={save.isPending || !form.name.trim() || !form.day}>{data ? "Update checklist" : "Create checklist"}</Button>
      {data && <Button type="button" variant="ghost" size="sm" onClick={() => setEdit(undefined)}>Cancel</Button>}
    </form> : data && <>
      <div className="flex flex-wrap gap-2 items-center"><h3 className="font-medium">{data.name} · {fmtDate(data.day)}</h3>
        {canEdit && <Button variant="ghost" size="sm" disabled={save.isPending} onClick={() => setEdit({ name: data.name, day: data.day, completed: data.completed })}>Edit</Button>}
      </div>
      <div className="divide-y">{data.steps.map(step => {
        const checked = data.completed.includes(step.key);
        const shortcut = shortcuts[step.key];
        return <div key={step.key} className="flex items-center gap-3 flex-wrap py-2">
          <span className="text-xs text-muted-foreground w-24">{fmtDate(step.due)}</span>
          <label className="flex flex-1 min-w-40 items-center gap-2">
            <input type="checkbox" checked={checked} disabled={!canEdit || save.isPending}
              onChange={() => save.mutate({ name: data.name, day: data.day, completed: checked ? data.completed.filter(k => k !== step.key) : [...data.completed, step.key] })} />
            <span className={checked ? "line-through text-muted-foreground" : ""}>{step.task}</span>
          </label>
          {shortcut && <BrandLink className="text-primary text-xs hover:underline" to={shortcut[0]}>{shortcut[1]}</BrandLink>}
        </div>;
      })}</div>
      <details>
        <summary className="cursor-pointer font-medium">Results since launch</summary>
        <div className="mt-2"><Comparison pid={pid} publication={{ id: "launch" }} /></div>
      </details>
      <CampaignLink />
      {canEdit && <Button size="sm" variant="ghost" className="text-muted-foreground" disabled={save.isPending}
        onClick={() => { if (window.confirm("Clear this launch checklist and its comparison? Drafts and placements will stay.")) save.mutate(null); }}>Clear launch</Button>}
    </>}
    <ErrorBox error={save.error} />
  </div>;
}
