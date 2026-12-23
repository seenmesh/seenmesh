import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/input";
import { ErrorBox, Loading } from "@/components/ui/misc";

interface FeedSettings { feeds: string[]; google_news: boolean }
interface FeedDetails extends FeedSettings { legacy_feeds: string[]; google_news_terms: string[] }

function urls(text: string) {
  return [...new Set(text.split("\n").map(line => line.trim()).filter(Boolean))];
}

function feedError(error: Error | null) {
  if (!(error instanceof ApiError) || error.status !== 422) return error;
  try {
    const [detail] = JSON.parse(error.message);
    return detail.msg.replace(/^Value error, /, "");
  } catch {
    return error;
  }
}

export function BrandMonitoringCard({ pid }: { pid: string }) {
  const qc = useQueryClient();
  const path = `/brands/${pid}/rss`;
  const queryKey = ["brand-rss", pid];
  const { data, error } = useQuery({ queryKey, queryFn: () => api.get<FeedDetails>(path), retry: false, staleTime: 0 });
  const [draft, setDraft] = useState<{ text: string; googleNews: boolean } | null>(null);
  const save = useMutation({
    mutationFn: (settings: FeedSettings) => api.put<FeedSettings>(path, settings),
    onSuccess: saved => {
      qc.setQueryData<FeedDetails>(queryKey, current => current && { ...current, ...saved, legacy_feeds: [] });
      setDraft(null);
      qc.invalidateQueries({ queryKey: ["job-catalog", pid] });
    },
  });
  if (error instanceof ApiError && error.status === 403) return null;
  const form = draft ?? { text: data?.feeds.join("\n") ?? "", googleNews: data?.google_news ?? false };
  const feeds = urls(form.text);
  const legacy = data?.legacy_feeds.filter(url => !feeds.includes(url)) ?? [];
  return <Card className="min-w-0">
    <CardHeader><CardTitle>Brand monitoring</CardTitle></CardHeader>
    <CardContent>
      {error ? <ErrorBox error={error} /> : !data ? <Loading /> :
        <form onSubmit={event => {
          event.preventDefault();
          save.mutate({ feeds, google_news: form.googleNews });
        }}>
          <fieldset className="min-w-0 space-y-4" disabled={save.isPending}>
            <div className="space-y-1">
              <label htmlFor="rss-feeds" className="text-sm font-medium">RSS / Atom feed URLs</label>
              <p className="text-xs text-muted-foreground">Add one URL per line for this brand’s blogs, news sources or Google Alerts.</p>
              <Textarea id="rss-feeds" rows={4} spellCheck={false} placeholder="https://example.com/blog/feed"
                value={form.text} onChange={event => setDraft({ ...form, text: event.target.value })} />
              {legacy.length > 0 && <Button type="button" variant="link" size="sm" className="px-0"
                onClick={() => setDraft({ ...form, text: [...feeds, ...legacy].join("\n") })}>
                Import previous account feeds ({legacy.length})
              </Button>}
            </div>
            <div className="space-y-1">
              <label className="flex items-center gap-2 text-sm font-medium">
                <input type="checkbox" checked={form.googleNews}
                  onChange={event => setDraft({ ...form, googleNews: event.target.checked })} />
                Include Google News searches
              </label>
              <p className="text-xs text-muted-foreground">Search Google News for this brand, its competitors and their aliases on each monitoring run.</p>
              {form.googleNews && <p className="break-words text-sm">{data.google_news_terms.join(" · ")}</p>}
            </div>
            {!feeds.length && !form.googleNews && <p className="text-xs text-muted-foreground">Monitoring skips RSS when both sources are off.</p>}
            <ErrorBox error={feedError(save.error)} />
            <div className="flex items-center gap-3">
              <Button type="submit" disabled={!draft}>Save feeds</Button>
              {save.isSuccess && !draft && <span role="status" className="text-sm">Feeds saved</span>}
            </div>
          </fieldset>
        </form>}
    </CardContent>
  </Card>;
}
