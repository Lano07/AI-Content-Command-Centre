/**
 * Build a simple form from a workflow's parameter schema (JSON Schema, type object).
 *
 * Each top-level property becomes one field. Values are kept as strings while
 * editing and converted back to JSON values on submit. The server validates
 * again with the full schema, so this only needs to be helpful, not complete.
 */

export type FieldKind = "text" | "textarea" | "lines" | "integer" | "number" | "boolean" | "select" | "json";
export type JsonValue = string | number | boolean | null | JsonValue[] | { [key: string]: JsonValue };

export interface Field {
  name: string;
  label: string;
  kind: FieldKind;
  required: boolean;
  nullable: boolean;
  description: string;
  options: JsonValue[];
  min?: number;
  max?: number;
  /** For "lines" (a list of strings): how many lines are allowed. */
  maxItems?: number;
  defaultValue: JsonValue | undefined;
}

type Schema = Record<string, unknown>;

function isSchema(value: unknown): value is Schema {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function typesOf(schema: Schema): string[] {
  const type = schema.type;
  if (typeof type === "string") return [type];
  if (Array.isArray(type)) return type.filter((t): t is string => typeof t === "string");
  return [];
}

function kindOf(schema: Schema, types: string[]): FieldKind {
  if (Array.isArray(schema.enum)) return "select";
  const main = types.filter((t) => t !== "null");
  if (main.length !== 1) return "json";
  switch (main[0]) {
    case "string":
      return typeof schema.maxLength === "number" && schema.maxLength <= 200 ? "text" : "textarea";
    case "integer":
      return "integer";
    case "number":
      return "number";
    case "boolean":
      return "boolean";
    case "array":
      // A list of strings is written one per line; any other list stays JSON.
      return isSchema(schema.items) && typesOf(schema.items).includes("string") ? "lines" : "json";
    default:
      return "json";
  }
}

export function fieldLabel(name: string): string {
  const text = name.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function fieldsFromSchema(schema: unknown): Field[] {
  if (!isSchema(schema) || !isSchema(schema.properties)) return [];
  const required = new Set(Array.isArray(schema.required) ? schema.required : []);
  return Object.entries(schema.properties).flatMap(([name, value]) => {
    if (!isSchema(value)) return [];
    const types = typesOf(value);
    const options = Array.isArray(value.enum) ? (value.enum as JsonValue[]) : [];
    return [
      {
        name,
        label: fieldLabel(name),
        kind: kindOf(value, types),
        required: required.has(name),
        nullable: types.includes("null") || options.includes(null),
        description: typeof value.description === "string" ? value.description : "",
        options,
        min: typeof value.minimum === "number" ? value.minimum : undefined,
        max: typeof value.maximum === "number" ? value.maximum : undefined,
        maxItems: typeof value.maxItems === "number" ? value.maxItems : undefined,
        defaultValue: "default" in value ? (value.default as JsonValue) : undefined,
      },
    ];
  });
}

/** The text shown in a field for a JSON value. Select options are stored as JSON text. */
export function toFieldText(field: Field, value: JsonValue | undefined): string {
  if (value === undefined || value === null) return field.kind === "select" && value === null ? "null" : "";
  if (field.kind === "lines" && Array.isArray(value)) return value.map(String).join("\n");
  if (field.kind === "select" || field.kind === "json") return JSON.stringify(value);
  return String(value);
}

export function initialValues(fields: Field[]): Record<string, string> {
  return Object.fromEntries(fields.map((f) => [f.name, toFieldText(f, f.defaultValue)]));
}

export interface BuiltParameters {
  parameters: Record<string, JsonValue>;
  problems: string[];
}

/** Convert the form's text values into job parameters; list obvious problems. */
export function buildParameters(fields: Field[], values: Record<string, string>): BuiltParameters {
  const parameters: Record<string, JsonValue> = {};
  const problems: string[] = [];
  for (const field of fields) {
    const raw = values[field.name] ?? "";
    const text = field.kind === "textarea" || field.kind === "text" ? raw : raw.trim();
    if (text === "" && field.kind !== "boolean") {
      if (field.required) problems.push(`${field.label} is required`);
      else if (field.nullable && field.kind !== "text" && field.kind !== "textarea") {
        parameters[field.name] = null;
      }
      continue;
    }
    switch (field.kind) {
      case "text":
      case "textarea":
        parameters[field.name] = text;
        break;
      case "lines": {
        const lines = text.split("\n").map((line) => line.trim()).filter((line) => line !== "");
        if (field.maxItems !== undefined && lines.length > field.maxItems) {
          problems.push(`${field.label} takes at most ${field.maxItems} lines (got ${lines.length})`);
        } else {
          parameters[field.name] = lines;
        }
        break;
      }
      case "integer":
      case "number": {
        const number = Number(text);
        if (!Number.isFinite(number) || (field.kind === "integer" && !Number.isInteger(number))) {
          problems.push(`${field.label} must be ${field.kind === "integer" ? "a whole number" : "a number"}`);
        } else {
          parameters[field.name] = number;
        }
        break;
      }
      case "boolean":
        parameters[field.name] = text === "true";
        break;
      case "select":
      case "json":
        try {
          parameters[field.name] = JSON.parse(text) as JsonValue;
        } catch {
          problems.push(`${field.label} is not valid JSON`);
        }
        break;
    }
  }
  return { parameters, problems };
}
