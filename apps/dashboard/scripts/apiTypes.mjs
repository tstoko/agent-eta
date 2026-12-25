// @ts-check
/**
 * Writes `src/api/types.ts` from `docs/openapi.json`, for the answers the dashboard reads.
 * A unit test fails when the two differ.
 */
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const ANSWERS = [
  "SessionOut",
  "ChangesOut",
  "TaskList",
  "TaskFilterValues",
  "TaskForecastBatch",
  "TaskDetail",
  "TaskForecastHistory",
  "EventList",
  "RunList",
  "RunDetail",
  "RunForecastHistory",
  "WorkflowList",
  "WorkflowDetail",
  "WorkflowForecastOut",
  "CalibrationOut",
  "StoredData",
  "DeletedRunOut",
  "RetentionOut",
  "RetentionPreview",
  "SharedTrainingOut",
];
const spec = new URL("../../../docs/openapi.json", import.meta.url);
export const target = fileURLToPath(new URL("../src/api/types.ts", import.meta.url));

/** @typedef {Record<string, any>} Schema */

export function generate() {
  /** @type {Record<string, Schema>} */
  const schemas = JSON.parse(readFileSync(spec, "utf8")).components.schemas;
  const queue = [...ANSWERS];
  /** @type {Map<string, string>} */
  const done = new Map();

  /** @param {Schema} s @returns {string} */
  const type = (s) => {
    if (s["$ref"]) {
      const name = s["$ref"].split("/").at(-1);
      queue.push(name);
      return name;
    }
    if (s["anyOf"]) return s["anyOf"].map(type).join(" | ");
    if ("const" in s) return JSON.stringify(s["const"]);
    if (s["enum"])
      return s["enum"].map((/** @type {unknown} */ v) => JSON.stringify(v)).join(" | ");
    if (s["type"] === "array") return `(${type(s["items"])})[]`;
    if (s["type"] === "object") {
      const values = s["additionalProperties"];
      return `Record<string, ${typeof values === "object" ? type(values) : "unknown"}>`;
    }
    if (s["type"] === "integer" || s["type"] === "number") return "number";
    if (s["type"] === "string" || s["type"] === "boolean" || s["type"] === "null") return s["type"];
    return "unknown";
  };

  for (let name = queue.shift(); name !== undefined; name = queue.shift()) {
    const schema = schemas[name];
    if (done.has(name) || !schema) continue;
    done.set(name, "");
    if (!schema["properties"]) {
      done.set(name, `export type ${name} = ${type(schema)};\n`);
      continue;
    }
    // Fields with a default are always sent, so none is optional in an answer.
    const fields = Object.entries(schema["properties"]).map(
      ([field, s]) => `  ${field}: ${type(s)};`,
    );
    done.set(name, `export interface ${name} {\n${fields.join("\n")}\n}\n`);
  }
  const body = [...done.keys()].sort().map((name) => done.get(name));
  return `// Generated from docs/openapi.json by \`npm run types\`. Do not edit.\n\n${body.join("\n")}`;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) writeFileSync(target, generate());
