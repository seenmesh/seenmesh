import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/time";
import { CopyButton } from "@/components/ui/copy-button";
import { Select } from "@/components/ui/input";
import { ErrorBox, Loading } from "@/components/ui/misc";

interface SchemaPage {
  title: string; url: string; found: string[]; checked: boolean; logo_in_schema: boolean;
  jsonld: { "@type": string; logo?: string };
}
interface Suggestions {
  observed_at: string; discovery?: string; hubs: number; pages: SchemaPage[];
  links: { from: string; to: string; shared: string[] }[];
}

export function WebsiteTools({ pid }: { pid: string }) {
  const [selected, setSelected] = useState("");
  const { data, isLoading, error } = useQuery({ queryKey: ["website-tools", pid], queryFn: () => api.get<Suggestions>("/brands/" + pid + "/marketing/website") });
  if (isLoading) return <Loading />;
  if (!data) return <ErrorBox error={error} />;
  const page = data.pages.find(p => p.url === selected) ?? data.pages[0];
  if (!page) return <p className="text-xs text-muted-foreground mt-2">Run a website audit to find public pages for structured data and link suggestions.</p>;
  const markup = JSON.stringify(page.jsonld, null, 2).replaceAll("<", "\\u003c");
  return <div className="text-sm mt-3 space-y-4">
    <p className="text-xs text-muted-foreground">Latest audit · {fmtDateTime(data.observed_at)} · Up to 250 pages</p>
    <section className="space-y-2">
      <h3 className="font-medium">JSON-LD draft</h3>
      <Select aria-label="Audited page" value={page.url} onChange={e => setSelected(e.target.value)}>
        {data.pages.map(p => <option key={p.url} value={p.url}>{p.url}</option>)}
      </Select>
      <p className="text-xs text-muted-foreground">{!page.checked ? "Structured data was not checked on this page." :
        page.found.length ? "Detected · " + page.found.join(", ") : "No JSON-LD detected."}
        {page.logo_in_schema && " A logo is already present."}</p>
      <div className="flex gap-2 items-start">
        <pre className="flex-1 min-w-0 bg-muted rounded p-3 overflow-x-auto text-xs">{markup}</pre>
        <CopyButton text={markup} label="Copy JSON-LD" copiedLabel="Copied" />
      </div>
      <p className="text-xs text-muted-foreground">Check each field against the visible page. Merge it into any existing {page.jsonld["@type"]} markup and validate the result before publishing.</p>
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
