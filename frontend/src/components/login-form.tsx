import { useTurnstile, type TurnstileConfig } from "@/components/turnstile";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, PasswordInput } from "@/components/ui/input";
import { ErrorBox } from "@/components/ui/misc";

interface GoogleAction {
  url: string;
  fields?: Record<string, string>;
}

interface LoginFormProps {
  mode: "email" | "signup" | "token";
  google?: GoogleAction;
  description?: string;
  hiddenFields?: Record<string, string>;
  alternate?: { url: string; label: string };
  turnstile?: TurnstileConfig | null;
  onSubmit?: (form: FormData, resetChallenge: () => void) => void;
  error?: string | null;
  busy?: boolean;
}

function HiddenFields({ fields }: { fields?: Record<string, string> }) {
  return Object.entries(fields ?? {}).map(([name, value]) => (
    <input key={name} name={name} type="hidden" value={value} />
  ));
}

function GoogleButton({ url, fields, disabled }: GoogleAction & { disabled: boolean }) {
  const className = "flex w-full items-center justify-center gap-2 rounded-md border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 shadow-sm hover:bg-gray-50 dark:border-gray-600 dark:bg-gray-800 dark:text-gray-100 dark:hover:bg-gray-700";
  const content = <>
    <svg className="h-4 w-4" viewBox="0 0 24 24" aria-hidden="true"><path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92a5.06 5.06 0 0 1-2.2 3.32v2.76h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"/><path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.76c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84A11 11 0 0 0 12 23z"/><path fill="#FBBC05" d="M5.84 14.09a6.6 6.6 0 0 1 0-4.18V7.07H2.18a11 11 0 0 0 0 9.86l3.66-2.84z"/><path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84C6.71 7.31 9.14 5.38 12 5.38z"/></svg>
    Sign in with Google
  </>;
  return fields ? (
    <form action={url} method="post" onSubmit={event => { if (disabled) event.preventDefault(); }}>
      <HiddenFields fields={fields} />
      <button disabled={disabled} className={className + " disabled:opacity-50"}>{content}</button>
    </form>
  ) : <a href={url} className={className}>{content}</a>;
}

export function LoginForm({ mode, google, description, hiddenFields, alternate, turnstile, onSubmit, error, busy }: LoginFormProps) {
  const signup = mode === "signup";
  const verification = useTurnstile(turnstile);
  const response = turnstile ? { "cf-turnstile-response": verification.token } : undefined;
  const disabled = !!busy || (!!turnstile && !verification.token);
  return (
    <main className="min-h-screen flex items-center justify-center p-6">
      <Card className="w-full max-w-sm">
        <CardHeader>
          <CardTitle>{signup ? "Create a Seenmesh account" : "Seenmesh"}</CardTitle>
          {description && <CardDescription>{description}</CardDescription>}
        </CardHeader>
        <CardContent>
          {verification.element}
          {google && <div className="mb-4 space-y-3">
            <GoogleButton url={google.url} fields={response ? { ...google.fields, ...response } : google.fields}
                          disabled={disabled} />
            <div className="flex items-center gap-3 text-xs text-gray-400">
              <span className="h-px flex-1 bg-gray-200 dark:bg-gray-700" />or<span className="h-px flex-1 bg-gray-200 dark:bg-gray-700" />
            </div>
          </div>}
          <form className="space-y-3" method="post" onSubmit={event => {
            if (disabled || onSubmit) event.preventDefault();
            if (!disabled && onSubmit) onSubmit(new FormData(event.currentTarget), verification.reset);
          }}>
            <HiddenFields fields={hiddenFields} />
            <HiddenFields fields={response} />
            {mode === "token" ? (
              <div><Label htmlFor="auth-token">Access token</Label><PasswordInput id="auth-token" name="token" autoFocus required /></div>
            ) : <>
              {signup && <div><Label htmlFor="auth-full-name">Full name</Label>
                <Input id="auth-full-name" name="full_name" autoComplete="name" maxLength={150} autoFocus required />
              </div>}
              <div><Label htmlFor="auth-email">Email</Label>
                <Input id="auth-email" name="email" type="email" autoComplete={signup ? "email" : "username"} autoFocus={!signup} required />
              </div>
              <div><Label htmlFor="auth-password">Password</Label>
                <PasswordInput id="auth-password" name={signup ? "password1" : "password"}
                               autoComplete={signup ? "new-password" : "current-password"} required />
              </div>
              {signup && <div><Label htmlFor="auth-repeat">Repeat password</Label>
                <PasswordInput id="auth-repeat" name="password2" autoComplete="new-password" required />
              </div>}
            </>}
            <ErrorBox error={error} />
            <Button className="w-full" type="submit" disabled={disabled}>{signup ? "Create account" : busy ? "Signing in…" : "Sign in"}</Button>
          </form>
          {alternate && <a className="mt-4 block text-sm text-primary underline" href={alternate.url}>{alternate.label}</a>}
          {import.meta.env.VITE_SEENMESH_EDITION === "cloud" && <nav aria-label="Legal" className="mt-4 flex flex-wrap gap-x-4 text-xs text-muted-foreground">
            <a href="/privacy">Privacy Policy</a>
            <a href="/terms">Terms of Service</a>
          </nav>}
        </CardContent>
      </Card>
    </main>
  );
}
