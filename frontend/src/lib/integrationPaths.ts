export const systemSettingsPath = "/system-settings";
export const systemSections = {
  providers: { id: "data-providers", label: "Data providers" },
  models: { id: "ai-models", label: "AI models" },
} as const;

// Keep the old ?tab= values as keys so saved links resolve to the same section.
export const integrationPaths = {
  accounts: "/integrations/website-data-sources",
  models: `${systemSettingsPath}/${systemSections.models.id}`,
  providers: `${systemSettingsPath}/${systemSections.providers.id}`,
} as const;
