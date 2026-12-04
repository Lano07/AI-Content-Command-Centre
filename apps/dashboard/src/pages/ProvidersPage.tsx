import { useState } from "react";
import { api } from "../api/endpoints";
import type { ProviderOut } from "../api/types.gen";
import { Badge, Empty, Loading, Notice, PageHeader, Problem, Section } from "../components/ui";
import { label, shortId, timeAgo } from "../lib/format";
import { safeUrl } from "../lib/links";
import { providerOrder } from "../lib/providers";
import { Link } from "../lib/router";
import { jobPath } from "../lib/routes";
import { useResource } from "../lib/useResource";

function ExternalLink({ url, children }: { url: string; children: string }) {
  const href = safeUrl(url);
  return href ? (
    <a href={href} target="_blank" rel="noreferrer">
      {children}
    </a>
  ) : null;
}

function ProviderCard({ provider, onChanged }: { provider: ProviderOut; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [approvalId, setApprovalId] = useState<string | null>(null);
  const policy = provider.policy;

  async function switchTo(enabled: boolean) {
    setBusy(true);
    setError(null);
    try {
      const result = await api.providers.update(provider.id, { enabled });
      setApprovalId(result.approval_id);
      onChanged();
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  let control;
  if (provider.enabled) {
    control = (
      <button type="button" disabled={busy} onClick={() => switchTo(false)}>
        Switch off
      </button>
    );
  } else if (provider.pending_approval_id || approvalId) {
    control = <Link to="/approvals">Waiting for your approval</Link>;
  } else if (policy.can_enable) {
    control = (
      <button type="button" className="primary" disabled={busy} onClick={() => switchTo(true)}>
        {policy.needs_approval ? "Request to switch on" : "Switch on"}
      </button>
    );
  } else {
    control = <span className="muted">Cannot be switched on</span>;
  }

  return (
    <article className="card provider" aria-labelledby={`provider-${provider.id}`}>
      <div className="card-header">
        <div>
          <h3 id={`provider-${provider.id}`}>{provider.name}</h3>
          <p className="muted">
            <code>{provider.id}</code> - {label(provider.kind)}, {provider.execution}
          </p>
        </div>
        <Badge value={provider.enabled ? "available" : "cancelled"} text={provider.enabled ? "on" : "off"} />
      </div>
      <p className="badges">
        <Badge value={provider.cost_class} />
        <Badge value={provider.integration_status} />
        {provider.capabilities.map((capability) => (
          <span key={capability} className="badge tone-neutral">
            {capability}
          </span>
        ))}
      </p>
      {provider.notes ? <p>{provider.notes}</p> : null}
      {provider.quota_notes ? <p className="muted">Quota: {provider.quota_notes}</p> : null}
      <p className="muted">
        Facts checked: {provider.verified_on ?? "never"}{" "}
        <ExternalLink url={provider.source}>source</ExternalLink>{" "}
        <ExternalLink url={provider.terms_url}>terms</ExternalLink>
        {provider.in_config ? null : " - removed from config/providers.toml"}
      </p>
      {provider.enabled || policy.reasons.length === 0 ? null : (
        <div className="why-off">
          <p>Why it stays off:</p>
          <ul>
            {policy.reasons.map((reason) => (
              <li key={reason.code}>{reason.message}</li>
            ))}
          </ul>
        </div>
      )}
      {approvalId ? (
        <Notice tone="warning">
          Trial providers need a separate approval: decide it on the <Link to="/approvals">Approvals</Link> page.
        </Notice>
      ) : null}
      <Problem error={error} />
      <div className="actions">{control}</div>
    </article>
  );
}

export function ProvidersPage() {
  const providers = useResource((signal) => api.providers.list({ signal }), [], 15000);
  const workers = useResource((signal) => api.workers({ signal }), [], 5000);
  const models = useResource((signal) => api.models({ signal }), []);
  const workflows = useResource((signal) => api.workflows({ signal }), []);

  return (
    <>
      <PageHeader
        title="Providers"
        subtitle="Where work can run. Paid and unknown-cost providers can never be switched on; trial providers need your approval."
      />
      <Problem error={providers.error} />
      {providers.data === undefined ? (
        <Loading />
      ) : (
        <div className="provider-grid">
          {[...providers.data].sort(providerOrder).map((provider) => (
            <ProviderCard key={provider.id} provider={provider} onChanged={providers.reload} />
          ))}
        </div>
      )}

      <Section title="Workers">
        <Problem error={workers.error} />
        {workers.data === undefined ? (
          <Loading />
        ) : workers.data.length === 0 ? (
          <Empty>
            No worker has connected yet. Start the local one with <code>uv run accc worker</code>.
          </Empty>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Worker</th>
                  <th scope="col">State</th>
                  <th scope="col">Providers</th>
                  <th scope="col">Engines</th>
                  <th scope="col">Last seen</th>
                  <th scope="col">Current job</th>
                </tr>
              </thead>
              <tbody>
                {workers.data.map((worker) => (
                  <tr key={worker.id}>
                    <td><code>{worker.id}</code></td>
                    <td><Badge value={worker.online ? "available" : "cancelled"} text={worker.online ? "online" : "offline"} /></td>
                    <td>{worker.providers.join(", ")}</td>
                    <td>{worker.engines.join(", ")}</td>
                    <td className="nowrap" title={worker.last_seen_at}>{timeAgo(worker.last_seen_at)}</td>
                    <td>
                      {worker.current_job_id ? (
                        <Link to={jobPath(worker.current_job_id)}>{shortId(worker.current_job_id)}</Link>
                      ) : (
                        "-"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <Section title="Models and licences">
        <Problem error={models.error} />
        {models.data === undefined ? (
          <Loading />
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Model</th>
                  <th scope="col">Capability</th>
                  <th scope="col">Code licence</th>
                  <th scope="col">Weights licence</th>
                  <th scope="col">Commercial use</th>
                  <th scope="col">Checked</th>
                </tr>
              </thead>
              <tbody>
                {models.data.map((model) => (
                  <tr key={model.id}>
                    <td>
                      <strong>{model.name}</strong> <span className="muted id">{model.id}</span>
                      {model.notes ? <div className="muted">{model.notes}</div> : null}
                    </td>
                    <td>{model.capability}</td>
                    <td>{model.code_licence || "-"}</td>
                    <td>
                      {model.weights_licence || "-"}{" "}
                      <ExternalLink url={model.licence_url}>licence</ExternalLink>
                    </td>
                    <td><Badge value={model.commercial_use} /></td>
                    <td className="nowrap">{model.verified_on ?? "never"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <Section title="Workflows">
        <Problem error={workflows.error} />
        {workflows.data === undefined ? (
          <Loading />
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Workflow</th>
                  <th scope="col">Engine</th>
                  <th scope="col">Model</th>
                  <th scope="col">Providers</th>
                  <th scope="col">Status</th>
                </tr>
              </thead>
              <tbody>
                {workflows.data.map((workflow) => (
                  <tr key={workflow.id}>
                    <td>
                      <strong>{workflow.name}</strong> <code>{workflow.id}</code>
                      <div className="muted">{workflow.source_path}</div>
                    </td>
                    <td>{workflow.engine}</td>
                    <td>{workflow.model_id ?? "-"}</td>
                    <td>{workflow.providers.join(", ")}</td>
                    <td><Badge value={workflow.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
    </>
  );
}
