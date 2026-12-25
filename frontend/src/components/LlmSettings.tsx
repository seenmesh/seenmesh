import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import CreatableSelect from "react-select/creatable";
import { Plus, RefreshCw, X } from "lucide-react";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { ErrorBox, Loading } from "@/components/ui/misc";

interface Choice { source: string; model: string }
interface VisibilityChoice extends Choice { sampling?: Sampling }
interface Sampling { grounding: boolean }
interface Option {
  id: string; label: string; provider: string; available: boolean; can_analyze: boolean;
  model: string; analysis_model: string; sampling?: Sampling; search_models?: string[]; fixed_models?: Record<string, string>;
}
interface SettingsData { options: Option[]; analyst: Choice | null; chat: Choice | null; visibility: VisibilityChoice[] }

function ModelPicker({ purpose, choice, data, onChange, others = [] }: {
  purpose: "Analysis" | "Chat" | "Visibility"; others?: Choice[]; choice: Choice | null; data: SettingsData; onChange: (value: Choice | null) => void;
}) {
  const qc = useQueryClient();
  const visibility = purpose === "Visibility";
  const emptyLabel = { Analysis: "Automatic", Chat: "Use analysis model", Visibility: "Choose provider" }[purpose];
  const options = data.options.filter(o => visibility || o.can_analyze);
  const selected = options.find(o => o.id === choice?.source);
  const taken = (source: string, model: string) => others.some(c => c.source === source && c.model === model);
  const fixed = selected?.fixed_models;
  const queryKey = ["llm-models", selected?.id];
  const path = "/integrations/llm-settings/models?" + new URLSearchParams({ source: selected?.id ?? "" });
  const catalog = useQuery({ queryKey, queryFn: () => api.get<string[]>(path), enabled: !!selected && !fixed,
    staleTime: query => query.state.data?.length ? Infinity : 0, gcTime: Infinity, refetchOnWindowFocus: false, retry: false });
  const models = new Set(fixed ? Object.keys(fixed) : [choice?.model, ...(catalog.data ?? []), selected?.model, selected?.analysis_model]
    .filter((model): model is string => !!model));
  const refresh = useMutation({
    mutationFn: (source: string) => api.get<string[]>("/integrations/llm-settings/models?" + new URLSearchParams({ source, refresh: "true" })),
    onSuccess: (models, source) => qc.setQueryData(["llm-models", source], models),
  });
  const refreshing = refresh.isPending && refresh.variables === selected?.id;
  return <div className={`grid min-w-0 flex-1 grid-cols-1 sm:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] items-start gap-2 ${visibility ? "xl:grid-cols-[min(35%,13rem)_minmax(0,1fr)]" : ""}`}>
    <Select aria-label={`${purpose} provider`} required={visibility}
      value={choice?.source ?? ""} onChange={e => {
        const option = options.find(o => o.id === e.target.value);
        if (!option) return onChange(null);
        const model = visibility ? option.model : option.analysis_model;
        onChange({ source: option.id, model: taken(option.id, model) ? "" : model });
      }}>
      <option value="">{emptyLabel}</option>
      {options.map(o => <option key={o.id} value={o.id} disabled={!o.available || (!!o.fixed_models && Object.keys(o.fixed_models).every(m => taken(o.id, m)))}>
        {o.label}{o.available ? "" : " (unavailable)"}
      </option>)}
    </Select>
    {selected && choice && <div className="min-w-0 space-y-2">
      <div className="flex min-w-0 items-center gap-1">
        <CreatableSelect key={selected.id} aria-label={`${purpose} model`} required isSearchable unstyled
          className="min-w-0 flex-1" menuPlacement="auto" placeholder="Search models…"
          options={[...models].map(value => ({ value, label: fixed?.[value] ?? value }))}
          isOptionDisabled={option => taken(selected.id, option.value)}
          formatOptionLabel={option => taken(selected.id, option.value) ? `${option.label} (already selected)` : option.label}
          value={choice.model ? { value: choice.model, label: fixed?.[choice.model] ?? choice.model } : null}
          onChange={option => { if (option) onChange({ source: selected.id, model: option.value.trim() }); }}
          isValidNewOption={input => !fixed && !taken(selected.id, input.trim()) && !!input.trim() && input.trim().length <= 120 && !models.has(input.trim())}
          formatCreateLabel={input => `Use “${input.trim()}”`}
          classNames={{
            control: ({ isFocused }) => `min-h-9 rounded-md border border-input bg-white px-2 text-sm shadow-sm dark:bg-slate-900 ${isFocused ? "ring-2 ring-ring" : ""}`,
            dropdownIndicator: () => "text-muted-foreground",
            placeholder: () => "truncate text-muted-foreground",
            menu: () => "my-1 rounded-md border bg-white p-1 text-sm shadow-md dark:bg-slate-900",
            option: ({ isDisabled, isFocused, isSelected }) => `break-all rounded px-2 py-1.5 ${isDisabled ? "cursor-not-allowed opacity-50" : ""} ${isFocused ? "bg-accent" : ""} ${isSelected ? "font-semibold" : ""}`,
          }}
        />
        {!fixed && <Button type="button" size="icon" variant="ghost" className="h-9 w-8 shrink-0" disabled={catalog.isFetching || refreshing}
          data-tooltip="Refresh models" aria-label={`Refresh ${purpose.toLowerCase()} models`} onClick={() => refresh.mutate(selected.id)}>
          <RefreshCw className={`h-4 w-4 ${catalog.isFetching || refreshing ? "animate-spin" : ""}`} />
        </Button>}
      </div>
      <ErrorBox error={catalog.error || (refresh.variables === selected.id && refresh.error)} />
    </div>}
  </div>;
}

function VisibilityEstimate({ sources }: { sources: number }) {
  const [prompts, setPrompts] = useState("20");
  const [samples, setSamples] = useState("1");
  const valid = Number(prompts) > 0 && Number(samples) >= 1 && Number(samples) <= 10;
  const checks = sources * Number(prompts) * Number(samples);
  return <div className="space-y-2 rounded-md border bg-muted/30 p-3 text-sm">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <span className="font-medium">Estimate for one brand</span>
      <span aria-live="polite" className="font-semibold tabular-nums">{valid
        ? `${checks.toLocaleString()} ${checks === 1 ? "check" : "checks"} per run`
        : "Enter a prompt count and 1–10 samples"}</span>
    </div>
    <div className="flex flex-wrap items-center gap-2">
      <span>{sources} {sources === 1 ? "source" : "sources"}</span> ×
      <label className="flex items-center gap-2">
        <Input aria-label="Example active prompts" inputMode="numeric" className="h-8 w-20 px-2" value={prompts}
          onChange={e => setPrompts(e.target.value.replace(/[^0-9]/g, "").slice(0, 6))} />active prompts
      </label> ×
      <label className="flex items-center gap-2">
        <Input aria-label="Example samples per prompt" inputMode="numeric" className="h-8 w-14 px-2" value={samples}
          onChange={e => setSamples(e.target.value.replace(/[^0-9]/g, "").slice(0, 2))} />samples per prompt
      </label>
    </div>
    <p className="text-xs text-muted-foreground">These example counts are not saved. Open Run for a brand to see its estimate.</p>
  </div>;
}

function SettingsForm({ data, reset, saved }: { data: SettingsData; reset: (saved: boolean) => void; saved: boolean }) {
  const [showSaved, setShowSaved] = useState(saved);
  const qc = useQueryClient();
  const [analyst, setAnalyst] = useState(data.analyst);
  const [chat, setChat] = useState(data.chat ?? null);
  const nextRow = useRef(data.visibility.length);
  const [visibility, setVisibility] = useState<{ id: number; choice: Choice | null }[]>(
    () => data.visibility.map((choice, id) => ({ id, choice })));
  const available = data.options.filter(o => o.available);
  function samplingFor(choice: Choice | null) {
    if (!choice?.model) return;
    const provider = available.find(o => o.id === choice.source);
    const model = choice.model.replace(/-[0-9]{4}-[0-9]{2}-[0-9]{2}$/, "");
    if (!provider?.search_models?.includes(model)) return;
    return data.visibility.find(c => c.source === choice.source && c.model === choice.model)?.sampling ?? provider.sampling;
  }
  const save = useMutation({
    mutationFn: (form: FormData) => {
      const selections = visibility.map(({ id, choice }) => {
        const original = samplingFor(choice);
        if (!choice || !original) return choice;
        const grounding = form.has(`grounding-${id}`);
        if (grounding === original.grounding) return choice;
        return { ...choice, sampling: { grounding } };
      });
      return api.put("/integrations/llm-settings", {
        analyst, chat, visibility: selections,
        manage_serpapi: data.options.some(o => o.provider === "serpapi_ai") || undefined,
      });
    },
    onSuccess: async () => {
      await Promise.all(["llm-settings", "system-connections", "analyst-options", "job-catalog"].map(key =>
        qc.invalidateQueries({ queryKey: [key] })));
      reset(true);
    },
  });
  return <form aria-label="AI models" onChange={() => setShowSaved(false)} onClick={() => setShowSaved(false)} onSubmit={e => { e.preventDefault(); save.mutate(new FormData(e.currentTarget)); }}>
    <fieldset disabled={save.isPending} className="min-w-0 space-y-6">
      <section className="space-y-2">
        <h3 className="text-sm font-medium">Model for analysis (tool calling)</h3>
        <ModelPicker purpose="Analysis" data={data} choice={analyst} onChange={setAnalyst} />
      </section>
      <section className="space-y-2 border-t pt-4">
        <h3 className="text-sm font-medium">Model for chat</h3>
        <ModelPicker purpose="Chat" data={data} choice={chat} onChange={setChat} />
      </section>
      <section className="space-y-3 border-t pt-4">
        <h3 className="text-sm font-medium">AI visibility sources</h3>
        {visibility.map(({ id, choice }, index) => {
          const sampling = samplingFor(choice);
          const provider = available.find(o => o.id === choice?.source);
          return <div key={id} role="group" aria-label={`Visibility model ${index + 1}`} className="flex items-start gap-2">
            <div className="flex min-w-0 flex-1 flex-col gap-2 xl:flex-row xl:gap-3">
              <ModelPicker purpose="Visibility" data={data} choice={choice}
                others={visibility.flatMap(row => row.id !== id && row.choice ? [row.choice] : [])}
                onChange={value => setVisibility(prev => prev.map(row => row.id === id ? { id, choice: value } : row))} />
              {choice && sampling && <label key={JSON.stringify([choice.source, choice.model])}
                className="flex min-h-9 items-center gap-2 text-sm xl:min-w-[7.25rem]">
                <input type="checkbox" name={`grounding-${id}`} defaultChecked={sampling.grounding} />
                {provider?.provider === "gemini" ? "Google Search" : "Web search"}
              </label>}
            </div>
            <Button type="button" size="icon" variant="ghost" aria-label={`Remove visibility source ${index + 1}`}
              onClick={() => setVisibility(prev => prev.filter(row => row.id !== id))}><X className="h-4 w-4" /></Button>
          </div>;
        })}
        <Button type="button" size="sm" variant="outline" onClick={() => {
          const row = { id: nextRow.current++, choice: null };
          setVisibility(prev => [...prev, row]);
        }}>
          <Plus className="h-4 w-4" />Add source
        </Button>
        {available.some(o => o.provider === "openrouter") && !available.some(o => o.provider === "perplexity") &&
          <p className="text-xs text-muted-foreground">For Perplexity, choose OpenRouter and select <code>perplexity/sonar</code>.</p>}
        <VisibilityEstimate sources={visibility.filter(({ choice }) => choice?.model && available.some(o => o.id === choice.source)).length} />
      </section>
      <ErrorBox error={save.error} />
      <div className="flex items-center justify-end gap-2 border-t pt-4">
        {showSaved && <span role="status" className="text-sm text-muted-foreground">Saved</span>}
        <Button type="button" variant="ghost" onClick={() => reset(false)}>Reset</Button>
        <Button type="submit">{save.isPending ? "Saving…" : "Save"}</Button>
      </div>
    </fieldset>
  </form>;
}

export function AiModels() {
  const [form, setForm] = useState({ revision: 0, saved: false });
  const query = useQuery({ queryKey: ["llm-settings"], queryFn: () => api.get<SettingsData>("/integrations/llm-settings") });
  if (query.error) return <ErrorBox error={query.error} />;
  if (!query.data) return <Loading />;
  return <div className="w-full rounded-lg border bg-card p-5">
    <SettingsForm key={form.revision} data={query.data} saved={form.saved}
      reset={saved => setForm(previous => ({ revision: previous.revision + 1, saved }))} />
  </div>;
}
