import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Navigate } from "react-router-dom";
import { useSystemSettingsAccess } from "@/components/layout/AccountSwitcher";
import { SettingsNavigation } from "@/components/SettingsNavigation";
import { AiModels } from "@/components/LlmSettings";
import { ErrorBox, Loading, PageHeader } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { integrationPaths } from "@/lib/integrationPaths";
import { useAppStore } from "@/store/app";
import { NameCard } from "./Account";
import { DataProviderStatus } from "./Providers";

function InstallationSettings() {
  const client = useQueryClient();
  const queryKey = ["installation"];
  const { data, error } = useQuery({ queryKey, queryFn: () => api.get<{ name: string }>("/organization") });
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading />;
  return <NameCard label="Installation name" name={data.name} canEdit onSave={async display_name => {
    const updated = await api.patch<{ name: string }>("/organization", { display_name });
    client.setQueryData(queryKey, updated);
  }} />;
}

const tabs = [
  { id: "providers", to: integrationPaths.providers, label: "Data providers", Panel: DataProviderStatus },
  { id: "models", to: integrationPaths.models, label: "AI models", Panel: AiModels },
  { id: "installation", to: "/system-settings/installation", label: "Installation", Panel: InstallationSettings },
] as const;

export function SystemSettingsPage({ section }: { section: string }) {
  const { allowed, isLoading } = useSystemSettingsAccess();
  const user = useAppStore(s => s.user);
  if (isLoading) return <Loading />;
  if (!allowed) return <Navigate replace to={!user || user.role === "admin" ? integrationPaths.accounts : "/"} />;
  const active = tabs.find(tab => tab.id === section);
  if (!active) return <Navigate replace to={integrationPaths.providers} />;
  return <>
    <PageHeader title="System settings" />
    <SettingsNavigation title="System settings" tabs={tabs} />
    <p className="mb-4 text-sm text-muted-foreground">Changes apply to all accounts on this installation.</p>
    <active.Panel />
  </>;
}
