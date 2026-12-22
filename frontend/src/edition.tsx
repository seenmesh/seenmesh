import type { AccountPageEntry } from "@/lib/nav";
export { AccountPage as EditionAccountPage } from "@/pages/Account";

// The standalone dashboard has no edition-specific routes.
export const accountPages: AccountPageEntry[] = [];

export const jobView = {
  title: "Jobs",
  schedules: "Schedules",
  diagnostics: true,
  scheduleIntro: "",
};

export function AccountUsageNotice(_props: { scope?: "brands" | "manual" }) {
  return null;
}
