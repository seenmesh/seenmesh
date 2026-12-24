import { useEffect, useRef, useState } from "react";

export interface TurnstileConfig {
  siteKey: string;
  action: string;
}

interface Turnstile {
  render(container: HTMLElement, options: Record<string, unknown>): string;
  reset(id: string): void;
  remove(id: string): void;
}

let loading: Promise<Turnstile> | undefined;

function loadTurnstile() {
  // The login form can remount while the script is still downloading.
  return loading ??= new Promise<Turnstile>((resolve, reject) => {
    const script = document.createElement("script");
    function failed() {
      clearTimeout(timer);
      script.onload = script.onerror = null;
      script.remove();
      loading = undefined;
      reject(new Error("Could not load verification."));
    }
    const timer = window.setTimeout(failed, 20000);
    script.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
    script.async = true;
    script.onerror = failed;
    script.onload = () => {
      clearTimeout(timer);
      const api = (window as Window & { turnstile?: Turnstile }).turnstile;
      if (api) resolve(api);
      else failed();
    };
    document.head.appendChild(script);
  });
}

/** One challenge shared by all sign-in methods. Each response is single-use. */
export function useTurnstile(config?: TurnstileConfig | null) {
  const container = useRef<HTMLDivElement>(null);
  const widget = useRef<{ api: Turnstile; id: string }>();
  const [token, setToken] = useState("");
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const sitekey = config?.siteKey;
  const action = config?.action;

  function reset() {
    setToken("");
    setError("");
    if (widget.current) {
      const { api, id } = widget.current;
      api.reset(id);
    } else {
      setAttempt(n => n + 1);
    }
  }

  useEffect(() => {
    setToken("");
    setError("");
    if (!sitekey) return;
    let active = true;
    function restore(event: PageTransitionEvent) {
      // The back button may restore a page whose token was already submitted.
      if (event.persisted && widget.current) reset();
    }
    window.addEventListener("pageshow", restore);
    function failed(message: string) {
      if (!active) return;
      setToken("");
      setError(message);
    }
    loadTurnstile().then(api => {
      if (!active || !container.current) return;
      const id = api.render(container.current, {
        sitekey, action, size: container.current.clientWidth < 300 ? "compact" : "flexible",
        "response-field": false, retry: "never", "refresh-expired": "never", "refresh-timeout": "never",
        callback: (response: string) => {
          if (!active) return;
          setError("");
          setToken(response);
        },
        "expired-callback": () => failed("Verification expired."),
        "timeout-callback": () => failed("Verification timed out."),
        "unsupported-callback": () => failed("This browser does not support verification."),
        "error-callback": () => { failed("Verification failed."); return true; },
      });
      widget.current = { api, id };
    }).catch(() => failed("Could not load verification."));
    return () => {
      active = false;
      window.removeEventListener("pageshow", restore);
      widget.current?.api.remove(widget.current.id);
      widget.current = undefined;
    };
  }, [sitekey, action, attempt]);

  const element = config && <div className="mb-3">
    <div ref={container} className="grid justify-items-center" />
    {!token && !error && <span role="status" className="sr-only">Waiting for verification.</span>}
    {error && <p role="alert" className="mt-2 text-sm">{error}{" "}
      <button type="button" className="text-primary underline" onClick={reset}>Try again</button>
    </p>}
  </div>;
  return { element, token, reset };
}
