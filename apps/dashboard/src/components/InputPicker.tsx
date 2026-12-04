/** Choose a job's input files: approved files of the project, per input role. */

import type { AssetOut, InputRuleOut } from "../api/types.gen";
import { formatDateTime, shortId } from "../lib/format";
import { candidates, countText, type InputSelection, roleLabel, toggle } from "../lib/inputs";
import { Empty } from "./ui";

/** Job titles by job id: "Scene 1" says more than "scene.png". */
type Titles = Readonly<Record<string, string>>;

function titleOf(asset: AssetOut, titles: Titles): string {
  return (asset.job_id && titles[asset.job_id]) || asset.filename;
}

function optionLabel(asset: AssetOut, titles: Titles): string {
  return `${titleOf(asset, titles)} · ${asset.filename} · ${shortId(asset.id)} · ${formatDateTime(asset.created_at)}`;
}

function SingleChoice({
  rule,
  options,
  selected,
  titles,
  onChange,
}: {
  rule: InputRuleOut;
  options: AssetOut[];
  selected: string[];
  titles: Titles;
  onChange: (ids: string[]) => void;
}) {
  const id = `input-${rule.role}`;
  return (
    <div className="field">
      <label htmlFor={id}>{roleLabel(rule.role)}</label>
      <select id={id} value={selected[0] ?? ""} onChange={(e) => onChange(e.target.value ? [e.target.value] : [])}>
        {rule.min_count === 0 || selected.length === 0 ? <option value="">(none)</option> : null}
        {options.map((asset) => (
          <option key={asset.id} value={asset.id}>
            {optionLabel(asset, titles)}
          </option>
        ))}
      </select>
    </div>
  );
}

function ManyChoice({
  rule,
  options,
  selected,
  titles,
  onChange,
}: {
  rule: InputRuleOut;
  options: AssetOut[];
  selected: string[];
  titles: Titles;
  onChange: (ids: string[]) => void;
}) {
  return (
    <fieldset className="input-many">
      <legend>
        {roleLabel(rule.role)} <span className="muted">({selected.length} chosen; pick in the order they should appear)</span>
      </legend>
      <div className="input-options">
        {options.map((asset) => {
          const position = selected.indexOf(asset.id);
          const checked = position >= 0;
          return (
            <label key={asset.id} className={checked ? "input-option chosen" : "input-option"}>
              <input
                type="checkbox"
                checked={checked}
                onChange={() => onChange(toggle(selected, asset.id, rule.max_count))}
              />
              {asset.media_type.startsWith("image/") ? (
                <img src={asset.content_url} alt="" loading="lazy" />
              ) : null}
              <span className="input-name">
                {checked ? <span className="order-badge">{position + 1}</span> : null}
                <strong>{titleOf(asset, titles)}</strong>{" "}
                <span className="muted">
                  {asset.filename} <span className="id">{shortId(asset.id)}</span>
                </span>
              </span>
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}

export function InputPicker({
  rules,
  assets,
  selection,
  titles = {},
  onChange,
}: {
  rules: readonly InputRuleOut[];
  assets: readonly AssetOut[];
  selection: InputSelection;
  titles?: Titles;
  onChange: (role: string, ids: string[]) => void;
}) {
  return (
    <div className="input-picker">
      {rules.map((rule) => {
        const options = candidates(rule, assets);
        const selected = selection[rule.role] ?? [];
        const hint = `${countText(rule)} (${rule.media_types.join(", ")})`;
        return (
          <div key={rule.role} className="input-rule">
            {options.length === 0 ? (
              <>
                <strong>{roleLabel(rule.role)}</strong>
                <Empty>
                  No approved {rule.media_types.join(" or ")} files in this project yet. Run a job that makes one
                  and approve its result first.
                </Empty>
              </>
            ) : rule.max_count === 1 ? (
              <SingleChoice rule={rule} options={options} selected={selected} titles={titles}
                onChange={(ids) => onChange(rule.role, ids)} />
            ) : (
              <ManyChoice rule={rule} options={options} selected={selected} titles={titles}
                onChange={(ids) => onChange(rule.role, ids)} />
            )}
            <small className="hint">Needs {hint}.</small>
          </div>
        );
      })}
    </div>
  );
}
