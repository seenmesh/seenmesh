import { useState, type ReactNode } from "react";
import { BriefcaseBusiness } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Select } from "@/components/ui/input";
import { ContentPanel, type DraftSeed } from "./Drafts";
import { CustomerResearch, CompetitorProfiles, LaunchPlan } from "./Research";
import { DestinationsPanel } from "./Destinations";
import { WebsiteTools } from "./Website";
import { MarketingResults } from "./Results";
import { PlacementTracker } from "./Placements";
import type { PlanItem } from "@/pages/Plan";

const sections = {
  drafts: "Drafts and copy review", placements: "Listings and links", research: "Customer research",
  competitors: "Competitor profiles", website: "Structured data and internal links", launch: "Launch checklist", results: "Results and conversion tracking",
};
type Tool = keyof typeof sections;

export function PlanTools({ pid }: { pid: string }) {
  const [open, setOpen] = useState(false);
  const [tool, setTool] = useState<Tool>("drafts");
  const [seed, setSeed] = useState<DraftSeed>();
  const draft = (next: DraftSeed) => { setSeed(next); setTool("drafts"); };
  return <Dialog open={open} onOpenChange={setOpen}>
    <Button size="sm" variant="outline" onClick={() => setOpen(true)}><BriefcaseBusiness className="h-4 w-4" />Plan tools</Button>
    {open && <DialogContent title="Plan tools" className="max-w-4xl" bodyClassName="space-y-5">
      <Select aria-label="Plan tool" className="sm:max-w-xs" value={tool} onChange={e => { setSeed(undefined); setTool(e.target.value as Tool); }}>
        {Object.entries(sections).map(([k, name]) => <option key={k} value={k}>{name}</option>)}
      </Select>
      {tool === "drafts" && <ContentPanel pid={pid} seed={seed} />}
      {tool === "placements" && <DestinationsPanel pid={pid} all />}
      {tool === "research" && <CustomerResearch pid={pid} draft={draft} />}
      {tool === "competitors" && <CompetitorProfiles pid={pid} draft={draft} />}
      {tool === "website" && <WebsiteTools pid={pid} />}
      {tool === "launch" && <LaunchPlan pid={pid} jump={setTool} />}
      {tool === "results" && <MarketingResults pid={pid} />}
    </DialogContent>}
  </Dialog>;
}

function Disclosure({ title, children }: { title: string; children: ReactNode }) {
  const [mounted, setMounted] = useState(false);
  return <details className="min-w-0" onToggle={e => { if (e.currentTarget.open) setMounted(true); }}>
    <summary className="cursor-pointer font-medium">{title}</summary>
    {mounted && children}
  </details>;
}

export function TaskTools({ pid, item }: { pid: string; item: PlanItem }) {
  const code = item.code ?? 0;
  if (code === 401 || item.source === "business:listings") return <Disclosure title="Where to submit">
    <DestinationsPanel pid={pid} suggestions={item.suggestions?.listings} />
  </Disclosure>;
  if ([324, 325, 327].includes(code)) return <Disclosure title="Structured data and internal links"><WebsiteTools pid={pid} /></Disclosure>;
  if (code === 400) return <Disclosure title="Track links and outreach"><PlacementTracker pid={pid} kind="outreach" /></Disclosure>;
  if ([615, 706, 806].includes(code)) return <Disclosure title="Competitor profiles"><CompetitorProfiles pid={pid} /></Disclosure>;
  if ([502, 503, 504, 707, 207].includes(code)) return <Disclosure title="Customer research"><CustomerResearch pid={pid} /></Disclosure>;
  if ([802, 803, 804].includes(code)) return <Disclosure title="Conversion tracking and results"><MarketingResults pid={pid} /></Disclosure>;
  return null;
}
