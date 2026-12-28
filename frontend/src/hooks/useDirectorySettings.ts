import { useQuery } from "@tanstack/react-query";
import { organizationId } from "@/lib/workspace";

export interface DirectorySettings {
  name: string;
  can_manage: boolean;
  csrf_token: string;
}

export const directoryKey = () => ["cloud-organization", organizationId];

export async function directoryRequest<T>(action: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`/console/${organizationId}/${action}/`, {
    ...options, headers: { Accept: "application/json" }, redirect: "error", cache: "no-store",
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(typeof error?.detail === "string" ? error.detail : `Could not load or update this workspace (${response.status}).`);
  }
  return response.json();
}

// The directory owns account names and membership. Editions may extend the same response.
export function useDirectorySettings<T extends DirectorySettings = DirectorySettings>(refresh = false) {
  return useQuery({
    queryKey: directoryKey(),
    enabled: !!organizationId,
    queryFn: () => directoryRequest<T>("settings"),
    refetchInterval: refresh ? 30_000 : false,
  });
}
