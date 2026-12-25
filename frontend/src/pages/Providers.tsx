import { hostedDashboard } from "@/lib/workspace";
import { ProviderLabel } from "@/components/ProviderLabel";
import { BugPlay, CircleCheck, CircleMinus, LoaderCircle, Settings } from "lucide-react";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { llmProviders } from "@/lib/llm-providers";
import { ConfigFieldInputs, cleanProviderName } from "@/components/ConnectionForm";
import { shortName } from "@/lib/provider-names";
import { api, type ProviderMeta, type Connection } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTrigger } from "@/components/ui/dialog";
import { ErrorBox, Loading } from "@/components/ui/misc";
import { Table, TableRefreshButton, TBody, TD, TH, THead, TR } from "@/components/ui/table";

export interface ProviderGroup {
  id: string;
  name: string;
  provider_keys: string[];
}

interface KeyCheck {
  position: number;
  status: "untested" | "passed" | "failed" | "incomplete" | "blocked" | "duplicate";
  checked_at?: string;
  elapsed_ms?: number;
  http_status?: number;
  reason?: keyof typeof failureHints;
  missing?: string[];
  duplicate_of?: number;
}

interface ProviderStatus extends ProviderGroup {
  editable?: ProviderGroup;
  service: string;
  checks: KeyCheck[];
  paired: boolean;
  configured: boolean;
  environment: string[];
  environment_variables: string[];
}

const credentialSections = [
  { title: "LLM", providers: [...llmProviders.values()] },
  { title: "Search and web data", providers: ["Google", "SerpApi", "DataForSEO", "Ahrefs", "Semrush", "Apify"] },
  { title: "Social platforms", providers: ["Bluesky", "Instagram", "Reddit", "X / Twitter"] },
];

function groupProviders(lists: ProviderStatus[]) {
  const byProvider = new Map<string, ProviderStatus[]>();
  for (const list of lists) {
    const [provider] = list.name.split(" · ", 1);
    if (!byProvider.has(provider)) byProvider.set(provider, []);
    byProvider.get(provider)!.push(list);
  }
  const sections: [string, ProviderStatus[]][] = [];
  for (const { title, providers } of credentialSections) {
    const rows = providers.flatMap(provider => {
      const entries = byProvider.get(provider) ?? [];
      byProvider.delete(provider);
      return entries;
    });
    if (rows.length) sections.push([title, rows]);
  }
  const other = [...byProvider.values()].flat();
  if (other.length) sections.push(["Other providers", other]);
  return sections;
}

const surfaceLabels: Record<string, string> = {
  google_ai_overview: "AI Overview", google_ai_mode: "AI Mode", google_gemini: "Gemini", bing_copilot: "Copilot",
};

type Config = Record<string, unknown>;
interface ConfigurationChange { provider_key: string; connection_id?: string; is_enabled?: boolean; config: Config }

function ProviderConfiguration({ group, refresh, close }: { group: ProviderGroup; refresh: () => Promise<unknown>; close: () => void }) {
  const providers = useQuery({ queryKey: ["providers"], queryFn: () => api.get<{ providers: ProviderMeta[] }>("/integrations/providers") });
  const connections = useQuery({ queryKey: ["system-connections"], queryFn: () => api.get<Connection[]>("/integrations/system-connections") });
  const [drafts, setDrafts] = useState<Record<string, Config>>({});
  const [enabled, setEnabled] = useState<Record<string, boolean>>({});
  const [addingSurface, setAddingSurface] = useState(false);
  const save = useMutation({
    mutationFn: (changes: ConfigurationChange[]) => api.put("/integrations/configurations", changes),
    onSuccess: async () => { await refresh(); close(); },
  });
  if (providers.error || connections.error) return <ErrorBox error={providers.error || connections.error} />;
  if (!providers.data || !connections.data) return <Loading />;
  const items = providers.data.providers.filter(p => group.provider_keys.includes(p.key))
    .sort((a, b) => a.display_name.localeCompare(b.display_name));
  const sections = items.flatMap(provider => {
    const existing = connections.data.filter(c => c.provider_key === provider.key && c.config.auth_mode !== "oauth");
    const forms: (Connection | undefined)[] = [...existing];
    const surfaces = provider.key === "serpapi_ai";
    if (!forms.length || (surfaces && addingSurface)) forms.push(undefined);
    return forms.map(conn => {
      const key = conn?.id ?? provider.key;
      const heading = surfaces ? "AI surfaces" : shortName(cleanProviderName(provider.display_name), provider.vendor, items.length);
      const fields = provider.config_fields.filter(f => !["base_url", "pds", "request_url", "headers_json", "body_template", "method", "auth_header", "links_url"].includes(f.key));
      const initial = Object.fromEntries(fields.map(f => [f.key, conn?.config[f.key] ?? f.default]));
      const config = { ...initial, ...drafts[key] };
      const surface = String(config.surface || "google_ai_overview");
      const detail = (surfaces && conn && (surfaceLabels[surface] || surface)) || (forms.length > 1 && conn?.display_name);
      return { provider, conn, key, heading, fields, initial, config, detail,
        canAdd: surfaces && !!conn && conn === existing[existing.length - 1] && !addingSurface,
        canCancel: surfaces && !conn && addingSurface };
    });
  });
  return <form onSubmit={event => {
    event.preventDefault();
    const changes = sections.flatMap(({ key, provider, conn, config, canCancel }) => {
      const edits = drafts[key];
      if (conn ? enabled[key] === undefined && (!edits || !Object.keys(edits).length) : !edits && sections.length > 1 && !canCancel) return [];
      return [{ provider_key: provider.key, connection_id: conn?.id, is_enabled: enabled[key], config: conn ? edits ?? {} : config }];
    });
    if (changes.length) save.mutate(changes);
    else close();
  }}>
    <fieldset disabled={save.isPending}>
      {group.id === "rss" && <p className="mb-3 text-sm text-muted-foreground">
        These limits apply to all brands. Manage feed URLs and Google News in each brand’s Settings → Brand monitoring.
      </p>}
      {group.id === "Apify" && <p className="mb-3 text-sm text-muted-foreground">
        Apify runs only when a configured primary fails to fetch backlinks or LinkedIn posts.
      </p>}
      {sections.map(({ key, conn, heading, detail, fields, initial, config, canAdd, canCancel }) => <section key={key} className="min-w-0 space-y-3 border-t py-4">
        <h3 className="font-semibold">{heading}</h3>
        {detail && <p className="break-all text-xs text-muted-foreground">{String(detail)}</p>}
        {conn && <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={enabled[key] ?? conn.is_enabled} onChange={event =>
            setEnabled({ ...enabled, [key]: event.target.checked })} />Use saved settings for {heading}
        </label>}
        {!conn && sections.length > 1 && !canCancel && <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={!!drafts[key]} onChange={event => {
            const checked = event.target.checked;
            setDrafts(previous => {
              const next = { ...previous };
              if (checked) next[key] = {};
              else delete next[key];
              return next;
            });
          }} />Enable {heading}
        </label>}
        <ConfigFieldInputs fields={fields} config={config} onChange={next =>
          setDrafts(previous => ({ ...previous, [key]: Object.fromEntries(Object.entries(next).filter(([field, value]) => initial[field] !== value)) }))} />
        {canAdd && <Button type="button" size="sm" variant="link" className="px-0" onClick={() => setAddingSurface(true)}>Add surface</Button>}
        {canCancel && <Button type="button" size="sm" variant="ghost" onClick={() => {
          setAddingSurface(false);
          setDrafts(previous => { const next = { ...previous }; delete next[key]; return next; });
        }}>Cancel surface</Button>}
      </section>)}
      <ErrorBox error={save.error} />
      <div className="flex justify-end gap-2 border-t pt-4">
        <Button type="button" variant="ghost" onClick={close}>Cancel</Button><Button type="submit">Save</Button>
      </div>
    </fieldset>
  </form>;
}

function StatusIcon({ ready }: { ready: boolean }) {
  const Icon = ready ? CircleCheck : CircleMinus;
  return <Icon role="img" aria-label={ready ? "Configured" : "Not configured"}
    className={`h-5 w-5 ${ready ? "text-emerald-600 dark:text-emerald-400" : "text-muted-foreground"}`} />;
}

const failureHints = {
  credentials: "The provider rejected the credentials. Check for typos, expired keys or revoked access.",
  access: "Check the provider account’s API permissions and billing plan.",
  quota: "The provider reported a rate or quota limit. Check available usage before retrying.",
  timeout: "The provider timed out. Check connectivity and try again.",
  upstream: "The provider reported a server error. Try again later.",
  endpoint: "Check the API endpoint and network connectivity from the server.",
  failed: "The check failed. Verify the credentials, service access and provider status.",
};

function checkHint(check: KeyCheck) {
  switch (check.status) {
    case "passed": return "The provider health check succeeded.";
    case "failed": return failureHints[check.reason ?? "failed"];
    case "incomplete": return `Missing ${check.missing?.join(", ")} at position ${check.position}. Keep the values in both lists aligned.`;
    case "blocked": return "Check the provider URL in the deployment environment before testing this key.";
    case "duplicate": return `This entry repeats position ${check.duplicate_of}. Test that entry instead.`;
    case "untested": return "This credential hasn’t been tested yet.";
  }
}

const checkLabels = { untested: "Not tested", passed: "Passed", failed: "Failed", incomplete: "Incomplete", blocked: "Check URL", duplicate: "Duplicate" };

function CredentialCheck({ group, check }: { group: ProviderStatus; check: KeyCheck }) {
  const qc = useQueryClient();
  const label = `${group.paired ? "Pair" : "Key"} ${check.position}`;
  const name = `${group.name} ${label}`;
  const testable = ["untested", "passed", "failed"].includes(check.status);
  const action = testable ? "Test connection" : "View setup details";
  const timing = check.checked_at && `Last tested ${new Date(check.checked_at).toLocaleString()} · ${check.elapsed_ms} ms`;
  const result = checkLabels[check.status] + (check.http_status ? ` · HTTP ${check.http_status}` : "");
  const test = useMutation({
    mutationFn: () => api.post<KeyCheck>(`/integrations/provider-status/${group.provider_keys[0]}/${check.position}/test`),
    retry: false,
    onSuccess: result => qc.setQueryData<ProviderStatus[]>(["provider-status"], rows => rows?.map(row =>
      row.id !== group.id ? row : { ...row, checks: row.checks.map(c => c.position === result.position ? result : c) })),
  });
  const color = check.status === "passed" ? "text-emerald-700 dark:text-emerald-400"
    : check.status === "failed" ? "text-destructive"
    : ["incomplete", "blocked"].includes(check.status) ? "text-amber-700 dark:text-amber-400" : "text-muted-foreground";
  return <Dialog>
    <div className="flex items-center gap-2 whitespace-nowrap py-0.5 text-xs">
      <span className="min-w-10 font-medium">{label}</span>
      <span role="status" className={`mr-auto ${color}`} tabIndex={timing ? 0 : undefined}
        data-tooltip={timing && !test.isPending ? `${result} · ${timing}. ${checkHint(check)}` : undefined}>
        {test.isPending ? "Testing…" : checkLabels[check.status]}
      </span>
      <DialogTrigger asChild>
        <Button variant="ghost" size="icon" className="h-8 w-8" aria-label={`${action} for ${name}`} data-tooltip={action}
          disabled={test.isPending} onClick={() => { if (testable) test.mutate(); }}>
          {test.isPending ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <BugPlay className="h-4 w-4" />}
        </Button>
      </DialogTrigger>
    </div>
    <DialogContent title={name} description={`Health check for ${group.service}`} className="max-w-md" bodyClassName="space-y-3 text-sm">
      {test.isPending ? <p role="status">Testing connection…</p>
        : test.isError ? <p role="alert" className="text-destructive">Couldn’t run the test. Refresh and try again.</p>
        : <div role="status" className="space-y-3">
          <p className={`font-medium ${color}`}>{result}</p>
          <p>{checkHint(check)}</p>
          {timing && <p className="text-xs text-muted-foreground">{timing}</p>}
        </div>}
      <div className="space-y-2 border-t pt-3">
        {group.environment_variables.map(variable => <div key={variable} className="flex items-center gap-2">
          <StatusIcon ready={group.environment.includes(variable) && !check.missing?.includes(variable)} />
          <code className="break-all text-xs">{variable}</code>
        </div>)}
        {group.paired && <p className="text-xs text-muted-foreground">Both values come from position {check.position} in their comma-separated lists.</p>}
      </div>
    </DialogContent>
  </Dialog>;
}

export function DataProviderStatus() {
  const status = useQuery({ queryKey: ["provider-status"], queryFn: () => api.get<ProviderStatus[]>("/integrations/provider-status") });
  return <div className="max-w-5xl">
    <div className="mb-4 flex items-start justify-between gap-3">
      <div className="space-y-1 text-sm text-muted-foreground">
        <p>Set credentials in <code>{hostedDashboard ? "cloud/.env" : "core/.env"}</code> and recreate the services to apply changes. Paired values match by comma position.</p>
        <p>Hover over a status to review the last result. Testing a connection may use provider quota or incur charges.</p>
      </div>
      <TableRefreshButton refreshing={status.isFetching} onRefresh={() => status.refetch()} />
    </div>
    {status.error ? <ErrorBox error={status.error} /> : !status.data ? <Loading /> : !status.data.length ? <p>No data providers found.</p> :
    <Table aria-label="Data providers" className="provider-status-table"><THead><TR><TH>Provider</TH><TH>Environment variables</TH><TH>Status</TH><TH>Key checks</TH></TR></THead>
      {groupProviders(status.data).map(([title, rows]) => <TBody key={title} aria-label={title}>
        <TR><TH scope="rowgroup" colSpan={4} className="bg-muted text-foreground">{title}</TH></TR>
        {rows.map(group => <TR key={group.id}>
          <TD><div className="flex items-center gap-1">
            <ProviderLabel id={group.id} name={group.name} />
            {group.editable && <ConfigureProvider group={group.editable} />}
          </div></TD>
          <TD>{!group.environment_variables.length && "—"}{group.environment_variables.map(name =>
            <div key={name} className="flex items-center gap-2 py-0.5"><StatusIcon ready={group.environment.includes(name)} />
              <code className="break-all text-xs">{name}</code></div>)}</TD>
          <TD>{!group.environment_variables.length ? "Built in" : group.configured ? "Configured" : "Not configured"}</TD>
          <TD className="min-w-48">{group.checks?.length
            ? group.checks.map(check => <CredentialCheck key={check.position} group={group} check={check} />)
            : <span className="text-muted-foreground">—</span>}</TD>
        </TR>)}
      </TBody>)}
    </Table>}
  </div>;
}

export function ConfigureProvider({ group }: { group: ProviderGroup }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const refresh = () => Promise.all(["system-connections", "llm-settings", "job-catalog", "overview"].map(key =>
    qc.invalidateQueries({ queryKey: [key] })));
  return <Dialog open={open} onOpenChange={setOpen}>
    <DialogTrigger asChild>
      <Button variant="ghost" size="icon" className="h-8 w-8" aria-label={`Configure ${group.name}`} data-tooltip="Configure provider">
        <Settings className="h-4 w-4" />
      </Button>
    </DialogTrigger>
    <DialogContent title={`Configure ${group.name}`} drawer
      description="Changes apply to all accounts on this installation.">
      <ProviderConfiguration group={group} refresh={refresh} close={() => setOpen(false)} />
    </DialogContent>
  </Dialog>;
}
