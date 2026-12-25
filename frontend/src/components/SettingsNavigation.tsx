import type { ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { PageHeader } from "@/components/ui/misc";
import { accountPages } from "@/edition";
import { integrationPaths } from "@/lib/integrationPaths";
import { useAppStore } from "@/store/app";

export function accountSettingsTabs(admin: boolean) {
  return [
    { to: "/account", label: "General" },
    ...(admin ? [{ to: integrationPaths.accounts, label: "Website data sources" }] : []),
    { to: "/team", label: "Team" },
    ...accountPages,
  ];
}

export function SettingsNavigation({ title, tabs }: {
  title: string; tabs: readonly { to: string; label: string }[];
}) {
  return <nav aria-label={title} className="mb-5 flex flex-wrap gap-x-5 gap-y-2 border-b text-sm font-medium">
    {tabs.map(tab => <NavLink key={tab.to} end to={tab.to}
      className={({ isActive }) => `border-b-2 pb-2 ${isActive ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground"}`}>
      {tab.label}
    </NavLink>)}
  </nav>;
}

export function AccountSettingsHeader({ section, actions }: { section?: string; actions?: ReactNode }) {
  const user = useAppStore(s => s.user);
  return <>
    <PageHeader title="Account settings" />
    <SettingsNavigation title="Account settings" tabs={accountSettingsTabs(!user || user.role === "admin")} />
    {section && <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-base font-semibold">{section}</h2>{actions}
    </div>}
  </>;
}
