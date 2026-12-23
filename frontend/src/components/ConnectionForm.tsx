import type { ProviderMeta } from "@/lib/api";
import { Field, Input, Select, Textarea } from "@/components/ui/input";

export type ConfigField = ProviderMeta["config_fields"][number];

export const cleanProviderName = (name: string) => name === "Any OpenAI-compatible API" ? "OpenAI-compatible API" : name;

/**
 * Whether a field applies, given what the rest of the form currently says.
 *
 * A provider that is a blank slate — a custom JSON endpoint — needs different fields depending on what it was
 * pointed at, and showing every field for every job would be one long form in which most boxes are irrelevant and
 * nothing marks which. Hidden fields keep their values: switching back restores what was typed.
 */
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
          : f.type === "select" ? <Select aria-label={f.label} value={String(config[f.key] ?? "")} onChange={(e) => onChange({ ...config, [f.key]: e.target.value })}>{f.options.map((o) => <option key={o}>{o}</option>)}</Select>
          : f.type === "textarea" ? <Textarea aria-label={f.label} rows={4} value={String(config[f.key] ?? "")} onChange={(e) => onChange({ ...config, [f.key]: e.target.value })} />
          : <Input aria-label={f.label} type={f.type === "number" ? "number" : "text"} step="any" value={String(config[f.key] ?? "")} onChange={(e) => onChange({ ...config, [f.key]: f.type === "number" ? Number(e.target.value) : e.target.value })} />}
      </Field>
    ))}
  </>;
}
