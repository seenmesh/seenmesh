import type { ProviderMeta } from "@/lib/api";
import { Field, Input, Select, Textarea } from "@/components/ui/input";

export type ConfigField = ProviderMeta["config_fields"][number];

export const cleanProviderName = (name: string) => name === "Any OpenAI-compatible API" ? "OpenAI-compatible API" : name;

/** Hidden fields keep their values when the controlling field changes. */
export function visible(showIf: Record<string, unknown> | undefined, config: Record<string, unknown>): boolean {
  if (!showIf || !Object.keys(showIf).length) return true;
  return Object.entries(showIf).every(([key, want]) => {
    const current = String(config[key] ?? "");
    return Array.isArray(want) ? want.map(String).includes(current) : String(want) === current;
  });
}

/** The provider's non-secret settings as form fields. Shared by the connection form and a brand's overrides. */
export function ConfigFieldInputs({ fields, config, onChange }: { fields: ConfigField[]; config: Record<string, unknown>; onChange: (next: Record<string, unknown>) => void }) {
  return <>
    {fields.filter((f) => visible(f.show_if, config)).map((f) => (
      <Field key={f.key} label={f.label} help={f.help}>
        {f.type === "boolean" ? <input aria-label={f.label} type="checkbox" checked={!!config[f.key]} onChange={(e) => onChange({ ...config, [f.key]: e.target.checked })} />
          : f.type === "multiselect" ? <div className="flex flex-wrap gap-x-4 gap-y-1" role="group" aria-label={f.label}>
              {f.options.map((o) => {
                // A setting saved before several values could be chosen is a single string.
                const picked = Array.isArray(config[f.key]) ? config[f.key] as string[] : config[f.key] ? [String(config[f.key])] : [];
                const next = picked.includes(o) ? picked.filter((v) => v !== o) : f.options.filter((v) => v === o || picked.includes(v));
                return <label key={o} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={picked.includes(o)} disabled={picked.length === 1 && picked[0] === o}
                    onChange={() => onChange({ ...config, [f.key]: next })} />{o.toLowerCase()}
                </label>;
              })}
            </div>
          : f.type === "select" ? <Select aria-label={f.label} value={String(config[f.key] ?? "")} onChange={(e) => onChange({ ...config, [f.key]: e.target.value })}>{f.options.map((o) => <option key={o}>{o}</option>)}</Select>
          : f.type === "textarea" ? <Textarea aria-label={f.label} rows={4} value={String(config[f.key] ?? "")} onChange={(e) => onChange({ ...config, [f.key]: e.target.value })} />
          : <Input aria-label={f.label} type={f.type === "number" ? "number" : "text"} step="any" value={String(config[f.key] ?? "")} onChange={(e) => onChange({ ...config, [f.key]: f.type === "number" ? Number(e.target.value) : e.target.value })} />}
      </Field>
    ))}
  </>;
}
