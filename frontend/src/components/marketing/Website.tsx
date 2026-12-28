import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/time";
import { CopyButton } from "@/components/ui/copy-button";
import { Select } from "@/components/ui/input";
import { ErrorBox, Loading } from "@/components/ui/misc";

interface SchemaPage {
  title: string; url: string; found: string[]; kind: string; why: string; needs?: string[];
  jsonld: Record<string, unknown>;
}
interface Suggestions {
  observed_at?: string; discovery?: string; hubs?: number; audited?: number; pages: SchemaPage[];
  links: { from: string; to: string; shared: string[] }[];
}

export function WebsiteTools({ pid }: { pid: string }) {
  const [selected, setSelected] = useState("");
  const { data, isLoading, error } = useQuery({ queryKey: ["website-tools", pid], queryFn: () => api.get<Suggestions>("/brands/" + pid + "/marketing/website") });
  if (isLoading) return <Loading />;
  if (!data) return <ErrorBox error={error} />;
  if (!data.observed_at) return <p className="text-xs text-muted-foreground mt-2">Run a website audit to find public pages for structured data and link suggestions.</p>;
  // One page can need several kinds of markup.
  const id = (p: SchemaPage) => p.kind + " " + p.url;
  const page = data.pages.find(p => id(p) === selected) ?? data.pages[0];
  const markup = page ? JSON.stringify(page.jsonld, null, 2).replaceAll("<", "\\u003c") : "";
  return <div className="text-sm mt-3 space-y-4">
    <p className="text-xs text-muted-foreground">Latest audit · {fmtDateTime(data.observed_at)} · Up to 250 pages</p>
    <section className="space-y-2">
      <h3 className="font-medium">Structured data to add{!!data.pages.length && " · " + data.pages.length + (data.pages.length === 1 ? " suggestion" : " suggestions")}</h3>
      {!page ? <p className="text-xs text-muted-foreground">No gaps found on the {data.audited ?? 0} pages checked.</p> : <>
        <Select aria-label="Structured data suggestion" value={id(page)} onChange={e => setSelected(e.target.value)}>
          {data.pages.map(p => <option key={id(p)} value={id(p)}>{p.kind} · {p.url}</option>)}
        </Select>
        <p className="text-xs text-muted-foreground">{page.why}{!!page.found.length && " Already on this page · " + page.found.join(", ") + "."}</p>
        {!!page.needs?.length && <p role="note" className="rounded border border-amber-300 bg-amber-50 p-2 text-xs dark:border-amber-800 dark:bg-amber-950">
          Before publishing, add: {page.needs.join(", ")}. The audit does not store {page.needs.length === 1 ? "this" : "these"}, so the markup below is incomplete.</p>}
        <div className="flex gap-2 items-start">
          <pre className="flex-1 min-w-0 bg-muted rounded p-3 overflow-x-auto text-xs">{markup}</pre>
          <CopyButton text={markup} label="Copy JSON-LD" copiedLabel="Copied" />
        </div>
        <p className="text-xs text-muted-foreground">Check each field against the visible page. Merge it into any existing {page.kind} markup and validate the result before publishing.</p>
      </>}
    </section>
    <section className="space-y-2">
      <h3 className="font-medium">Possible internal links</h3>
      <p className="text-xs text-muted-foreground">Sitemap and link check · {data.discovery ?? "unknown"}. Search engine indexing is separate.</p>
      {!data.hubs ? <p className="text-xs text-muted-foreground">Run a new website audit to collect internal links.</p> :
        !data.links.length && <p className="text-xs text-muted-foreground">No suggestions from the sampled pages.</p>}
      <div className="divide-y">{data.links.map(link => <div key={link.to} className="py-2 space-y-1">
        <p className="break-all"><a href={link.from} className="text-primary hover:underline" rel="noreferrer" target="_blank">{link.from}</a> → <a href={link.to} className="text-primary hover:underline" rel="noreferrer" target="_blank">{link.to}</a></p>
        <p className="text-xs text-muted-foreground">Shared terms · {link.shared.join(", ")}. Check for an existing link first.</p>
      </div>)}</div>
    </section>
  </div>;
}
