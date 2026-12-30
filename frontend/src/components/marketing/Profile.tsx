import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/time";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { CopyButton } from "@/components/ui/copy-button";
import { Field, Input, Textarea } from "@/components/ui/input";
import { ErrorBox, Loading } from "@/components/ui/misc";
import { useBrandAccess } from "@/hooks/useBrandAccess";
import { BrandLink } from "@/components/BrandLink";

type Fields = Record<string, string>;
interface Profile {
  fields: Fields; approved_at: string | null; suggestions: Fields; sources: string[]; kit: Fields; has_logo: boolean;
  kit_source?: "profile" | "website" | "settings";
}

const groups: [string, [string, string, string?][]][] = [
  ["Product and audience", [
    ["tagline", "Tagline"], ["industry", "Industry"], ["business_model", "Business model"],
    ["audience", "Who you serve"], ["markets", "Markets and languages"], ["problems", "Customer problems and objections"],
  ]],
  ["Positioning and evidence", [
    ["use_cases", "Use cases"], ["features", "Key features"], ["benefits", "Benefits"],
    ["differentiators", "What sets you apart"], ["proof", "Claims you can support"], ["proof_urls", "Proof URLs", "One public link per line"],
  ]],
  ["Goals and writing", [
    ["goals", "Marketing goals"], ["voice", "Tone of voice"], ["avoid", "Claims and terms to avoid"],
    ["conversion_event", "GA4 conversion event", "Use the exact event name, such as sign_up."],
  ]],
];

function useProfile(pid: string) {
  return useQuery({ queryKey: ["marketing-profile", pid], queryFn: () => api.get<Profile>("/brands/" + pid + "/marketing/profile") });
}

export function MarketingProfileCard({ pid }: { pid: string }) {
  const { canManage } = useBrandAccess();
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState<Fields>({});
  const [suggested, setSuggested] = useState<string[]>([]);
  const qc = useQueryClient();
  const { data, error, isLoading } = useProfile(pid);
  const save = useMutation({
    mutationFn: () => api.put<Profile>("/brands/" + pid + "/marketing/profile", form),
    onSuccess: next => {
      qc.setQueryData(["marketing-profile", pid], next);
      for (const group of ["plan-listings", "marketing-results", "plan"]) qc.invalidateQueries({ queryKey: [group, pid] });
      setEditing(false);
    },
  });
  const [drafted, setDrafted] = useState<number>();
  // An AI draft only fills fields the owner left empty, and nothing is saved until they approve.
  const draft = useMutation({
    mutationFn: () => api.post<{ fields: Fields; pages: string[] }>("/brands/" + pid + "/marketing/profile/draft"),
    onSuccess: result => {
      const blanks = Object.entries(result.fields).filter(([key]) => !form[key]?.trim());
      setForm(current => ({ ...current, ...Object.fromEntries(blanks.filter(([key]) => !current[key]?.trim())) }));
      setSuggested(keys => [...new Set([...keys, ...blanks.map(([key]) => key)])]);
      setDrafted(blanks.length);
      qc.invalidateQueries({ queryKey: ["account-usage"] });
    },
  });
  const suggest = () => {
    const blanks = Object.entries(data?.suggestions ?? {}).filter(([key]) => !form[key]?.trim());
    setForm({ ...form, ...Object.fromEntries(blanks) });
    setSuggested(blanks.map(([key]) => key));
  };
  return <Card id="marketing-profile">
    <CardHeader><CardTitle>Marketing profile</CardTitle></CardHeader>
    <CardContent className="space-y-3">
      <p className="text-sm text-muted-foreground">Use approved facts in Plan recommendations, AI drafts, chat and directory descriptions. Keep private information out of this profile.</p>
      {isLoading && <Loading />}
      <ErrorBox error={error} />
      {data && !editing && <>
        {!data.approved_at && <p className="text-sm">No profile approved yet. Drafts and the submission kit use your brand description and homepage until you approve one.</p>}
        {groups.map(([heading, fields]) => fields.some(([key]) => data.fields[key]) && <section key={heading} className="space-y-1">
          <h3 className="text-sm font-medium">{heading}</h3>
          <dl className="divide-y text-sm">{fields.map(([key, name]) => data.fields[key] && <div key={key} className="grid gap-1 py-2 sm:grid-cols-[12rem_1fr]">
            <dt className="text-xs text-muted-foreground">{name}</dt><dd className="whitespace-pre-line break-words">{data.fields[key]}</dd>
          </div>)}</dl>
        </section>)}
        <div className="flex items-center gap-3 flex-wrap">
          {canManage && <Button size="sm" variant="outline" onClick={() => {
            setForm(data.fields); setSuggested([]); setDrafted(undefined); setEditing(true); save.reset(); draft.reset();
          }}>{data.approved_at ? "Edit profile" : "Set up profile"}</Button>}
          {data.approved_at && <span className="text-xs text-muted-foreground">Approved {fmtDateTime(data.approved_at)}</span>}
        </div>
      </>}
      {editing && canManage && <form className="space-y-4" onSubmit={e => { e.preventDefault(); save.mutate(); }}>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" size="sm" variant="outline" disabled={draft.isPending} onClick={() => draft.mutate()}>
            <Sparkles className="h-3 w-3" /> {draft.isPending ? "Drafting…" : "Draft with AI"}</Button>
          <Button type="button" size="sm" variant="ghost" disabled={!Object.keys(data?.suggestions ?? {}).some(k => !form[k]?.trim())}
            onClick={suggest}>Suggest from website</Button>
        </div>
        <p className="text-xs text-muted-foreground">Draft with AI reads your audited pages and fills the empty fields. Goals, terms to avoid and the GA4 event are suggestions to edit. It uses one AI call and saves nothing until you approve.</p>
        {drafted != null && <p role="status" className="text-xs">{drafted ? `Drafted ${drafted} ${drafted === 1 ? "field" : "fields"} from your website. Check each one before approving.` : "No empty fields to fill. Clear a field to draft it again."}</p>}
        {!!suggested.length && drafted == null && <p className="text-xs text-muted-foreground">Review the suggested fields before approving. They come from your market and latest homepage audit.</p>}
        <ErrorBox error={draft.error} />
        {groups.map(([heading, fields]) => <fieldset className="space-y-3" key={heading}>
          <legend className="font-medium text-sm">{heading}</legend>
          {fields.map(([key, name, help]) => {
            const props = { "aria-label": name, value: form[key] ?? "", maxLength: key === "tagline" ? 100 : 800,
              onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setForm({ ...form, [key]: e.target.value }) };
            return <Field key={key} label={name + (suggested.includes(key) ? " · Suggested" : "")} help={help}>
              {key === "conversion_event" ? <Input {...props} maxLength={40} pattern="[A-Za-z][A-Za-z0-9_]{0,39}" /> :
                ["tagline", "industry", "business_model", "markets"].includes(key) ? <Input {...props} /> : <Textarea {...props} rows={2} className="min-h-14" />}
            </Field>;
          })}
        </fieldset>)}
        <div className="flex gap-2">
          <Button size="sm" disabled={save.isPending}>Approve and save</Button>
          <Button type="button" size="sm" variant="ghost" onClick={() => { setEditing(false); save.reset(); }}>Cancel</Button>
        </div>
        <ErrorBox error={save.error} />
      </form>}
    </CardContent>
  </Card>;
}

export function ListingKit({ pid }: { pid: string }) {
  const { data, isLoading, error } = useProfile(pid);
  const { canManage } = useBrandAccess();
  if (isLoading) return <Loading />;
  if (!data) return <ErrorBox error={error} />;
  const fields = Object.entries(data.kit);
  return <div className="text-sm mt-2">
    <div className="flex flex-wrap items-center gap-2 text-muted-foreground text-xs">
      <span>{data.has_logo ? "Logo available" : "Add a logo in Settings"} · {data.approved_at ? "Profile approved"
        : data.kit_source === "website" ? "Using your homepage until you approve a profile" : "Using brand settings until you approve a profile"}</span>
      {canManage && <BrandLink className="text-primary hover:underline" to="/settings/marketing-profile">Review profile</BrandLink>}
      <CopyButton text={fields.map(([k, v]) => k + "\n" + v).join("\n\n")} label="Copy submission kit" copiedLabel="Copied" />
    </div>
    <dl className="divide-y">{fields.map(([name, text]) => <div key={name} className="flex gap-2 py-2 items-start">
      <div className="min-w-0 flex-1">
        <dt className="text-xs text-muted-foreground">{name} · {text.length} characters</dt>
        <dd className="whitespace-pre-line break-words">{text}</dd>
      </div>
      <CopyButton text={text} label={"Copy " + name} copiedLabel="Copied" />
    </div>)}</dl>
  </div>;
}
