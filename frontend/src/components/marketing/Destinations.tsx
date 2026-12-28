import { Fragment, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, ExternalLink } from "lucide-react";
import { api } from "@/lib/api";
import { fmtDate } from "@/lib/time";
import { CsvExportButton } from "@/components/ui/csv-export";
import { RowSelection, SelectAllRows, SelectRow } from "@/components/ui/row-selection";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { HeaderFilter, useColumnFilters } from "@/components/ui/header-filter";
import { useNumericSort } from "@/components/ui/numeric-sort";
import { SearchBox } from "@/components/ui/search-box";
import { ErrorBox, Loading } from "@/components/ui/misc";
import { PlacementTracker, TrackButton, useTracker } from "./Placements";
import { ListingKit } from "./Profile";
import "./destinations.css";

interface Destination {
  key: string; route: string; eligibility: string | null; catalog: string; citations: number; referring: boolean; synced_at: string;
  slug: string; name: string; type: string; website_url: string | null; submission_url: string | null; logo_url: string | null; description: string | null; audience: string | null; pricing: string | null; pricing_note: string | null; link_type: string | null; domain_rating: number | null; monthly_traffic: number | null; categories: string[]; subreddit: any }
interface Listings { matches: number; available: boolean; total: number; filtered?: boolean; matched_tags?: string[]; destinations: Destination[]; reddit: { count: number; subreddits: Destination[] }; audiences: string[] }

const actions: Record<string, string> = { submit: "Submit", visit: "Visit", pricing: "Pricing", login: "Sign in", research: "Research" };

interface Suggestion { name: string; domain: string; for: string }

export function DestinationsPanel({ pid, all = false, suggestions = [] }: { pid: string; all?: boolean; suggestions?: Suggestion[] }) {
  const [catalog, setCatalog] = useState("");
  const [limit, setLimit] = useState(40);
  const tracker = useTracker(pid);
  const suggested = suggestions.filter(s => /^[a-z0-9.-]+$/i.test(s.domain) &&
    !tracker.data?.placements?.some(p => p.key === "listing:" + s.domain));
  const [audience, setAudience] = useState("");
  const [q, setQ] = useState("");
  const filters = useColumnFilters<Destination>();
  const sort = useNumericSort<Destination>({ rating: d => d.domain_rating });
  const [showReddit, setShowReddit] = useState(false);
  const params = new URLSearchParams({ limit: String(limit) });
  if (catalog) params.set("catalog", catalog);
  if (audience) params.set("audience", audience);
  if (q.trim()) params.set("q", q.trim());
  const { data, isLoading, isPlaceholderData, error } = useQuery({ queryKey: ["plan-listings", pid, audience, q, catalog, limit], placeholderData: previous => previous, queryFn: () => api.get<Listings>(`/brands/${pid}/plan/listings?${params}`) });
  const fields = {
    place: (d: Destination) => [d.name, d.description],
    type: (d: Destination) => d.type, rating: (d: Destination) => d.domain_rating ?? "—", pricing: (d: Destination) => d.pricing ?? "—",
  };
  const places = sort.apply(filters.apply(isPlaceholderData ? [] : data?.destinations, fields));
  const subreddits = sort.apply(filters.apply(isPlaceholderData ? [] : data?.reddit.subreddits, fields));
  const destinations = [...places, ...subreddits];
  const link = (d: Destination) => d.submission_url || d.website_url || undefined;
  const action = (d: Destination) => {
    const record = tracker.data?.placements?.find(p => p.key === d.key);
    const url = link(d);
    return <div className="flex items-center gap-1 flex-wrap justify-end">
      {url && /^https?:\/\//i.test(url) && <a className="inline-flex items-center gap-1 text-xs text-primary hover:underline whitespace-nowrap"
        href={url} target="_blank" rel="noreferrer">{d.type === "subreddit" ? "Open" : (actions[d.route] ?? "Visit")} <ExternalLink className="h-3 w-3" /></a>}
      {d.website_url && <TrackButton pid={pid} record={record} seed={{ kind: "listing", name: d.name, site_url: d.website_url,
        cost: d.pricing ?? "", requirements: [d.eligibility, d.pricing_note].filter(Boolean).join(" · ") }} />}
    </div>;
  };
  return (
    <div className="plan-directory mt-3 min-w-0 space-y-3">
      <details><summary className="cursor-pointer font-medium text-sm">Submission kit</summary><ListingKit pid={pid} /></details>
      {!!suggested.length && <details className="text-sm">
        <summary className="font-medium cursor-pointer">Common review sites · {suggested.length}</summary>
        <div className="divide-y">{suggested.map(row => <div key={row.domain} className="flex gap-2 items-center py-1">
          <a href={"https://" + row.domain} className="text-primary hover:underline" target="_blank" rel="noreferrer">{row.name}</a>
          <span className="text-xs text-muted-foreground flex-1">{row.for}</span>
          <TrackButton pid={pid} seed={{ kind: "listing", name: row.name, site_url: "https://" + row.domain }} />
        </div>)}</div>
      </details>}
      <PlacementTracker pid={pid} kind={all ? undefined : "listing"} />
      <ErrorBox error={error} />
      {isLoading ? <Loading /> : error ? null : !data?.available ? (
        <p className="text-xs text-muted-foreground">The submission list is waiting for its first sync.</p>
      ) : (
        <RowSelection rows={destinations} rowKey={d => d.slug}>
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <Select aria-label="Directory source" className="w-auto max-w-full" value={catalog} onChange={e => { setCatalog(e.target.value); setLimit(40); setAudience(""); }}>
            <option value="">Recommended</option>
            <option value="awesome-submitlist">Awesome Submitlist</option>
            <option value="marketingskills">Marketing Skills · reviewed</option>
            <option value="research">Research only</option>
          </Select>
          <SearchBox placeholder="Search places…" value={q} onSearch={setQ} />
          <CsvExportButton filename="submission-destinations.csv" rows={destinations} columns={[
            { key: "name", label: "Place", value: d => d.name }, { key: "type", label: "Type", value: d => d.type },
            { key: "audience", label: "Audience", value: d => d.audience }, { key: "rating", label: "DR", value: d => d.domain_rating },
            { key: "source", label: "Source", value: d => d.catalog }, { key: "route", label: "Route", value: d => d.route },
            { key: "conditions", label: "Conditions", value: d => d.pricing_note }, { key: "eligibility", label: "Eligibility", value: d => d.eligibility },
            { key: "pricing", label: "Pricing", value: d => d.pricing }, { key: "url", label: "URL", value: link },
          ]} />
        </div>
        {catalog === "research" && <p className="text-xs mb-2 text-muted-foreground">Unreviewed sites from Marketing Skills. Check eligibility, cost and submission rules before applying.</p>}
        <Table className="plan-directory-table" containerClassName="rounded-md border bg-white dark:bg-slate-900">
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
                <TD className="min-w-40 max-w-64">
                  <div className="font-medium">{d.name}</div>
                  <div className="text-xs text-muted-foreground">
                    {d.catalog === "marketingskills" ? "Marketing Skills" : "Awesome Submitlist"}
                    {d.synced_at && <span> · {fmtDate(d.synced_at)}</span>}
                    {!!d.citations && <span> · Cited in {d.citations} AI answers</span>}
                    {d.referring && <span> · Known referring site</span>}
                  </div>
                  <div className="directory-compact text-xs mt-1">
                    <div>{[d.type, d.audience, d.domain_rating != null ? "DR " + d.domain_rating : null].filter(Boolean).join(" · ")}</div>
                    <div>{[d.pricing || "Unknown cost", d.pricing_note].filter(Boolean).join(" · ")}</div>
                  </div>
                  {(d.description || d.eligibility) && <details className="text-xs mt-1">
                    <summary className="cursor-pointer text-muted-foreground">Details</summary>
                    {d.description && <p>{d.description}</p>}{d.eligibility && <p>{d.eligibility}</p>}
                  </details>}
                </TD>
                <TD className="whitespace-nowrap text-xs text-muted-foreground">{d.type}</TD>
                <TD className="max-w-xs text-xs text-muted-foreground"><span className="line-clamp-2" data-tooltip={d.audience ?? ""}>{d.audience ?? "—"}</span></TD>
                <TD className="text-right tabular-nums text-xs">{d.domain_rating ?? "—"}</TD>
                <TD className="text-xs text-muted-foreground min-w-28">{d.pricing ?? "Unknown"}
                  {d.pricing_note && <p className="mt-1 max-w-52">{d.pricing_note}</p>}</TD>
                <TD className="text-right">{action(d)}</TD>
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
                    <TD className="pl-9"><div className="font-medium">{d.name}</div>
                      {d.description && <div className="text-xs text-muted-foreground line-clamp-2" data-tooltip={d.description}>{d.description}</div>}
                      <div className="text-xs text-muted-foreground">Check the community rules before posting.</div>
                    </TD>
                    <TD className="text-xs text-muted-foreground">subreddit</TD>
                    <TD className="max-w-xs text-xs text-muted-foreground"><span className="line-clamp-2" data-tooltip={d.audience ?? ""}>{d.audience ?? "—"}</span></TD>
                    <TD className="text-right tabular-nums text-xs">{d.domain_rating ?? "—"}</TD>
                    <TD className="text-xs text-muted-foreground">—</TD>
                    <TD className="text-right">{action(d)}</TD>
                  </TR>
                ))}
              </Fragment>
            )}
          </TBody>
        </Table>
        {data.matches > limit && <div className="mt-2 flex items-center justify-between text-xs text-muted-foreground">
          <span>Showing {limit} of {data.matches} · Search to narrow results</span>
          {limit < 200 && <Button size="sm" variant="outline" onClick={() => setLimit(limit + 40)}>Show more</Button>}
        </div>}
        </RowSelection>
      )}
    </div>
  );
}
