import { describe, expect, it } from "vitest";
import { buildParameters, fieldsFromSchema, initialValues, toFieldText } from "./schemaForm";

// The parameter schema of workflows/mock/placeholder-image.v1.json.
const IMAGE_SCHEMA = {
  type: "object",
  additionalProperties: false,
  required: ["prompt"],
  properties: {
    prompt: { type: "string", minLength: 1, maxLength: 2000, description: "What the scene should show" },
    width: { type: "integer", minimum: 64, maximum: 2048, default: 1080 },
    height: { type: "integer", minimum: 64, maximum: 2048, default: 1920 },
    seed: { type: ["integer", "null"], minimum: 0, maximum: 4294967295, default: null },
    simulate_seconds: { type: "number", minimum: 0, maximum: 120, default: 1 },
    fail_mode: { enum: ["none", "retryable_once", "retryable_always", "fatal"], default: "none" },
  },
};

describe("schema form", () => {
  const fields = fieldsFromSchema(IMAGE_SCHEMA);

  it("makes one field per property", () => {
    expect(fields.map((f) => [f.name, f.kind, f.required, f.nullable])).toEqual([
      ["prompt", "textarea", true, false],
      ["width", "integer", false, false],
      ["height", "integer", false, false],
      ["seed", "integer", false, true],
      ["simulate_seconds", "number", false, false],
      ["fail_mode", "select", false, false],
    ]);
    expect(fields[0]?.description).toBe("What the scene should show");
    expect([fields[1]?.min, fields[1]?.max]).toEqual([64, 2048]);
    expect(fields[5]?.options).toEqual(["none", "retryable_once", "retryable_always", "fatal"]);
  });

  it("starts from the defaults and converts back to JSON values", () => {
    const values = initialValues(fields);
    expect(values).toEqual({
      prompt: "",
      width: "1080",
      height: "1920",
      seed: "",
      simulate_seconds: "1",
      fail_mode: '"none"',
    });
    const built = buildParameters(fields, { ...values, prompt: "a fox in the snow" });
    expect(built.problems).toEqual([]);
    expect(built.parameters).toEqual({
      prompt: "a fox in the snow",
      width: 1080,
      height: 1920,
      seed: null,
      simulate_seconds: 1,
      fail_mode: "none",
    });
  });

  it("lists obvious problems before sending", () => {
    const values = initialValues(fields);
    expect(buildParameters(fields, values).problems).toEqual(["Prompt is required"]);
    const wrong = buildParameters(fields, { ...values, prompt: "x", width: "12.5", simulate_seconds: "soon" });
    expect(wrong.problems).toEqual(["Width must be a whole number", "Simulate seconds must be a number"]);
  });

  it("leaves out cleared optional fields so the server's default applies", () => {
    const values = { ...initialValues(fields), prompt: "x", width: "", fail_mode: "" };
    const { parameters } = buildParameters(fields, values);
    expect(parameters).not.toHaveProperty("width");
    expect(parameters).not.toHaveProperty("fail_mode");
  });

  it("handles booleans, free JSON and odd schemas", () => {
    const other = fieldsFromSchema({
      type: "object",
      properties: { loud: { type: "boolean" }, extra: { type: "object" }, bad: "not a schema" },
    });
    expect(other.map((f) => f.kind)).toEqual(["boolean", "json"]);
    expect(buildParameters(other, { loud: "true", extra: '{"a": 1}' }).parameters).toEqual({
      loud: true,
      extra: { a: 1 },
    });
    expect(buildParameters(other, { loud: "false", extra: "{oops" }).problems).toEqual([
      "Extra is not valid JSON",
    ]);
    expect(fieldsFromSchema(null)).toEqual([]);
    expect(fieldsFromSchema({ type: "string" })).toEqual([]);
  });
});

describe("list parameters", () => {
  const schema = {
    type: "object",
    required: ["scenes"],
    properties: {
      scenes: { type: "array", items: { type: "string" }, maxItems: 3, description: "One per line" },
      tags: { type: "array", items: { type: "integer" } },
    },
  };

  it("writes a list of strings one per line", () => {
    const fields = fieldsFromSchema(schema);
    expect(fields.map((f) => [f.name, f.kind, f.maxItems])).toEqual([
      ["scenes", "lines", 3],
      ["tags", "json", undefined],
    ]);
    const scenes = fields[0]!;
    expect(toFieldText(scenes, ["a fox", "snow"])).toBe("a fox\nsnow");
    const built = buildParameters(fields, { scenes: " a fox at dawn \n\n fresh snow \n", tags: "" });
    expect(built.problems).toEqual([]);
    expect(built.parameters).toEqual({ scenes: ["a fox at dawn", "fresh snow"] });
  });

  it("explains too many or missing lines", () => {
    const fields = fieldsFromSchema(schema);
    expect(buildParameters(fields, { scenes: "1\n2\n3\n4" }).problems).toEqual([
      "Scenes takes at most 3 lines (got 4)",
    ]);
    expect(buildParameters(fields, { scenes: "  \n " }).problems).toEqual(["Scenes is required"]);
  });
});
