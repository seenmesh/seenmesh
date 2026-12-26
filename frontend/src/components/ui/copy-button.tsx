import { useEffect, useState } from "react";
import { Check, Copy } from "lucide-react";
import { Button } from "@/components/ui/button";

export function CopyButton({ text, label, copiedLabel }: { text: string; label: string; copiedLabel: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  useEffect(() => {
    if (state === "idle") return;
    const timer = window.setTimeout(() => setState("idle"), 2500);
    return () => window.clearTimeout(timer);
  }, [state]);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setState("copied");
    } catch {
      setState("failed");
    }
  };
  return <span className="inline-flex items-center gap-2">
    <span role="status" className={state === "failed" ? "text-xs font-normal normal-case text-destructive" : "sr-only"}>
      {state === "failed" ? "Could not copy" : state === "copied" ? copiedLabel : ""}
    </span>
    <Button type="button" size="icon" variant="outline" onClick={copy} disabled={!text}
      className="h-8 w-8" aria-label={state === "copied" ? copiedLabel : label}
      data-tooltip={state === "copied" ? "Copied" : label}>
      {state === "copied" ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
    </Button>
  </span>;
}
