/** Small building blocks shared by every page. */

import type { ReactNode } from "react";
import { ApiError } from "../api/client";
import { label, toneOf } from "../lib/format";

export function Badge({ value, text }: { value: string; text?: string }) {
  return <span className={`badge tone-${toneOf(value)}`}>{text ?? label(value)}</span>;
}

export function PageHeader({
  title,
  subtitle,
  actions,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="page-header">
      <div>
        <h1>{title}</h1>
        {subtitle ? <p className="subtitle">{subtitle}</p> : null}
      </div>
      {actions ? <div className="actions">{actions}</div> : null}
    </header>
  );
}

export function Section({
  title,
  actions,
  children,
}: {
  title: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="card">
      <div className="card-header">
        <h2>{title}</h2>
        {actions ? <div className="actions">{actions}</div> : null}
      </div>
      {children}
    </section>
  );
}

export function KeyValues({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="key-values">
      {items.map(([key, value]) => (
        <div key={key}>
          <dt>{key}</dt>
          <dd>{value === "" || value === null || value === undefined ? "-" : value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Problem({ error }: { error: unknown }) {
  if (!error) return null;
  const message =
    error instanceof Error ? error.message : typeof error === "string" ? error : "Something went wrong.";
  const problems = error instanceof ApiError ? error.problems : [];
  return (
    <div className="notice danger" role="alert">
      <p>{message}</p>
      {problems.length > 0 ? (
        <ul>
          {problems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export function Notice({ tone = "info", children }: { tone?: "info" | "success" | "warning"; children: ReactNode }) {
  return (
    <div className={`notice ${tone}`} role="status">
      {children}
    </div>
  );
}

export function Loading({ what = "Loading" }: { what?: string }) {
  return <p className="muted">{what}...</p>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="empty">{children}</p>;
}

export function ProgressBar({ value, label: name = "Progress" }: { value: number; label?: string }) {
  const clamped = Math.min(1, Math.max(0, value));
  return (
    <progress className="progress" value={clamped} max={1} aria-label={name}>
      {Math.round(clamped * 100)}%
    </progress>
  );
}

export function Reasons({
  reasons,
  warnings = [],
}: {
  reasons: { code: string; message: string }[];
  warnings?: { code: string; message: string }[];
}) {
  if (reasons.length === 0 && warnings.length === 0) return null;
  return (
    <div className="reasons">
      {reasons.length > 0 ? (
        <div className="notice danger">
          <p>Refused by policy:</p>
          <ul>
            {reasons.map((r) => (
              <li key={r.code}>
                <code>{r.code}</code> {r.message}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {warnings.length > 0 ? (
        <div className="notice warning">
          <p>Warnings:</p>
          <ul>
            {warnings.map((w) => (
              <li key={w.code}>
                <code>{w.code}</code> {w.message}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
