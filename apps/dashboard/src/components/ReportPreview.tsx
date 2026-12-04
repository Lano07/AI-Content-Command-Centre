/** A video's validation report (report.json from the renderer), as a list of checks. */

import { useEffect, useState } from "react";
import { asArray, asRecord } from "../lib/format";
import { Badge } from "./ui";

interface Check {
  name: string;
  passed: boolean;
  expected: string;
  actual: string;
}

export function readChecks(report: unknown): { passed: boolean; checks: Check[] } {
  const data = asRecord(report);
  const checks = asArray(data.checks).map((raw) => {
    const item = asRecord(raw);
    return {
      name: String(item.name ?? ""),
      passed: item.passed === true,
      expected: String(item.expected ?? ""),
      actual: String(item.actual ?? ""),
    };
  });
  return { passed: data.passed === true && checks.every((c) => c.passed), checks };
}

export function ReportPreview({ url }: { url: string }) {
  const [report, setReport] = useState<unknown>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    fetch(url, { credentials: "same-origin", signal: controller.signal })
      .then((response) => (response.ok ? response.json() : Promise.reject(new Error("failed"))))
      .then(setReport)
      .catch((error: unknown) => {
        if (!(error instanceof DOMException && error.name === "AbortError")) setFailed(true);
      });
    return () => controller.abort();
  }, [url]);
  if (failed) return <p className="muted">Report unavailable.</p>;
  if (report === null) return <p className="muted">Loading...</p>;
  const { passed, checks } = readChecks(report);
  return (
    <div className="report">
      <p>
        <Badge value={passed ? "completed" : "failed"} text={passed ? "All checks passed" : "Checks failed"} />
      </p>
      <table className="checks">
        <caption className="visually-hidden">Export checks</caption>
        <thead>
          <tr>
            <th scope="col">Check</th>
            <th scope="col">Result</th>
            <th scope="col">Value</th>
          </tr>
        </thead>
        <tbody>
          {checks.map((check) => (
            <tr key={check.name}>
              <td>{check.name}</td>
              <td>
                <span aria-hidden="true">{check.passed ? "✓" : "✗"}</span>
                <span className="visually-hidden">{check.passed ? "passed" : "failed"}</span>
              </td>
              <td title={`expected ${check.expected}`}>{check.actual}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
