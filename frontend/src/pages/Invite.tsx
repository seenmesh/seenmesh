import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input, PasswordInput } from "@/components/ui/input";
import { EmptyState, ErrorBox, Loading } from "@/components/ui/misc";
import { Login, type LoginMeta } from "@/pages/Login";
import { useAppStore, type CurrentUser } from "@/store/app";

interface Preview { email: string; workspace: string; registered: boolean }

/** Accept a workspace invitation. The link proves ownership of the invited email, so a new person only sets a password. */
export function InvitePage({ account, token, meta, googleError }: {
  account: string; token: string; meta: LoginMeta; googleError?: string | null;
}) {
  const session = useAppStore(s => s.token);
  const url = `/api/auth/invitations/${account}/${token}`;
  const preview = useQuery({
    queryKey: ["invitation", account, token], retry: false,
    queryFn: async () => {
      const response = await fetch(url);
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "This invitation is no longer valid. Ask for a new one.");
      return data as Preview;
    },
  });
  const [form, setForm] = useState({ full_name: "", password: "", password_confirmation: "" });
  const accept = useMutation({
    mutationFn: async () => {
      const response = await fetch(url + "/accept", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(session ? { "X-Auth-Token": session } : {}) },
        body: JSON.stringify(preview.data?.registered ? {} : form),
      });
      const data = response.status === 204 ? null : await response.json().catch(() => null);
      if (!response.ok) throw new Error(typeof data?.detail === "string" ? data.detail : "Could not accept this invitation.");
      const store = useAppStore.getState();
      if (data?.token) {
        store.setToken(data.token);
        store.setUser(data.user as CurrentUser);
      }
      useAppStore.getState().selectAccount(account, "member");
      window.location.replace("/");
    },
  });
  if (preview.isLoading) return <Loading />;
  if (!preview.data) return <main className="min-h-screen grid place-items-center p-6">
    <EmptyState title="Invitation unavailable">
      {(preview.error as Error | null)?.message} <a className="underline" href="/">Go to sign in</a>
    </EmptyState>
  </main>;
  const { email, workspace, registered } = preview.data;
  if (registered && !session) return <>
    <p role="status" className="fixed inset-x-0 top-0 z-10 border-b bg-background p-3 text-center text-sm">
      Sign in as <strong>{email}</strong> to join {workspace}.
    </p>
    <Login meta={meta} googleError={googleError} />
  </>;
  return <main className="min-h-screen grid place-items-center p-6">
    <Card className="w-full max-w-md">
      <CardHeader>
        <CardTitle>Join {workspace}</CardTitle>
        <CardDescription>{registered ? `You were invited as ${email}.` : `You were invited as ${email}. Choose a password to create your login.`}</CardDescription>
      </CardHeader>
      <CardContent>
        <form className="space-y-3" onSubmit={e => { e.preventDefault(); accept.mutate(); }}>
          {!registered && <>
            <Field label="Name"><Input aria-label="Name" required maxLength={150} autoComplete="name" value={form.full_name} onChange={e => setForm({ ...form, full_name: e.target.value })} /></Field>
            <Field label="Password"><PasswordInput aria-label="Password" required minLength={8} autoComplete="new-password" value={form.password} onChange={e => setForm({ ...form, password: e.target.value })} /></Field>
            <Field label="Repeat password"><PasswordInput aria-label="Repeat password" required minLength={8} autoComplete="new-password" value={form.password_confirmation} onChange={e => setForm({ ...form, password_confirmation: e.target.value })} /></Field>
          </>}
          <ErrorBox error={accept.error} />
          <div className="flex items-center gap-3">
            <Button type="submit" disabled={accept.isPending}>{accept.isPending ? "Joining…" : registered ? "Join workspace" : "Create login and join"}</Button>
            {registered && accept.error && <button type="button" className="text-sm underline" onClick={() => useAppStore.getState().setToken(null)}>Sign in with another email</button>}
          </div>
        </form>
      </CardContent>
    </Card>
  </main>;
}
