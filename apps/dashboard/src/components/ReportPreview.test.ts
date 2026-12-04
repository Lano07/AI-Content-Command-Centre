import { describe, expect, it } from "vitest";
import { readChecks } from "./ReportPreview";

describe("readChecks", () => {
  it("reads the renderer's report", () => {
    const report = {
      passed: true,
      checks: [
        { name: "resolution", passed: true, expected: "1080x1920", actual: "1080x1920" },
        { name: "loudness", passed: true, expected: "-14 LUFS (+/- 1)", actual: "-14.15 LUFS" },
      ],
    };
    expect(readChecks(report)).toEqual({ passed: true, checks: report.checks });
  });

  it("never shows a pass for a failed or malformed report", () => {
    expect(readChecks({ passed: true, checks: [{ name: "fps", passed: false }] }).passed).toBe(false);
    expect(readChecks("not a report")).toEqual({ passed: false, checks: [] });
  });
});
