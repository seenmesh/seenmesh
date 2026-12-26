import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useAppStore } from "@/store/app";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, PasswordInput, Select } from "@/components/ui/input";
import { EmptyState, ErrorBox, Loading, PageHeader } from "@/components/ui/misc";
import { hostedDashboard } from "@/lib/workspace";
import { fmtDay } from "@/lib/time";
import { TimeAgo } from "@/components/ui/time";

interface Me { timezone?: string | null; google_link_required?: boolean; id: string; email: string; name: string | null; role: string; is_active: boolean; last_login_at: string | null; must_change_password: boolean; created_at: string }

export function useProfile() {
  const user = useAppStore(s => s.user);
  const profile = useQuery({ queryKey: ["me", user?.id], queryFn: () => api.get<Me>("/auth/me"), enabled: !!user && !hostedDashboard });
  useEffect(() => {
    const current = useAppStore.getState().user;
    if (current && profile.data?.id === current.id && current.timezone !== profile.data.timezone) {
      useAppStore.getState().setUser({ ...current, timezone: profile.data.timezone });
    }
  }, [profile.data]);
  return profile;
}

export function ProfilePage() {
  const user = useAppStore((s) => s.user);
  const { data: me, isLoading, error } = useProfile();
  if (!user) return <div><PageHeader title="Profile" /><EmptyState title="System access">Sign in with a personal account to manage your profile and password.</EmptyState></div>;
  if (isLoading) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  if (!me) return null;
  return (
    <div>
      <PageHeader title="Profile" />
      <div className="grid max-w-4xl gap-4">
        <RegistrationCard me={me} />
        <TimeZoneCard saved={me.timezone ?? null} />
        {me.google_link_required && <LinkGoogle />}
        <PasswordCard />
      </div>
    </div>
  );
}

function LinkGoogle() {
  const { data: meta } = useQuery({ queryKey: ["meta"], queryFn: async () =>
    (await fetch("/api/meta")).json() as Promise<{ google_login_enabled?: boolean }> });
  const link = useMutation({ mutationFn: () => api.post<{ url: string }>("/auth/google/link"),
    onSuccess: ({ url }) => window.location.assign(url) });
  const previous = new URLSearchParams(window.location.search).get("google_link");
  if (!meta?.google_login_enabled) return null;
  return <Card><CardHeader><CardTitle>Google sign-in</CardTitle></CardHeader><CardContent className="space-y-3">
    <Button disabled={link.isPending} onClick={() => link.mutate()}>Link Google account</Button>
    <ErrorBox error={link.error || (previous && previous !== "linked" ? "Could not verify this email. Try again with the matching Google account." : null)} />
  </CardContent></Card>;
}

export function RegistrationCard({ me }: { me: Pick<Me, "name" | "email" | "is_active" | "last_login_at" | "created_at"> }) {
  return (
    <Card>
      <CardHeader><CardTitle>Registration details</CardTitle></CardHeader>
      <CardContent>
        <dl className="grid grid-cols-[8rem_1fr] gap-y-2 text-sm">
          <dt className="text-muted-foreground">Full name</dt>
          <dd>{me.name || "—"}</dd>
          <dt className="text-muted-foreground">Email</dt>
          <dd className="truncate" data-tooltip={me.email}>{me.email}</dd>
          <dt className="text-muted-foreground">Status</dt>
          <dd>{me.is_active ? "Active" : <span className="text-red-600 dark:text-red-400">Disabled</span>}</dd>
          <dt className="text-muted-foreground">Last signed in</dt>
          <dd><TimeAgo value={me.last_login_at} fallback="never" /></dd>
          <dt className="text-muted-foreground">Registered</dt>
          <dd><time dateTime={me.created_at}>{fmtDay(me.created_at)}</time></dd>
        </dl>
      </CardContent>
    </Card>
  );
}

function PasswordCard() {
  const setUser = useAppStore((s) => s.setUser);
  const setToken = useAppStore((s) => s.setToken);
  const [form, setForm] = useState({ current_password: "", new_password: "", confirm: "" });
  const [error, setError] = useState<string | null>(null);
  const change = useMutation({
    mutationFn: async () => {
      if (form.new_password !== form.confirm) throw new Error("The two new passwords do not match");
      await api.post("/auth/password", { current_password: form.current_password, new_password: form.new_password });
    },
    // The API revokes every session on a password change, this one included — so sign out rather than 401 next call.
    onSuccess: () => { setUser(null); setToken(null); },
    onError: (e: unknown) => setError(e instanceof Error ? e.message : String(e)),
  });
  return (
    <Card>
      <CardHeader><CardTitle info="Changing your password signs out every device, including this one.">Change password</CardTitle></CardHeader>
      <CardContent>
        <form className="grid gap-3 md:grid-cols-3" onSubmit={(e) => { e.preventDefault(); setError(null); change.mutate(); }}>
          <Field label="Current password"><PasswordInput autoComplete="current-password" required value={form.current_password} onChange={(e) => setForm({ ...form, current_password: e.target.value })} /></Field>
          <Field label="New password" help="At least 8 characters."><PasswordInput autoComplete="new-password" required minLength={8} value={form.new_password} onChange={(e) => setForm({ ...form, new_password: e.target.value })} /></Field>
          <Field label="Repeat new password"><PasswordInput autoComplete="new-password" required value={form.confirm} onChange={(e) => setForm({ ...form, confirm: e.target.value })} /></Field>
          <div className="md:col-span-3 space-y-2">
            <ErrorBox error={error} />
            <Button type="submit" disabled={change.isPending}>Save and sign in again</Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

export function TimeZoneCard({ saved, csrf }: { saved: string | null; csrf?: string }) {
  const [draft, setDraft] = useState<string | null>(null);
  const zone = draft ?? saved ?? "";
  const device = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const options = Array.from(new Set(["UTC", device, ...(saved ? [saved] : []),
    ...(Intl.supportedValuesOf?.("timeZone") ?? [])])).sort();
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: () => api.patch<Me>("/auth/me", { timezone: zone || null }),
    onSuccess: me => {
      client.setQueryData(["me", me.id], me);
      setDraft(null);
    },
  });
  const changed = zone !== (saved ?? "");
  const success = !changed && (save.isSuccess || (csrf && new URLSearchParams(location.search).get("timezone") === "saved"));
  let preview: string;
  try {
    preview = new Date().toLocaleString(undefined, { dateStyle: "medium", timeStyle: "long", timeZone: zone || undefined });
  } catch {
    preview = "This device cannot display the saved zone. Choose another time zone.";
  }
  return <Card>
    <CardHeader><CardTitle>Time zone</CardTitle></CardHeader>
    <CardContent>
      <form className="space-y-3" method="post" action="/profile" onSubmit={event => {
        if (!csrf) {
          event.preventDefault();
          if (changed && !save.isPending) save.mutate();
        }
      }}>
        {csrf && <><input type="hidden" name="csrfmiddlewaretoken" value={csrf} /><input type="hidden" name="action" value="timezone" /></>}
        <div className="flex flex-wrap items-center gap-3">
          <Select name="timezone" aria-label="Time zone" className="max-w-sm" value={zone} disabled={save.isPending}
            onChange={event => { setDraft(event.target.value); save.reset(); }}>
            <option value="">Use device time zone ({device})</option>
            {options.map(name => <option key={name} value={name}>{name.replaceAll("_", " ")}</option>)}
          </Select>
          <Button type="submit" disabled={!changed || save.isPending}>{save.isPending ? "Saving…" : "Save time zone"}</Button>
          {success && <span role="status" className="text-sm text-muted-foreground">Time zone saved.</span>}
        </div>
        <div className="text-sm" aria-live="polite">{preview}</div>
        <div className="text-xs text-muted-foreground">Applies across your accounts. Existing jobs keep their scheduled times.</div>
        <ErrorBox error={save.error} />
      </form>
    </CardContent>
  </Card>;
}
