import type { DraftSeed } from "@/components/marketing/Drafts";
import { Button } from "@/components/ui/button";
import { BrandLink } from "@/components/BrandLink";
import { CopyButton } from "@/components/ui/copy-button";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { fmtInt, fmtPct } from "@/lib/utils";

interface CitationPrompt {
  prompt: string; provider: string; own_cited: number; cited_instead: [string, number][];
  samples?: number; mentioned?: number; models?: string[]; examples?: Record<string, string>;
}

function external(url?: string) {
  return url && /^https?:\/\//i.test(url) ? url : undefined;
}

export function CitationEvidence({ prompts, prepare }: { prompts: CitationPrompt[]; prepare?: (seed: DraftSeed) => void }) {
  return <section className="space-y-2">
    <h3 className="font-medium">Sources cited for your prompts</h3>
    <div className="divide-y">
      {prompts.map((p, i) => <div key={i} className="py-2 space-y-1">
        <p>{p.prompt}</p>
        <p className="text-xs text-muted-foreground">{p.provider}{p.models?.length ? " · " + p.models.join(", ") : ""}
          {p.samples != null && <> · {p.samples} {p.samples === 1 ? "sample" : "samples"}</>}{p.mentioned != null && " · Brand mentioned in " + fmtPct(p.mentioned)} · Site cited in {fmtPct(p.own_cited)} of samples</p>
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
          {p.cited_instead.map(([domain, n]) => {
            const url = external(p.examples?.[domain]);
            return <span key={domain}>{url ? <a className="text-primary hover:underline" href={url} target="_blank" rel="noreferrer">{domain}</a> : domain} × {n}</span>;
          })}
        </div>
        {prepare && <Button size="sm" variant="outline" onClick={() => prepare({ topic: p.prompt, kind: "article" })}>Prepare a sourced answer</Button>}
      </div>)}
    </div>
    <p className="text-xs text-muted-foreground">Review the cited pages. Add a clear answer and supporting evidence to the most relevant page on your site.</p>
    <BrandLink className="text-primary text-xs hover:underline" to="/geo/answers">Review AI answers</BrandLink>
  </section>;
}

interface Comparison { title: string; url_suggestion: string; outline: string[] }
export function ComparisonBriefs({ pages, prepare }: { pages: Comparison[]; prepare?: (seed: DraftSeed) => void }) {
  return <section className="space-y-2">
    <h3 className="font-medium">Suggested comparisons</h3>
    <div className="divide-y">
      {pages.map(p => <div key={p.url_suggestion} className="flex items-start gap-2 py-2">
        <details className="flex-1 min-w-0">
          <summary className="cursor-pointer">{p.title} <span className="block text-xs text-muted-foreground break-all">{p.url_suggestion}</span></summary>
          <ol className="mt-2 list-decimal pl-5 space-y-1 text-sm">{p.outline.map((line, i) => <li key={i}>{line}</li>)}</ol>
        </details>
        {prepare && <Button size="sm" variant="outline" aria-label={"Prepare comparison for " + p.title} onClick={() => prepare({ topic: p.title, kind: "article" })}>Draft</Button>}
        <CopyButton text={[p.title, p.url_suggestion, ...p.outline.map(l => "- " + l)].join("\n")} label={"Copy outline for " + p.title} copiedLabel="Outline copied" />
      </div>)}
    </div>
  </section>;
}

interface LandingPage { landing_page: string; sessions: number; conversions: number | null; conversion_rate: number | null }
function pagePath(url: string) {
  try { return new URL(url).pathname; } catch { return url; }
}
export function ConversionEvidence({ pages, median, prepare }: { pages: LandingPage[]; median: number; prepare?: (seed: DraftSeed) => void }) {
  return <section className="space-y-2">
    <h3 className="font-medium">Low-converting pages <span className="text-xs text-muted-foreground font-normal">· Last 28 days · Site median {fmtPct(median, 2)}</span></h3>
    <Table><THead><TR><TH>Landing page</TH><TH className="text-right">Sessions</TH><TH className="text-right">Conversions</TH><TH className="text-right">Rate</TH>{prepare && <TH />}</TR></THead>
      <TBody>{pages.map(p => <TR key={p.landing_page}>
        <TD className="max-w-xs break-all">{external(p.landing_page) ? <a href={p.landing_page} className="text-primary hover:underline" target="_blank" rel="noreferrer">{p.landing_page}</a> : p.landing_page}</TD>
        <TD className="text-right tabular-nums">{fmtInt(p.sessions)}</TD><TD className="text-right tabular-nums">{fmtInt(p.conversions)}</TD><TD className="text-right tabular-nums">{fmtPct(p.conversion_rate, 2)}</TD>
        {prepare && <TD className="text-right"><Button size="sm" variant="outline" aria-label={"Draft page copy for " + pagePath(p.landing_page)}
          onClick={() => prepare({ topic: ("Clearer offer and call to action for " + pagePath(p.landing_page)).slice(0, 400), kind: "page_copy" })}>Draft copy</Button></TD>}
      </TR>)}</TBody>
    </Table>
    <p className="text-xs text-muted-foreground">Start with the busiest page. Test one clearer call to action, then compare conversions per session after the change. To improve existing text, paste it into a Review copy draft below.</p>
  </section>;
}

interface PageSet {
  pattern: string; url_pattern: string; count: number;
  keywords: { keyword: string; impressions: number | null; covered_by: string | null }[];
}
export function PageSetEvidence({ sets, prepare }: { sets: PageSet[]; prepare?: (seed: DraftSeed) => void }) {
  return <section className="space-y-2">
    <h3 className="font-medium">Repeating search patterns</h3>
    <div className="divide-y">
      {sets.map(set => <details key={set.pattern} className="py-2" open={sets.length === 1 || undefined}>
        <summary className="cursor-pointer">{set.pattern} <span className="text-xs text-muted-foreground">· {fmtInt(set.count)} {set.count === 1 ? "search" : "searches"}</span>
          <span className="block text-xs text-muted-foreground break-all">Suggested URL: {set.url_pattern}</span></summary>
        <Table><THead><TR><TH>Search</TH><TH className="text-right">Impressions</TH><TH>Existing page</TH>{prepare && <TH />}</TR></THead>
          <TBody>{set.keywords.map(k => <TR key={k.keyword}>
            <TD>{k.keyword}</TD><TD className="text-right tabular-nums">{fmtInt(k.impressions)}</TD>
            <TD className="max-w-xs break-all">{k.covered_by ?? "—"}</TD>
            {prepare && <TD className="text-right">{!k.covered_by && <Button size="sm" variant="outline" aria-label={"Draft a page for " + k.keyword}
              onClick={() => prepare({ topic: k.keyword.slice(0, 400), kind: "page_copy" })}>Draft page</Button>}</TD>}
          </TR>)}</TBody>
        </Table>
        {set.count > set.keywords.length && <p className="mt-1 text-xs text-muted-foreground">Showing {set.keywords.length} of {fmtInt(set.count)} searches.</p>}
      </details>)}
    </div>
    <p className="text-xs text-muted-foreground">Impressions cover the last 90 days. Give every page something only it has, such as its own data, examples or screenshots. Start with a few pages and do not publish near-duplicates.</p>
  </section>;
}
