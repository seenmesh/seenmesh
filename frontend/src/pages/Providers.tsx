import { fmtDateTime } from "@/lib/time";
import { hostedDashboard } from "@/lib/workspace";
import { ProviderLabel } from "@/components/ProviderLabel";
import { BugPlay, CircleCheck, CircleMinus, KeyRound, LoaderCircle, Settings } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { llmProviders } from "@/lib/llm-providers";
import { ConfigFieldInputs, cleanProviderName } from "@/components/ConnectionForm";
import { shortName } from "@/lib/provider-names";
import { api, type ProviderMeta, type Connection } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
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
  checks: KeyCheck[];
  paired: boolean;
  configured: boolean;
  // Variables that currently have a value, from the environment or saved here.
  environment: string[];
  environment_variables: string[];
  // Keys that can be saved here, and those whose saved value is in use.
  editable_variables?: string[];
  saved?: string[];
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
  if (other.length) sections.push(["Built in", other]);
  return sections;
}

function useProviderStatus() {
  return useQuery({ queryKey: ["provider-status"], queryFn: () => api.get<ProviderStatus[]>("/integrations/provider-status") });
}

function useSystemConnections() {
  return useQuery({ queryKey: ["system-connections"], queryFn: () => api.get<Connection[]>("/integrations/system-connections") });
}

type Config = Record<string, unknown>;
interface ConfigurationChange { provider_key: string; connection_id?: string; is_enabled?: boolean; config: Config }

function ProviderConfiguration({ group, refresh, close }: { group: ProviderGroup; refresh: () => Promise<unknown>; close: () => void }) {
  const providers = useQuery({ queryKey: ["providers"], queryFn: () => api.get<{ providers: ProviderMeta[] }>("/integrations/providers") });
  const connections = useSystemConnections();
  const [drafts, setDrafts] = useState<Record<string, Config>>({});
  const [enabled, setEnabled] = useState<Record<string, boolean>>({});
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
    if (!forms.length) forms.push(undefined);
    return forms.map(conn => {
      const key = conn?.id ?? provider.key;
      const heading = shortName(cleanProviderName(provider.display_name), provider.vendor, items.length);
      const fields = provider.config_fields.filter(f => !["base_url", "pds", "request_url", "headers_json", "body_template", "method", "auth_header", "links_url"].includes(f.key));
      const initial = Object.fromEntries(fields.map(f => [f.key, conn?.config[f.key] ?? f.default]));
      const config = { ...initial, ...drafts[key] };
      const detail = forms.length > 1 && conn?.display_name;
      return { provider, conn, key, heading, fields, initial, config, detail };
    });
  });
  return <form onSubmit={event => {
    event.preventDefault();
    const changes = sections.flatMap(({ key, provider, conn, config }) => {
      const edits = drafts[key];
      if (conn ? enabled[key] === undefined && (!edits || !Object.keys(edits).length) : !edits && sections.length > 1) return [];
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
      {sections.map(({ key, conn, heading, detail, fields, initial, config }) => <section key={key} className="min-w-0 space-y-3 border-t py-4">
        <h3 className="font-semibold">{heading}</h3>
        {detail && <p className="break-all text-xs text-muted-foreground">{String(detail)}</p>}
        {conn && <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={enabled[key] ?? conn.is_enabled} onChange={event =>
            setEnabled({ ...enabled, [key]: event.target.checked })} />Use saved settings for {heading}
        </label>}
        {!conn && sections.length > 1 && <label className="flex items-center gap-2 text-sm">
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

function canTest(check: KeyCheck) {
  return ["untested", "passed", "failed"].includes(check.status);
}

type TestState = "pending" | "error" | undefined;

function useCredentialTests(groups: ProviderStatus[]) {
  const qc = useQueryClient();
  const [states, setStates] = useState<Record<string, TestState>>({});
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const batch = useRef<AbortController | null>(null);
  useEffect(() => () => batch.current?.abort(), []);

  const eligible = groups.map(group => ({ group, checks: group.checks?.filter(canTest) ?? [] }))
    .filter(entry => entry.checks.length);
  const busy = !!progress || Object.values(states).includes("pending");

  async function run(group: ProviderStatus, check: KeyCheck) {
    const id = `${group.id}:${check.position}`;
    setStates(prev => ({ ...prev, [id]: "pending" }));
    try {
      const result = await api.post<KeyCheck>(`/integrations/provider-status/${group.provider_keys[0]}/${check.position}/test`);
      qc.setQueryData<ProviderStatus[]>(["provider-status"], rows => rows?.map(row =>
        row.id !== group.id ? row : { ...row, checks: row.checks.map(c => c.position === result.position ? result : c) }));
      setStates(prev => ({ ...prev, [id]: undefined }));
    } catch {
      setStates(prev => ({ ...prev, [id]: "error" }));
    }
  }

  async function runAll() {
    if (busy || !eligible.length) return;
    const controller = new AbortController();
    batch.current = controller;
    setProgress({ done: 0, total: eligible.reduce((n, entry) => n + entry.checks.length, 0) });
    // Limit concurrent providers and check each provider’s keys in order.
    const queue = eligible.values();
    async function worker() {
      for (const { group, checks } of queue) {
        for (const check of checks) {
          if (controller.signal.aborted) return;
          await run(group, check);
          setProgress(prev => prev && { ...prev, done: prev.done + 1 });
        }
      }
    }
    await Promise.all(Array.from({ length: Math.min(3, eligible.length) }, worker));
    batch.current = null;
    setProgress(null);
  }

  return { states, busy, progress, run, runAll, hasTests: eligible.length > 0, reset: () => setStates({}) };
}

function CredentialCheck({ group, check, tests }: {
  group: ProviderStatus; check: KeyCheck; tests: ReturnType<typeof useCredentialTests>;
}) {
  const state = tests.states[`${group.id}:${check.position}`];
  const pending = state === "pending";
  const label = `${group.paired ? "Pair" : "Key"} ${check.position}`;
  const name = `${group.name} ${label}`;
  const timing = check.checked_at && `Last tested ${fmtDateTime(check.checked_at)} · ${check.elapsed_ms} ms`;
  const result = checkLabels[check.status] + (check.http_status ? ` · HTTP ${check.http_status}` : "");
  const color = pending ? "text-muted-foreground"
    : state === "error" || check.status === "failed" ? "text-destructive"
    : check.status === "passed" ? "text-emerald-700 dark:text-emerald-400"
    : ["incomplete", "blocked"].includes(check.status) ? "text-amber-700 dark:text-amber-400" : "text-muted-foreground";
  const hint = pending ? undefined
    : state === "error" ? "Couldn’t run the test. Refresh and try again."
    : timing ? `${result} · ${timing}. ${checkHint(check)}` : checkHint(check);
  return <div className="flex items-center gap-2 whitespace-nowrap py-0.5 text-xs">
    <span className="min-w-10 font-medium">{label}</span>
    <span role="status" className={`mr-auto ${color}`} tabIndex={hint ? 0 : undefined} data-tooltip={hint}>
      {pending ? "Testing…" : state === "error" ? "Test error" : checkLabels[check.status]}
    </span>
    {canTest(check) && <Button variant="ghost" size="icon" className="h-8 w-8" aria-label={`Test connection for ${name}`}
      data-tooltip="Test connection" disabled={pending || !!tests.progress} onClick={() => tests.run(group, check)}>
      {pending ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <BugPlay className="h-4 w-4" />}
    </Button>}
  </div>;
}

export function DataProviderStatus() {
  const status = useProviderStatus();
  const sections = groupProviders(status.data ?? []);
  const tests = useCredentialTests(sections.flatMap(([, rows]) => rows));
  return <div className="max-w-5xl">
    <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
      <div className="space-y-1 text-sm text-muted-foreground">
        <p>Select the key beside a provider to save its credentials here. A value set in <code>{hostedDashboard ? "cloud/.env" : "core/.env"}</code> takes priority and can only be changed there. Paired values match by comma position.</p>
        <p>Hover over a status to review the last result. Select Test to check all available keys and pairs. Checks may use provider quota or incur charges.</p>
      </div>
      <div className="flex shrink-0 items-center gap-2 self-end sm:self-start">
        <TableRefreshButton refreshing={status.isFetching} disabled={tests.busy} onRefresh={() => { tests.reset(); status.refetch(); }} />
        <Button type="button" size="sm" variant="outline" onClick={tests.runAll}
          disabled={status.isFetching || !!status.error || tests.busy || !tests.hasTests}
          data-tooltip="Test all configured keys and pairs">
          {tests.progress ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <BugPlay className="h-4 w-4" />}
          <span aria-live="polite">{tests.progress ? `Testing… ${tests.progress.done}/${tests.progress.total}` : "Test"}</span>
        </Button>
      </div>
    </div>
    {status.error ? <ErrorBox error={status.error} /> : !status.data ? <Loading /> : !status.data.length ? <p>No data providers found.</p> :
    <Table aria-label="Data providers" className="provider-status-table"><THead><TR><TH>Provider</TH><TH>Credentials</TH><TH>Status</TH><TH>Key checks</TH></TR></THead>
      {sections.map(([title, rows]) => <TBody key={title} aria-label={title}>
        <TR><TH scope="rowgroup" colSpan={4} className="bg-muted text-foreground">{title}</TH></TR>
        {rows.map(group => <TR key={group.id}>
          <TD><div className="flex items-center gap-1">
            <ProviderLabel id={group.id} name={group.name} />
            {group.editable && <ConfigureProvider group={group.editable} />}
            {!!group.editable_variables?.length && <EditCredentials group={group} />}
          </div></TD>
          <TD>{!group.environment_variables.length && "—"}{group.environment_variables.map(name =>
            <div key={name} className="flex items-center gap-2 py-0.5"><StatusIcon ready={group.environment.includes(name)} />
              <code className="break-all text-xs">{name}</code>
              {group.environment.includes(name) && <span className="whitespace-nowrap text-xs text-muted-foreground">
                {group.saved?.includes(name) ? "Saved here" : "Environment"}</span>}</div>)}</TD>
          <TD>{!group.environment_variables.length ? "Built in" : group.configured ? "Configured" : "Not configured"}</TD>
          <TD className="min-w-48">{group.checks?.length
            ? group.checks.map(check => <CredentialCheck key={check.position} group={group} check={check} tests={tests} />)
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
      description="Changes apply to all workspaces on this installation.">
      <ProviderConfiguration group={group} refresh={refresh} close={() => setOpen(false)} />
    </DialogContent>
  </Dialog>;
}

function CredentialForm({ group, close }: { group: ProviderStatus; close: () => void }) {
  const qc = useQueryClient();
  const [values, setValues] = useState<Record<string, string>>({});
  const [removed, setRemoved] = useState<Record<string, boolean>>({});
  const save = useMutation({
    mutationFn: (changes: Record<string, string>) => api.put("/integrations/credentials", { values: changes }),
    onSuccess: async () => {
      await Promise.all(["provider-status", "system-connections", "llm-settings", "job-catalog", "overview"].map(key =>
        qc.invalidateQueries({ queryKey: [key] })));
      close();
    },
  });
  const fields = group.editable_variables ?? [];
  return <form onSubmit={event => {
    event.preventDefault();
    const changes = Object.fromEntries(fields.flatMap(name =>
      removed[name] ? [[name, ""]] : values[name]?.trim() ? [[name, values[name]]] : []));
    if (Object.keys(changes).length) save.mutate(changes);
    else close();
  }}>
    <fieldset disabled={save.isPending} className="space-y-4">
      <p className="text-sm text-muted-foreground">
        Values are encrypted and can’t be viewed again. Separate several keys with commas.
        {group.paired && " Keep paired values in the same order."}
      </p>
      {fields.map(name => {
        const saved = !!group.saved?.includes(name);
        const locked = group.environment.includes(name) && !saved;
        return <div key={name} className="space-y-1.5">
          <label htmlFor={`credential-${name}`} className="block text-sm font-medium"><code>{name}</code></label>
          <Input id={`credential-${name}`} type="password" autoComplete="off" spellCheck={false}
            disabled={locked || !!removed[name]} value={values[name] ?? ""}
            placeholder={locked ? "Set in the deployment environment" : saved ? "Saved. Enter a new value to replace it." : "Not set"}
            onChange={event => setValues({ ...values, [name]: event.target.value })} />
          {locked && <p className="text-xs text-muted-foreground">Change this value in the deployment environment.</p>}
          {saved && <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={!!removed[name]} onChange={event =>
              setRemoved({ ...removed, [name]: event.target.checked })} />Remove the saved value
          </label>}
        </div>;
      })}
      <ErrorBox error={save.error} />
      <div className="flex justify-end gap-2 border-t pt-4">
        <Button type="button" variant="ghost" onClick={close}>Cancel</Button><Button type="submit">Save</Button>
      </div>
    </fieldset>
  </form>;
}

function EditCredentials({ group }: { group: ProviderStatus }) {
  const [open, setOpen] = useState(false);
  return <Dialog open={open} onOpenChange={setOpen}>
    <DialogTrigger asChild>
      <Button variant="ghost" size="icon" className="h-8 w-8" aria-label={`Edit credentials for ${group.name}`} data-tooltip="Edit credentials">
        <KeyRound className="h-4 w-4" />
      </Button>
    </DialogTrigger>
    <DialogContent title={`Credentials for ${group.name}`} drawer
      description="Credentials apply to all workspaces on this installation.">
      <CredentialForm group={group} close={() => setOpen(false)} />
    </DialogContent>
  </Dialog>;
}
