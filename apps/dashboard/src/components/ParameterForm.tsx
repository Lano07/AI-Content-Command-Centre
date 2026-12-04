/** Form fields generated from a workflow's parameter schema. */

import type { Field } from "../lib/schemaForm";

export function ParameterForm({
  fields,
  values,
  onChange,
}: {
  fields: Field[];
  values: Record<string, string>;
  onChange: (name: string, value: string) => void;
}) {
  return (
    <div className="form-grid">
      {fields.map((field) => {
        const id = `param-${field.name}`;
        const value = values[field.name] ?? "";
        const hint = field.description ? <small className="hint">{field.description}</small> : null;
        const title = (
          <label htmlFor={id}>
            {field.label}
            {field.required ? <span className="required" aria-hidden="true"> *</span> : null}
          </label>
        );
        let control;
        switch (field.kind) {
          case "textarea":
            control = (
              <textarea id={id} rows={3} value={value} required={field.required}
                onChange={(e) => onChange(field.name, e.target.value)} />
            );
            break;
          case "lines":
            control = (
              <textarea id={id} rows={5} value={value} required={field.required}
                placeholder={`One per line${field.maxItems ? ` (up to ${field.maxItems})` : ""}`}
                onChange={(e) => onChange(field.name, e.target.value)} />
            );
            break;
          case "integer":
          case "number":
            control = (
              <input id={id} type="number" inputMode={field.kind === "integer" ? "numeric" : "decimal"}
                step={field.kind === "integer" ? 1 : "any"} min={field.min} max={field.max}
                value={value} placeholder={field.nullable ? "(empty)" : undefined}
                onChange={(e) => onChange(field.name, e.target.value)} />
            );
            break;
          case "boolean":
            control = (
              <input id={id} type="checkbox" checked={value === "true"}
                onChange={(e) => onChange(field.name, e.target.checked ? "true" : "false")} />
            );
            break;
          case "select":
            control = (
              <select id={id} value={value} onChange={(e) => onChange(field.name, e.target.value)}>
                {field.required ? null : <option value="">(default)</option>}
                {field.options.map((option) => (
                  <option key={JSON.stringify(option)} value={JSON.stringify(option)}>
                    {option === null ? "(none)" : String(option)}
                  </option>
                ))}
              </select>
            );
            break;
          default:
            control = (
              <input id={id} type="text" value={value} required={field.required}
                onChange={(e) => onChange(field.name, e.target.value)} />
            );
        }
        return (
          <div className={`field field-${field.kind}`} key={field.name}>
            {title}
            {control}
            {hint}
          </div>
        );
      })}
    </div>
  );
}
