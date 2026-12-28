import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Mail, Pencil, Plus, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import { fmtDate, fmtDateTime } from "@/lib/time";
import { useBrandAccess } from "@/hooks/useBrandAccess";
import { creditAmount, useAccountUsage } from "@/hooks/useAccountUsage";
import { hostedDashboard } from "@/lib/workspace";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { ErrorBox, Loading } from "@/components/ui/misc";
import { BrandLink } from "@/components/BrandLink";
import type { DraftSeed } from "./Drafts";
import { Comparison } from "./Results";

type Kind = "listing" | "outreach";
interface Form {
  kind: Kind; name: string; site_url: string; public_url: string | null; claimed: boolean; monitor: boolean;
  submitted_on: string | null; published_on: string | null; note: string; cost: string; requirements: string; status: string;
}
interface RecordRow extends Form {
  id: string; key: string; checked_at: string | null; confirmed?: boolean;
  evidence: { status?: string; reason?: string; retry?: string; profile?: boolean; linked?: boolean; link?: { href: string; rel: string[] } };
}
interface Lead { name: string; site_url: string; citations: number; referring: boolean }
interface Mention { name: string; site_url: string; url: string; title: string; at: string; mentions: number }
interface Tracker { placements: RecordRow[]; opportunities: Lead[]; has_referrals: boolean; mentions?: Mention[] }
interface Seed { kind: Kind; name?: string; site_url?: string; public_url?: string | null; cost?: string; requirements?: string }
const statuses: Record<string, string> = { planned: "Planned", submitted: "Submitted", published: "Published", rejected: "Rejected", skipped: "Skipped" };
const path = (pid: string) => "/brands/" + pid + "/marketing/placements";

export function useTracker(pid: string) {
  return useQuery({ queryKey: ["placements", pid], queryFn: () => api.get<Tracker>(path(pid)) });
}

function useRefresh(pid: string) {
  const qc = useQueryClient();
  return () => {
    for (const group of ["placements", "plan-listings", "marketing-results", "plan"]) {
      qc.invalidateQueries({ queryKey: [group, pid] });
    }
    qc.invalidateQueries({ queryKey: ["account-usage"] });
  };
}

export function TrackButton({ pid, seed, record, label = "Track" }: { pid: string; seed: Seed; record?: RecordRow; label?: string }) {
  const { canEdit } = useBrandAccess();
  const [open, setOpen] = useState(false);
  if (!canEdit) return null;
  return <Dialog open={open} onOpenChange={setOpen}>
    <Button size="sm" variant="ghost" onClick={() => setOpen(true)} aria-label={(record ? "Edit " : label + " ") + (seed.name || "placement")}>
      {record ? <Pencil className="w-3 h-3" /> : <Plus className="w-3 h-3" />}{record ? "Edit" : label}
    </Button>
    {open && <DialogContent title={record ? "Edit placement" : "Track a placement"} className="max-w-xl" description="Save a private record for this brand. Submissions and outreach stay with you.">
      <PlacementForm pid={pid} seed={seed} record={record} close={() => setOpen(false)} />
    </DialogContent>}
  </Dialog>;
}

function PlacementForm({ pid, seed, record, close }: { pid: string; seed: Seed; record?: RecordRow; close: () => void }) {
  const refresh = useRefresh(pid);
  const [form, setForm] = useState<Form>(() => ({
    kind: record?.kind ?? seed.kind, name: record?.name ?? seed.name ?? "", site_url: record?.site_url ?? seed.site_url ?? "",
    public_url: record?.public_url ?? seed.public_url ?? null, claimed: record?.claimed ?? false, monitor: record?.monitor ?? false,
    status: record?.status ?? "planned", cost: record?.cost ?? seed.cost?.slice(0, 80) ?? "",
    submitted_on: record?.submitted_on ?? null, published_on: record?.published_on ?? null,
    note: record?.note ?? "", requirements: record?.requirements ?? seed.requirements?.slice(0, 1000) ?? "",
  }));
  const finish = () => { refresh(); close(); };
  const save = useMutation({ mutationFn: () => api.put(path(pid) + (record ? "?record_id=" + record.id : ""), { ...form,
    claimed: form.kind === "listing" && form.claimed,
    monitor: !["skipped", "rejected"].includes(form.status) && !!form.public_url && form.monitor,
  }), onSuccess: finish });
  const remove = useMutation({ mutationFn: () => api.delete(path(pid) + "/" + record?.id), onSuccess: finish });
  return <form className="space-y-3" onSubmit={e => { e.preventDefault(); save.mutate(); }}>
    <div className="grid grid-cols-2 gap-3">
      <Field label="Type"><Select aria-label="Placement type" disabled={!!record || !!seed.site_url} value={form.kind} onChange={e => setForm({ ...form, kind: e.target.value as Kind })}>
        <option value="listing">Directory listing</option><option value="outreach">Backlink or community</option>
      </Select></Field>
      <Field label="Status"><Select aria-label="Placement status" value={form.status} onChange={e => setForm({ ...form, status: e.target.value,
        published_on: e.target.value === "published" && !form.published_on ? new Date().toLocaleDateString("en-CA") : form.published_on })}>
        {Object.entries(statuses).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
      </Select></Field>
    </div>
    <Field label="Destination"><Input required aria-label="Destination" maxLength={300} value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} /></Field>
    <Field label="Website or community URL"><Input type="url" required readOnly={!!record} aria-label="Destination website" value={form.site_url} onChange={e => setForm({ ...form, site_url: e.target.value })} /></Field>
    <Field label="Public profile or article URL"><Input type="url" required={form.status === "published"} aria-label="Public URL" value={form.public_url || ""} onChange={e => setForm({ ...form, public_url: e.target.value || null })} /></Field>
    <div className="grid grid-cols-2 gap-3">
      <Field label="Submitted on"><Input type="date" aria-label="Submitted on" value={form.submitted_on || ""} onChange={e => setForm({ ...form, submitted_on: e.target.value || null })} /></Field>
      <Field label="Published on" help={form.status === "published" ? "Used to compare results before and after." : undefined}><Input type="date" aria-label="Published on" value={form.published_on || ""} onChange={e => setForm({ ...form, published_on: e.target.value || null })} /></Field>
    </div>
    <Field label="Cost and currency"><Input aria-label="Cost and currency" maxLength={80} value={form.cost} onChange={e => setForm({ ...form, cost: e.target.value })} /></Field>
    <Field label="Requirements or community rules"><Textarea aria-label="Requirements" rows={2} className="min-h-14" maxLength={1000} value={form.requirements} onChange={e => setForm({ ...form, requirements: e.target.value })} /></Field>
    <Field label="Notes and follow-up"><Textarea aria-label="Notes and follow-up" rows={2} className="min-h-14" maxLength={1000} value={form.note} onChange={e => setForm({ ...form, note: e.target.value })} /></Field>
    {form.kind === "listing" && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.claimed} onChange={e => setForm({ ...form, claimed: e.target.checked })} />I have claimed this profile</label>}
    {form.public_url && !["skipped", "rejected"].includes(form.status) && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.monitor} onChange={e => setForm({ ...form, monitor: e.target.checked })} />
      Check weekly during scheduled outcome jobs · 1 crawl URL per check</label>}
    <ErrorBox error={save.error || remove.error} />
    <div className="flex gap-2">
      <Button size="sm" disabled={save.isPending || remove.isPending}>Save placement</Button>
      <Button type="button" size="sm" variant="ghost" onClick={close}>Cancel</Button>
      {record && <Button type="button" size="sm" variant="ghost" className="ml-auto text-destructive" disabled={save.isPending || remove.isPending}
        onClick={() => { if (window.confirm("Remove this tracking record and stop its checks? The public page stays online.")) remove.mutate(); }}>Stop tracking</Button>}
    </div>
  </form>;
}

function PlacementRow({ pid, row }: { pid: string; row: RecordRow }) {
  const { canEdit } = useBrandAccess();
  const refresh = useRefresh(pid);
  const { data: usage } = useAccountUsage(hostedDashboard && canEdit && !!row.public_url);
  const rate = usage?.credit_rates?.crawl_urls;
  const check = useMutation({ mutationFn: () => api.post(path(pid) + "/" + row.id + "/check"), onSuccess: refresh });
  const ev = row.evidence;
  return <div className="space-y-1.5 py-3 text-xs">
    <div className="flex items-center gap-2 flex-wrap">
      <a className="text-primary text-sm hover:underline font-medium break-all" href={row.public_url || row.site_url} target="_blank" rel="noreferrer">{row.name}</a>
      <Badge variant="muted">{statuses[row.status]}</Badge>
      {row.kind === "listing" && <span>{row.claimed ? "Claimed" : "Claim unconfirmed"}</span>}
      <span className="ml-auto"><TrackButton pid={pid} seed={row} record={row} /></span>
    </div>
    <div className="flex flex-wrap gap-x-3 gap-y-1 text-muted-foreground">
      {row.submitted_on && <span>Submitted {fmtDate(row.submitted_on)}</span>}
      {row.published_on && <span>Published {fmtDate(row.published_on)}</span>}
      {row.cost && <span>{row.cost}</span>}
      {row.monitor && <span>Weekly checks on</span>}
    </div>
    {row.requirements && <p className="break-words">Requirements · {row.requirements}</p>}
    {row.note && <p className="whitespace-pre-line break-words">{row.note}</p>}
    {row.public_url && !["skipped", "rejected"].includes(row.status) && <>
      <div className="flex flex-wrap gap-2 items-center">
        {row.kind === "listing" && <span>Profile · {ev.profile ? "Verified" : row.confirmed ? "Confirmed by you" : "Unconfirmed"}</span>}
        <span>Direct link · {ev.linked ? "Verified" : ev.linked === false ? "Not found" : "Unconfirmed"}</span>
        {!!ev.link?.rel.length && <Badge variant="outline">{ev.link.rel.join(", ")}</Badge>}
        {canEdit && <Button size="sm" variant="outline" disabled={check.isPending} onClick={() => check.mutate()}>
          <RefreshCw className="h-3 w-3" /> {check.isPending ? "Checking…" : "Check · " + (rate == null ? "1 crawl URL" : creditAmount(rate))}
        </Button>}
      </div>
      {row.checked_at && <p className="text-muted-foreground">{fmtDateTime(row.checked_at)} · {ev.retry ? "The page could not be read this time. Showing the last confirmed result. " + ev.retry : ev.reason}</p>}
      {row.kind === "listing" && ev.status === "blocked" && !row.confirmed && <p>To count this listing, set the status to Published and tick “I have claimed this profile”.</p>}
    </>}
    {row.status === "published" && (row.published_on ? <details>
      <summary className="cursor-pointer font-medium">Results since publication</summary>
      <div className="mt-2 text-sm"><Comparison pid={pid} publication={row} /></div>
    </details> : <p className="text-muted-foreground">Add the publication date to compare results before and after.</p>)}
    <ErrorBox error={check.error} />
  </div>;
}

function PitchButton({ draft, site, target }: { draft?: (seed: DraftSeed) => void; site: string; target: string }) {
  const { canEdit } = useBrandAccess();
  if (!draft || !canEdit) return null;
  return <Button size="sm" variant="ghost" aria-label={"Draft an outreach email to " + site}
    onClick={() => draft({ kind: "pitch", topic: "Outreach to " + site, target })}><Mail className="h-3 w-3" />Draft email</Button>;
}

export function PlacementTracker({ pid, kind, draft }: { pid: string; kind?: Kind; draft?: (seed: DraftSeed) => void }) {
  const { data, error, isLoading } = useTracker(pid);
  const records = (data?.placements ?? []).filter(row => !kind || row.kind === kind);
  return <section className="space-y-1 mt-3">
    <div className="flex items-center justify-between gap-2">
      <h3 className="font-medium text-sm">Tracked placements · {records.length}</h3>
      <TrackButton pid={pid} seed={{ kind: kind ?? "listing" }} label="Add" />
    </div>
    {isLoading && <Loading />}
    <ErrorBox error={error} />
    {!records.length && data && <p className="text-xs text-muted-foreground">Track applications, published URLs and follow-ups here.</p>}
    <div className="divide-y">{records.map(row => <PlacementRow key={row.id} row={row} pid={pid} />)}</div>
    {kind !== "listing" && !!data?.opportunities?.length && <details className="pt-2 text-sm">
      <summary className="font-medium cursor-pointer">Link opportunities · {data.opportunities.length}</summary>
      <p className="text-xs text-muted-foreground mt-2">Ranked by AI answers citing each domain in the latest run. {data.has_referrals ? "Sites without a known backlink appear first." : "Backlink data is unavailable."}</p>
      <div className="divide-y">{data.opportunities.map(lead => <div key={lead.name} className="flex items-center gap-2 flex-wrap py-1.5">
        <a className="text-primary hover:underline break-all" href={lead.site_url} target="_blank" rel="noreferrer">{lead.name}</a>
        <span className="text-xs text-muted-foreground">{lead.citations} cited answers{lead.referring ? " · Known referring site" : ""}</span>
        <span className="ml-auto flex items-center"><PitchButton draft={draft} site={lead.name} target={lead.site_url} /><TrackButton pid={pid} seed={{ ...lead, kind: "outreach" }} /></span>
      </div>)}</div>
    </details>}
    {kind !== "listing" && data && <details className="pt-2 text-sm">
      <summary className="font-medium cursor-pointer">Mentions without a link · {data.mentions?.length ?? 0}</summary>
      <p className="text-xs text-muted-foreground mt-2">Articles that name your brand on sites with no known backlink. Track one to check its page for a link, or ask the author to add one.</p>
      {!data.mentions?.length && <p className="text-xs text-muted-foreground mt-1">No article mentions found yet. Posts and videos are left out because they cannot carry an added link. <BrandLink className="text-primary hover:underline" to="/settings/data-sources">Add news or RSS feeds</BrandLink> to find more.</p>}
      <div className="divide-y">{data.mentions?.map(m => <div key={m.name} className="flex items-center gap-2 flex-wrap py-1.5">
        <a className="text-primary hover:underline break-all" href={m.url} target="_blank" rel="noreferrer">{m.title || m.name}</a>
        <span className="text-xs text-muted-foreground">{m.name} · {fmtDate(m.at)}{m.mentions > 1 ? " · " + m.mentions + " mentions" : ""}</span>
        <span className="ml-auto flex items-center"><PitchButton draft={draft} site={m.name} target={m.url} /><TrackButton pid={pid} seed={{ kind: "outreach", name: m.name, site_url: m.site_url, public_url: m.url }} /></span>
      </div>)}</div>
    </details>}
  </section>;
}
