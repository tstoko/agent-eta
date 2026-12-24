import { readFileSync } from "node:fs";
import { expect, test } from "vitest";

const golden = JSON.parse(
  readFileSync(new URL("../../../tests/fixtures/predictor/golden.json", import.meta.url), "utf8"),
) as { predictor_version: string; cases: unknown[] };

test("the shared golden cases are readable from TypeScript", () => {
  expect(golden.predictor_version).toBe("0.2.0");
  expect(golden.cases.length).toBeGreaterThan(40);
});
