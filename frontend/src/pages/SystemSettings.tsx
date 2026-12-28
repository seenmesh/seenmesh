import { Navigate } from "react-router-dom";
import { useSystemSettingsAccess } from "@/components/layout/AccountSwitcher";
import { AiModels } from "@/components/LlmSettings";
import { Loading, PageHeader } from "@/components/ui/misc";
import { integrationPaths, systemSections } from "@/lib/integrationPaths";
import { useAppStore } from "@/store/app";
import { DataProviderStatus } from "./Providers";

export function SystemSettingsPage({ section }: { section: keyof typeof systemSections }) {
  const { allowed, isLoading } = useSystemSettingsAccess();
  const user = useAppStore(s => s.user);
  if (isLoading) return <Loading />;
  if (!allowed) return <Navigate replace to={!user || user.role === "admin" ? integrationPaths.accounts : "/"} />;
  return <>
    <PageHeader title={systemSections[section].label} />
    <p className="mb-4 text-sm text-muted-foreground">Changes apply to all workspaces on this installation.</p>
    {section === "providers" ? <DataProviderStatus /> : <AiModels />}
  </>;
}
