import { describe, expect, it } from "vitest";
import { safeUrl } from "./links";

describe("safeUrl", () => {
  it("allows only web links", () => {
    expect(safeUrl("https://example.org/terms")).toBe("https://example.org/terms");
    expect(safeUrl("http://localhost:8188")).toBe("http://localhost:8188/");
    expect(safeUrl("javascript:alert(1)")).toBeUndefined();
    expect(safeUrl("data:text/html,hi")).toBeUndefined();
    expect(safeUrl("not a url")).toBeUndefined();
    expect(safeUrl("")).toBeUndefined();
    expect(safeUrl(null)).toBeUndefined();
  });
});
