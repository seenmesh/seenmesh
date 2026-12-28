import { useState, type ReactNode } from "react";
import { BrandLink } from "@/components/BrandLink";
import { useBrandAccess } from "@/hooks/useBrandAccess";
import type { DraftSeed } from "./Drafts";
import { CustomerResearch, CompetitorProfiles, LaunchPlan } from "./Research";
import { DestinationsPanel } from "./Destinations";
import { WebsiteTools } from "./Website";
import { CampaignLink, MarketingResults } from "./Results";
import { PlacementTracker } from "./Placements";
import type { PlanItem } from "@/pages/Plan";

/** Each tool lives in the tasks it serves. This is the only place that maps a task code to its tool. */
const TOOLS = {
  profile: [108], listings: [401], outreach: [400], website: [324, 325, 327], competitors: [615, 706, 806],
  research: [207, 502, 503, 504, 707], results: [802, 803, 804], launch: [808],
} as const;
type Tool = keyof typeof TOOLS;

export function taskTool(item: Pick<PlanItem, "code" | "source">): Tool | undefined {
  if (item.source === "business:listings") return "listings";
  return (Object.keys(TOOLS) as Tool[]).find(tool => (TOOLS[tool] as readonly number[]).includes(item.code ?? 0));
}

/** Research, competitor and outreach evidence can start a draft, so those tasks also need the draft panel. */
export const startsDrafts = (item: Pick<PlanItem, "code" | "source">) => ["research", "competitors", "outreach"].includes(taskTool(item) ?? "");

function Disclosure({ title, children }: { title: string; children: ReactNode }) {
  const [mounted, setMounted] = useState(false);
  return <details className="min-w-0" onToggle={e => { if (e.currentTarget.open) setMounted(true); }}>
    <summary className="cursor-pointer font-medium">{title}</summary>
    {mounted && children}
  </details>;
}

function ProfileTask() {
  const { canManage } = useBrandAccess();
  return canManage
    ? <BrandLink to="/settings/marketing-profile" className="font-medium text-primary hover:underline">Open the marketing profile</BrandLink>
    : <p className="text-muted-foreground">Ask a brand owner to approve the marketing profile in Settings.</p>;
}

export function TaskTools({ pid, item, prepare }: { pid: string; item: PlanItem; prepare?: (seed: DraftSeed) => void }) {
  switch (taskTool(item)) {
    case "profile": return <ProfileTask />;
    case "launch": return <LaunchPlan pid={pid} />;
    case "listings": return <Disclosure title="Where to submit"><DestinationsPanel pid={pid} suggestions={item.suggestions?.listings} /></Disclosure>;
    case "outreach": return <Disclosure title="Track links and outreach"><PlacementTracker pid={pid} kind="outreach" draft={prepare} /><div className="mt-3"><CampaignLink /></div></Disclosure>;
    case "website": return <Disclosure title="Structured data and internal links"><WebsiteTools pid={pid} /></Disclosure>;
    case "competitors": return <Disclosure title="Competitor profiles"><CompetitorProfiles pid={pid} draft={prepare} /></Disclosure>;
    case "research": return <Disclosure title="Customer research"><CustomerResearch pid={pid} draft={prepare} /></Disclosure>;
    case "results": return <Disclosure title="Conversion tracking and results"><MarketingResults pid={pid} /></Disclosure>;
    default: return null;
  }
}
