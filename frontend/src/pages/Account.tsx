import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { organizationId } from "@/lib/workspace";
import { useAppStore } from "@/store/app";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { ErrorBox, Loading } from "@/components/ui/misc";
import { AccountUsageCard } from "@/components/AccountUsage";
import { AccountSettingsHeader } from "@/components/SettingsNavigation";
import { directoryKey, directoryRequest, useDirectorySettings } from "@/hooks/useDirectorySettings";

export function NameCard({ label, name, canEdit, onSave }: {
  label: string; name: string; canEdit: boolean; onSave: (value: string) => Promise<void>;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const save = useMutation({ mutationFn: onSave, onSuccess: () => setDraft(null) });
  const value = draft ?? name;
  const changed = canEdit && !!value.trim() && value.trim() !== name;
  return <Card className="max-w-xl"><CardContent className="pt-5">
    <form className="space-y-3" onSubmit={e => {
      e.preventDefault();
      if (changed && !save.isPending) save.mutate(value.trim());
    }}>
      <Label htmlFor="settings-name">{label}</Label>
      <Input id="settings-name" value={value} maxLength={200} required
        readOnly={!canEdit} disabled={save.isPending} onChange={e => setDraft(e.target.value)} />
      <ErrorBox error={save.error} />
      {canEdit && <div className="flex items-center gap-2">
        <Button type="submit" disabled={!changed || save.isPending}>Save</Button>
        {save.isSuccess && draft === null && <span role="status" className="text-sm text-muted-foreground">Saved</span>}
      </div>}
    </form>
  </CardContent></Card>;
}

export function AccountPage() {
  const accountId = useAppStore(s => s.accountId);
  const user = useAppStore(s => s.user);
  const client = useQueryClient();
  const key = ["account-settings", user?.id, accountId];
  const local = useQuery({ queryKey: key, enabled: !organizationId,
    queryFn: () => api.get<{ display_name: string }>("/account") });
  const directory = useDirectorySettings();
  const settings = organizationId ? directory : local;
  const name = directory.data?.name ?? local.data?.display_name;
  const canEdit = organizationId ? !!directory.data?.can_manage : !user || user.role === "admin";
  async function rename(value: string) {
    if (organizationId) {
      const updated = await directoryRequest<{ name: string }>("rename", { method: "POST",
        body: new URLSearchParams({ name: value, csrfmiddlewaretoken: directory.data!.csrf_token }) });
      client.setQueryData(directoryKey(), { ...directory.data, ...updated });
      await client.invalidateQueries({ queryKey: ["cloud-accounts"] });
    } else {
      const updated = await api.patch<{ display_name: string }>("/account", { display_name: value });
      client.setQueryData(key, updated);
    }
    await client.invalidateQueries({ queryKey: ["accounts"] });
  }
  return <>
    <AccountSettingsHeader />
    {settings.isLoading && <Loading />}
    <ErrorBox error={settings.error} />
    {name !== undefined && <NameCard key={organizationId ?? accountId} label="Account name" name={name} canEdit={canEdit} onSave={rename} />}
    {!organizationId && <div className="mt-5 max-w-xl"><AccountUsageCard /></div>}
  </>;
}
