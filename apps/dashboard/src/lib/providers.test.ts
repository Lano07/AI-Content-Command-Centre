import { describe, expect, it } from "vitest";
import type { IntegrationStatus, ProviderOut } from "../api/types.gen";
import { providerOrder } from "./providers";

function provider(name: string, enabled: boolean, canEnable: boolean, status: IntegrationStatus): ProviderOut {
  return {
    id: name.toLowerCase(),
    name,
    kind: "mock",
    execution: "local",
    transport: "http_pull",
    cost_class: "free",
    integration_status: status,
    enabled,
    capabilities: [],
    source: "",
    terms_url: "",
    verified_on: null,
    quota_notes: "",
    notes: "",
    in_config: true,
    updated_at: "2026-01-01T00:00:00Z",
    policy: { can_enable: canEnable, needs_approval: false, reasons: [] },
    pending_approval_id: null,
  };
}

describe("providerOrder", () => {
  it("puts what is switched on first and what can never run last", () => {
    const list = [
      provider("Paid API", false, false, "excluded"),
      provider("Kaggle", false, false, "planned"),
      provider("Colab", false, false, "planned"),
      provider("Remote", false, true, "available"),
      provider("Mock", true, true, "available"),
    ];
    expect([...list].sort(providerOrder).map((p) => p.name)).toEqual([
      "Mock",
      "Remote",
      "Colab",
      "Kaggle",
      "Paid API",
    ]);
  });
});
