import { useState } from "react";
import { ChevronRight, ExternalLink, Megaphone, Search } from "lucide-react";
import { Dialog, DialogContent, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";

const groups = [
  {
    title: "Search & shopping",
    platforms: [
      ["Google Ads", "Search, Display & YouTube", "https://ads.google.com/"],
      ["Microsoft Ads", "Search & display", "https://ads.microsoft.com/"],
      ["Amazon Ads", "Ecommerce & product search", "https://advertising.amazon.com/"],
      ["Baidu Ads", "Search & display in China", "https://e.baidu.com/"],
      ["Yandex Direct", "Search & display", "https://direct.yandex.com/"],
    ],
  },
  {
    title: "Social & communities",
    platforms: [
      ["Meta Ads", "Facebook & Instagram", "https://www.facebook.com/adsmanager/"],
      ["TikTok Ads", "Short video", "https://ads.tiktok.com/"],
      ["LinkedIn Ads", "B2B & professional audiences", "https://www.linkedin.com/campaignmanager/"],
      ["Reddit Ads", "Communities & social", "https://ads.reddit.com/"],
      ["X Ads", "Social & technology", "https://ads.x.com/"],
      ["Pinterest Ads", "Visual discovery", "https://ads.pinterest.com/"],
      ["Snapchat Ads", "Social & short video", "https://ads.snapchat.com/"],
      ["Quora Ads", "Q&A & research", "https://business.quora.com/"],
    ],
  },
  {
    title: "Display, native & programmatic",
    platforms: [
      ["Taboola", "Native advertising", "https://www.taboola.com/"],
      ["Outbrain", "Native advertising", "https://www.outbrain.com/"],
      ["PropellerAds", "Display & push notifications", "https://www.propellerads.com/"],
      ["AdRoll", "Display & retargeting", "https://www.adroll.com/"],
      ["StackAdapt", "Programmatic advertising", "https://www.stackadapt.com/"],
      ["The Trade Desk", "Programmatic advertising", "https://www.thetradedesk.com/"],
      ["Criteo", "Retargeting & display", "https://www.criteo.com/"],
    ],
  },
  {
    title: "Apps & audio",
    platforms: [
      ["Unity Ads", "Mobile apps & games", "https://unity.com/products/unity-ads"],
      ["Apple Ads", "App Store search", "https://ads.apple.com/"],
      ["Spotify Ads", "Audio advertising", "https://ads.spotify.com/"],
    ],
  },
] as const;

function PlatformList() {
  const [query, setQuery] = useState("");
  const term = query.trim().toLowerCase();
  const matches = groups.map(({ title, platforms }) => ({
    title,
    platforms: platforms.filter(([name, channel]) => [name, channel, title].some(text => text.toLowerCase().includes(term))),
  })).filter(group => group.platforms.length);

  return (
    <>
      <div className="relative">
        <Search aria-hidden="true" className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
        <Input type="search" aria-label="Search ad platforms" placeholder="Search platforms or channels" className="pl-9"
          value={query} onChange={event => setQuery(event.target.value)} />
      </div>
      {!matches.length && <p role="status" className="mt-5 text-sm text-muted-foreground">No matching platforms. Try a different name or channel.</p>}
      {matches.map(({ title, platforms }) => (
        <section key={title} className="mt-5">
          <h3 className="mb-1 text-xs font-semibold text-muted-foreground">{title}</h3>
          <ul className="divide-y divide-border">
            {platforms.map(([name, channel, url]) => (
              <li key={name}>
                <a href={url + "?utm_source=seenmesh"} target="_blank" rel="noopener noreferrer"
                  className="group flex min-h-11 flex-wrap items-center justify-between gap-x-3 gap-y-0.5 rounded-md py-2 text-sm hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring">
                  <span className="inline-flex items-center gap-1.5 font-medium text-primary group-hover:underline">
                    {name}<ExternalLink aria-hidden="true" className="h-3.5 w-3.5" />
                    <span className="sr-only">(opens in a new tab)</span>
                  </span>
                  <span className="text-xs text-muted-foreground">{channel}</span>
                </a>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </>
  );
}

export function PaidTrafficPlatforms() {
  return (
    <Dialog>
      <DialogTrigger className="mb-5 flex w-full items-center gap-3 rounded-lg border bg-card px-4 py-3 text-left hover:border-primary/50 focus-visible:ring-2 focus-visible:ring-ring">
        <Megaphone aria-hidden="true" className="h-5 w-5 shrink-0 text-primary" />
        <span className="flex flex-1 flex-wrap items-center gap-x-3 gap-y-1">
          <span className="font-medium text-sm">Paid traffic platforms</span>
          <span className="rounded-md bg-muted px-2 py-0.5 text-xs text-muted-foreground">Optional</span>
          <span className="text-xs text-muted-foreground">You pay the platform directly if you run ads.</span>
        </span>
        <ChevronRight aria-hidden="true" className="h-4 w-4 shrink-0 text-muted-foreground" />
      </DialogTrigger>
      <DialogContent drawer title="Paid traffic platforms"
        description="Explore platforms for your audience. Opening a link is free. You set your budget and pay for ads on the platform you choose.">
        <PlatformList />
      </DialogContent>
    </Dialog>
  );
}
