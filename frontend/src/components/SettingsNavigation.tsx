import { NavLink } from "react-router-dom";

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
