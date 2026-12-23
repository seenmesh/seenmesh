import { useState } from "react";
import { ExternalLink, Search } from "lucide-react";
import { Input } from "@/components/ui/input";

const groups = [
  {
    title: "Search, shopping & AI",
    platforms: [
      ["Google Ads", "Search, Display & YouTube", "https://ads.google.com/"],
      ["OpenAI Ads", "ChatGPT", "https://ads.openai.com/"],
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

const platformCount = groups.reduce((count, group) => count + group.platforms.length, 0);

export function PaidTrafficPlatforms() {
  const [query, setQuery] = useState("");
  const term = query.trim().toLowerCase();
  const matches = groups.map(({ title, platforms }) => ({
    title,
    platforms: platforms.filter(([name, channel]) => [name, channel, title].some(text => text.toLowerCase().includes(term))),
  })).filter(group => group.platforms.length);

  return (
    <details open className="rounded-md border p-3">
      <summary className="cursor-pointer font-semibold text-primary">{platformCount} ad platforms</summary>
      <section aria-label="Ad platforms" className="mt-3">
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
      </section>
    </details>
  );
}
