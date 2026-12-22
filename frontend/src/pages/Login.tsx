import { organizationId } from "@/lib/workspace";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Field, PasswordInput } from "@/components/ui/input";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppStore, type CurrentUser } from "@/store/app";
import { ErrorBox } from "@/components/ui/misc";

import { LoginForm } from "@/components/login-form";

interface Meta { auth_mode: "users" | "token"; users_exist: boolean; cloud_login_enabled?: boolean; google_login_enabled?: boolean; public_signup_enabled?: boolean }

const GOOGLE_ERRORS: Record<string, string> = {
  disabled: "This SeenMesh login has been disabled.",
  unverified: "That Google account has no verified email address.",
  link_required: "Sign in with your password and link Google from your profile.",
  mismatch: "That Google account is already linked to a different user.",
  expired: "The sign-in request expired. Please try again.",
  access_denied: "Google sign-in was cancelled.",
  google: "Could not complete sign-in with Google. Please try again.",
};

export function Login({ googleError }: { googleError?: string | null } = {}) {
  const { data: meta } = useQuery({ queryKey: ["meta"], queryFn: async () => (await fetch("/api/meta")).json() as Promise<Meta> });
  const setToken = useAppStore((s) => s.setToken);
  const setUser = useAppStore((s) => s.setUser);
  const [error, setError] = useState<string | null>(googleError ? (GOOGLE_ERRORS[googleError] || "Google sign-in failed.") : null);
  const [busy, setBusy] = useState(false);
  const signup = !!meta?.public_signup_enabled && window.location.pathname === "/signup";
  const tokenMode = !signup && meta?.auth_mode === "token";
  const googleEnabled = meta?.google_login_enabled;

  const submit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setError(null);
    setBusy(true);
    try {
      if (tokenMode) {
        const token = String(form.get("token") ?? "");
        const res = await fetch("/api/brands", { headers: { "X-Auth-Token": token } });
        if (!res.ok) throw new Error("That access token was not accepted");
        setToken(token);
      } else {
        const body = signup
          ? { full_name: form.get("full_name"), email: form.get("email"), password: form.get("password1"), password_confirmation: form.get("password2") }
          : { email: form.get("email"), password: form.get("password") };
        const res = await fetch(signup ? "/api/auth/signup" : "/api/auth/login", {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(typeof data?.detail === "string" ? data.detail : "Check your email and password.");
        setToken(data.token);
        setUser(data.user as CurrentUser);
        if (signup) window.location.replace("/");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  if (meta?.cloud_login_enabled) return <div className="min-h-screen grid place-items-center">
    <a className="underline" href={organizationId ? window.location.href : "/api/auth/cloud/login"}>Continue with SeenMesh Cloud</a>
  </div>;

  return <LoginForm mode={signup ? "signup" : (tokenMode ? "token" : "email")} google={googleEnabled ? {url: "/api/auth/google/login"} : undefined}
    description={googleEnabled ? "Your first Google sign-in creates your account." : tokenMode ? "Use the installation access token." : undefined}
    alternate={meta?.public_signup_enabled ? (signup ? { url: "/", label: "Sign in" } : { url: "/signup", label: "Create account" }) : undefined}
    onSubmit={submit} error={error} busy={busy} />;
}

/** Forced password change after an admin sets a temporary one. */
export function ChangePassword() {
  const [form, setForm] = useState({ current_password: "", new_password: "", confirm: "" });
  const [error, setError] = useState<string | null>(null);
  const setUser = useAppStore((s) => s.setUser);
  const setToken = useAppStore((s) => s.setToken);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (form.new_password !== form.confirm) return setError("The two passwords do not match");
    try {
      await api.post("/auth/password", { current_password: form.current_password, new_password: form.new_password });
      setUser(null);
      setToken(null); // all sessions are revoked on password change — sign in again
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  return (
    <div className="min-h-screen flex items-center justify-center p-6">
      <Card className="w-full max-w-sm">
        <CardHeader><CardTitle>Choose a new password</CardTitle><CardDescription>Your account was created with a temporary password.</CardDescription></CardHeader>
        <CardContent>
          <form className="space-y-3" onSubmit={submit}>
            <Field label="Current password"><PasswordInput autoComplete="current-password" required value={form.current_password} onChange={(e) => setForm({ ...form, current_password: e.target.value })} /></Field>
            <Field label="New password" help="At least 8 characters."><PasswordInput autoComplete="new-password" required minLength={8} value={form.new_password} onChange={(e) => setForm({ ...form, new_password: e.target.value })} /></Field>
            <Field label="Repeat new password"><PasswordInput autoComplete="new-password" required value={form.confirm} onChange={(e) => setForm({ ...form, confirm: e.target.value })} /></Field>
            <ErrorBox error={error} />
            <Button className="w-full" type="submit">Save and sign in again</Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
