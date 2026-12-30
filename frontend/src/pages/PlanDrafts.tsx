import { ChevronLeft } from "lucide-react";
import { BrandLink as Link } from "@/components/BrandLink";
import { ContentPanel } from "@/components/marketing/Drafts";
import { Card, CardContent } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/misc";
import { useBrandId } from "@/hooks/useBrand";

/** Every draft for the brand, including ones written outside a task. */
export function PlanDraftsPage() {
  const pid = useBrandId();
  return <div>
    <Link to="/plan" className="mb-1 inline-flex h-8 items-center gap-1 text-sm text-primary hover:underline"><ChevronLeft className="h-4 w-4" /> Back to plan</Link>
    <PageHeader title="Drafts" info="Write and review articles, page copy, downloadable resources and social posts. Drafts started from a task also appear in that task." />
    <Card className="max-w-4xl"><CardContent className="pt-6"><ContentPanel key={pid} pid={pid} /></CardContent></Card>
  </div>;
}
