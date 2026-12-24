/** The store package: a reproducible zip, and the checks that must refuse a bad one. */
import { mkdtempSync, readFileSync, readdirSync, rmSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { afterAll, beforeAll, describe, expect, test } from "vitest";
import { checkPackage, unzip, zip } from "../scripts/package-lib.mjs";

const root = fileURLToPath(new URL("..", import.meta.url));
const out = mkdtempSync(join(tmpdir(), "agent-eta-package-test-"));
const bundledFile = join(out, "bundled.json");
let files: Map<string, Uint8Array>;
let bundled: string[];
const repository = join(root, "../..");
const legal = new Map(
  ["LICENSE", "NOTICE"].map((name) => [name, readFileSync(join(repository, name))] as const),
);

beforeAll(() => {
  execFileSync(
    process.execPath,
    ["scripts/build.mjs", "--out", join(out, "dist"), "--modules", bundledFile],
    { cwd: root, stdio: "pipe", env: { ...process.env, ETA_SYNC_ORIGINS: "" } },
  );
  const dist = join(out, "dist");
  files = new Map(
    readdirSync(dist, { recursive: true, encoding: "utf8" })
      .filter((name) => statSync(join(dist, name)).isFile())
      .map((name) => [name.replaceAll("\\", "/"), readFileSync(join(dist, name))]),
  );
  bundled = JSON.parse(readFileSync(bundledFile, "utf8")) as string[];
}, 60_000);
afterAll(() => rmSync(out, { recursive: true, force: true }));

const { version } = JSON.parse(readFileSync(join(root, "package.json"), "utf8")) as {
  version: string;
};
const problems = (changed: Map<string, Uint8Array>): string[] =>
  checkPackage(changed, {
    version,
    syncOrigins: [],
    bundled,
    legal,
    localPaths: [root, process.env["HOME"] ?? root],
  });

const text = (value: string): Uint8Array => new TextEncoder().encode(value);
const withFile = (name: string, content: string | Uint8Array): Map<string, Uint8Array> =>
  new Map([...files, [name, typeof content === "string" ? text(content) : content]]);
const withManifest = (change: (manifest: Record<string, unknown>) => void) => {
  const manifest = JSON.parse(new TextDecoder().decode(files.get("manifest.json"))) as Record<
    string,
    unknown
  >;
  change(manifest);
  return withFile("manifest.json", JSON.stringify(manifest));
};
const appended = (name: string, extra: string): Map<string, Uint8Array> =>
  withFile(name, `${new TextDecoder().decode(files.get(name))}\n${extra}`);

describe("the zip", () => {
  test("contains the files unchanged and does not depend on their order", () => {
    const packed = zip(files);
    expect(zip(new Map([...files].reverse()))).toEqual(packed);
    const unpacked = unzip(packed);
    expect([...unpacked.keys()]).toEqual([...files.keys()].sort());
    for (const [name, content] of files) {
      expect(Buffer.from(unpacked.get(name) ?? [])).toEqual(Buffer.from(content));
    }
  });

  test("records no time of building", () => {
    const first = zip(new Map([["a.txt", text("a")]]));
    const header = Buffer.from(first);
    expect([header.readUInt16LE(10), header.readUInt16LE(12)]).toEqual([0, (1 << 5) | 1]);
  });

  test("is refused when damaged", () => {
    const packed = Buffer.from(zip(new Map([["a.txt", text("aaaaaaaaaaaaaaaa")]])));
    packed[36] = (packed[36] ?? 0) ^ 0xff;
    expect(() => unzip(packed)).toThrow();
  });
});

describe("the checks", () => {
  test("accept the build as it is", () => {
    expect(problems(files)).toEqual([]);
    expect(bundled).toEqual(expect.arrayContaining(["react", "react-dom", "scheduler"]));
  });

  test.each([
    ["a source map", () => withFile("background.js.map", "{}"), "unexpected file"],
    ["a test file", () => withFile("tests/detector.test.js", ""), "unexpected file"],
    ["a missing file", () => new Map([...files].filter(([n]) => n !== "content.js")), "missing"],
    [
      "a source map comment",
      () => appended("content.js", "//# sourceMappingURL=content.js.map"),
      "source map",
    ],
    ["a local path", () => appended("background.js", `// ${root}src`), "local path"],
    [
      "a path of another machine",
      () => appended("content.js", "// /Users/someone/x"),
      "local path",
    ],
    ["a Windows path", () => appended("content.js", "// C:\\Users\\someone"), "local path"],
    ["the test predictor", () => appended("background.js", "'test_stand_in'"), "test code"],
    [
      "a remote script",
      () => appended("popup.html", '<script src="https://example.org/a.js"></script>'),
      "remote",
    ],
    [
      "another permission",
      () => withManifest((m) => (m["permissions"] as string[]).push("tabs")),
      "permissions",
    ],
    [
      "another website",
      () => withManifest((m) => (m["optional_host_permissions"] as string[]).push("<all_urls>")),
      "optional_host_permissions",
    ],
    [
      "access at installation",
      () => withManifest((m) => (m["host_permissions"] = ["https://chatgpt.com/*"])),
      "manifest keys",
    ],
    ["another version", () => withManifest((m) => (m["version"] = "9.9.9")), "version"],
    [
      "a weaker content security policy",
      () =>
        withManifest(
          (m) =>
            (m["content_security_policy"] = { extension_pages: "script-src 'self' 'unsafe-eval'" }),
        ),
      "content security policy",
    ],
    [
      "a long description",
      () => withManifest((m) => (m["description"] = "x".repeat(133))),
      "description",
    ],
    [
      "a missing attribution",
      () => withFile("THIRD_PARTY_NOTICES.txt", "react\n"),
      "third-party notices",
    ],
    ["no licence", () => new Map([...files].filter(([n]) => n !== "LICENSE")), "LICENSE"],
    ["an altered licence", () => appended("LICENSE", "and more"), "LICENSE differs"],
    ["an altered notice", () => withFile("NOTICE", "Copyright someone else"), "NOTICE differs"],
  ])("refuse %s", (_, changed, expected) => {
    expect(problems(changed()).join("\n")).toContain(expected);
  });
});
