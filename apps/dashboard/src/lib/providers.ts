import type { IntegrationStatus, ProviderOut } from "../api/types.gen";

const INTEGRATION_ORDER: Record<IntegrationStatus, number> = { available: 0, planned: 1, excluded: 2 };

/** Sort order for the providers page: switched on, then could be, then planned, then excluded. */
export function providerOrder(a: ProviderOut, b: ProviderOut): number {
  return (
    Number(b.enabled) - Number(a.enabled) ||
    Number(b.policy.can_enable) - Number(a.policy.can_enable) ||
    INTEGRATION_ORDER[a.integration_status] - INTEGRATION_ORDER[b.integration_status] ||
    a.name.localeCompare(b.name)
  );
}
