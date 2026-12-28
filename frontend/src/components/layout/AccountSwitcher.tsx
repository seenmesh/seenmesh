import { cloudPage, hostedDashboard, organizationId, workspaceToken } from "@/lib/workspace";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeftRight, Check } from "lucide-react";
import { useId, useState } from "react";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { ErrorBox } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { useAppStore } from "@/store/app";

interface Account {
  id: string;
  email: string;
  name: string | null;
  role: string;
  is_own: boolean;
  is_selected?: boolean;
  can_provision_password: boolean;
  can_manage_system_settings: boolean;
}

export function useAccounts() {
  const user = useAppStore(s => s.user);
  return useQuery({
    queryKey: ["accounts", user?.id],
    queryFn: () => api.get<Account[]>("/auth/accounts"),
    enabled: !!user && !cloudPage,
  });
}

export function useSystemSettingsAccess() {
  const { data, isLoading } = useAccounts();
  return { allowed: !hostedDashboard && !!data?.some(account => account.can_manage_system_settings === true), isLoading };
}

export function AccountSwitcher() {
  const { data: accounts } = useAccounts();
  const selected = useAppStore(s => s.accountId);
  const user = useAppStore(s => s.user);
  const { data: settings } = useQuery({
    queryKey: ["account-settings", user?.id, selected],
    queryFn: () => api.get<{ display_name: string }>("/account"),
    enabled: !user && !cloudPage,
  });
  const [open, setOpen] = useState(false);
  const tooltipId = useId();
  const [showTip, setShowTip] = useState(false);
  const queryClient = useQueryClient();
  const own = accounts?.find(a => a.is_own);
  const leave = useMutation({
    mutationFn: (id: string) => api.delete(`/auth/accounts/${id}/membership`),
    onSuccess: async (_, id) => {
      if (id === selected && own) {
        useAppStore.getState().selectAccount(own.id, own.role);
        window.location.replace("/");
      } else {
        await queryClient.invalidateQueries({ queryKey: ["accounts"] });
      }
    },
  });
  const current = accounts?.find(a => a.id === selected) ?? own;
  const name = current?.name || current?.email || settings?.display_name;
  if (hostedDashboard) return <CloudAccountSwitcher name={cloudPage?.dataset.name || name || "Workspaces"} />;
  if (!name) return null;
  const label = <span className="truncate text-sm text-muted-foreground" data-tooltip={name}>{name}</span>;
  if (!accounts || accounts.length < 2) return <div className="flex">{label}</div>;
  return <div className="flex min-w-0 items-center gap-1">
    {label}
    <div className="relative shrink-0" onMouseEnter={() => setShowTip(true)} onMouseLeave={() => setShowTip(false)}>
      <button type="button" aria-label="Switch workspace" aria-haspopup="dialog" aria-expanded={open}
        aria-describedby={showTip && !open ? tooltipId : undefined}
        onFocus={() => setShowTip(true)} onBlur={() => setShowTip(false)}
        onKeyDown={e => { if (e.key === "Escape") setShowTip(false); }}
        onClick={() => { setShowTip(false); leave.reset(); setOpen(true); }}
        className="flex rounded-md p-1.5 text-muted-foreground hover:bg-accent hover:text-foreground">
        <ArrowLeftRight className="h-4 w-4" />
      </button>
      {showTip && !open && <div id={tooltipId} role="tooltip"
        className="absolute left-1/2 -translate-x-1/2 top-full z-50 w-max max-w-48 rounded-md bg-slate-900 px-3 py-2 text-xs text-white shadow-md dark:bg-slate-700">
        Switch workspace
      </div>}
    </div>
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent title="Switch workspace">
        <ul className="space-y-1">
          {accounts.map(a => <li key={a.id} className="flex items-center gap-2">
            <button type="button" disabled={leave.isPending} aria-current={a.id === current?.id}
              className="flex min-w-0 flex-1 items-center gap-3 rounded-md px-3 py-2 text-left hover:bg-accent aria-[current=true]:bg-accent"
              onClick={() => {
                setOpen(false);
                if (a.id === current?.id) return;
                useAppStore.getState().selectAccount(a.id, a.role);
                window.location.assign("/");
              }}>
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{a.name || a.email}</span>
                {a.name && <span className="block truncate text-xs text-muted-foreground">{a.email}</span>}
              </span>
              {a.is_own && <span className="text-xs text-muted-foreground">Your workspace</span>}
              {a.id === current?.id && <Check aria-label="Selected" className="h-4 w-4" />}
            </button>
            {!a.is_own && <Button variant="ghost" size="sm" disabled={leave.isPending}
              aria-label={`Leave workspace ${a.email}`} onClick={() => {
                if (window.confirm(`Leave the workspace owned by ${a.email}? You will lose access to its brands.`)) leave.mutate(a.id);
              }}>Leave</Button>}
          </li>)}
        </ul>
        <ErrorBox error={leave.error} />
      </DialogContent>
    </Dialog>
  </div>;
}

function CloudAccountSwitcher({ name }: { name: string }) {
  const [open, setOpen] = useState(false);
  const select = useMutation({
    mutationFn: async (accountId: string) => {
      const response = await fetch("/api/auth/cloud/select", {
        method: "POST", headers: { "X-Auth-Token": workspaceToken(accountId) }, cache: "no-store",
      });
      if (!response.ok) throw new Error("Could not switch to this workspace.");
    },
    onSuccess: () => window.location.assign("/"),
  });
  const { data, error, isLoading } = useQuery({
    queryKey: ["cloud-accounts"],
    enabled: open,
    staleTime: 0,
    queryFn: async (): Promise<{ accounts: { id: string; name: string }[]; csrf_token: string }> => {
      const response = await fetch("/api/auth/cloud/accounts", {
        headers: { Accept: "application/json" }, cache: "no-store", redirect: "error",
      });
      if (!response.ok) throw new Error("Could not load your workspaces.");
      return response.json();
    },
  });
  return <>
    <button type="button" aria-label={`Switch workspace (current: ${name})`} aria-haspopup="dialog"
      aria-expanded={open} className="flex max-w-full items-center gap-1 rounded text-sm text-muted-foreground hover:text-foreground"
      onClick={() => { select.reset(); setOpen(true); }}>
      <span className="truncate">{name}</span><ArrowLeftRight className="h-4 w-4 shrink-0" />
    </button>
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent title="Switch workspace">
        {isLoading && <p>Loading workspaces…</p>}
        <ErrorBox error={error || select.error} />
        {data && <ul>{data.accounts.map(org => <li key={org.id}>
            <button type="button" disabled={select.isPending} onClick={() => select.mutate(org.id)}
              className="flex w-full items-center justify-between gap-2 rounded-md px-3 py-2 text-left hover:bg-accent"
              aria-current={org.id === organizationId}>
              {org.name}{org.id === organizationId && <Check aria-label="Selected" className="h-4 w-4" />}
            </button></li>)}</ul>}
      </DialogContent>
    </Dialog>
  </>;
}
