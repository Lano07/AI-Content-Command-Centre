import { describe, expect, it } from "vitest";
import {
  asArray,
  asRecord,
  asText,
  formatBytes,
  formatDateTime,
  label,
  percent,
  sentence,
  shortId,
  timeAgo,
  toneOf,
} from "./format";

describe("format", () => {
  it("turns codes into words", () => {
    expect(label("awaiting_approval")).toBe("awaiting approval");
    expect(sentence("run_generation")).toBe("Run generation");
    expect(toneOf("completed")).toBe("success");
    expect(toneOf("blocked_by_policy")).toBe("danger");
    expect(toneOf("something_new")).toBe("neutral");
  });

  it("says how long ago something happened", () => {
    const now = Date.parse("2026-06-01T12:00:00Z");
    expect(timeAgo(null, now)).toBe("-");
    expect(timeAgo("not a date", now)).toBe("not a date");
    expect(timeAgo("2026-06-01T11:59:55Z", now)).toBe("just now");
    expect(timeAgo("2026-06-01T11:59:30Z", now)).toBe("30 s ago");
    expect(timeAgo("2026-06-01T11:45:00Z", now)).toBe("15 min ago");
    expect(timeAgo("2026-05-31T12:00:00Z", now)).toBe("24 h ago");
    expect(timeAgo("2026-05-25T12:00:00Z", now)).toBe("7 days ago");
    expect(timeAgo("2026-06-01T12:05:00Z", now)).toBe("in the future");
    expect(formatDateTime(null)).toBe("-");
    expect(formatDateTime("garbage")).toBe("garbage");
  });

  it("formats sizes, IDs and fractions", () => {
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(1023)).toBe("1023 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(20 * 1024)).toBe("20 KB");
    expect(formatBytes(5 * 1024 * 1024)).toBe("5.0 MB");
    expect(shortId("job_01JF3ZABCDEF")).toBe("ABCDEF");
    expect(shortId("abc")).toBe("abc");
    expect(percent(0.456)).toBe("46%");
    expect(percent(3)).toBe("100%");
    expect(percent(-1)).toBe("0%");
  });

  it("reads free-form details safely", () => {
    expect(asRecord({ a: 1 })).toEqual({ a: 1 });
    expect(asRecord([1])).toEqual({});
    expect(asRecord(null)).toEqual({});
    expect(asArray([1, 2])).toEqual([1, 2]);
    expect(asArray("x")).toEqual([]);
    expect(asText(undefined)).toBe("");
    expect(asText("x")).toBe("x");
    expect(asText({ a: 1 })).toBe('{"a":1}');
  });
});
