// @ts-check
/**
 * The store package: a zip whose bytes depend only on the files in it, and the checks on what it
 * contains. The expected permissions are written out here on purpose, apart from `manifest.mjs`, so
 * that a change there does not pass unnoticed.
 */
import { crc32, deflateRawSync, inflateRawSync } from "node:zlib";
import { LEGAL_FILES, NOTICES_FILE } from "../../../infra/release/notices.mjs";

/** 1980-01-01 00:00, the earliest time a zip can record. */
const DOS_DATE = (1 << 5) | 1;
const UTF8_NAMES = 0x0800;
const DEFLATE = 8;

/**
 * @param {ReadonlyMap<string, Uint8Array>} files by their path inside the zip
 * @returns {Buffer}
 */
export function zip(files) {
  const local = [];
  const central = [];
  let offset = 0;
  for (const name of [...files.keys()].sort()) {
    const content = files.get(name) ?? new Uint8Array();
    const encoded = Buffer.from(name, "utf8");
    const packed = deflateRawSync(content, { level: 9 });
    const shared = Buffer.alloc(26);
    shared.writeUInt16LE(20, 0); // version needed to unpack
    shared.writeUInt16LE(UTF8_NAMES, 2);
    shared.writeUInt16LE(DEFLATE, 4);
    shared.writeUInt16LE(0, 6); // time of day
    shared.writeUInt16LE(DOS_DATE, 8);
    shared.writeUInt32LE(crc32(content), 10);
    shared.writeUInt32LE(packed.length, 14);
    shared.writeUInt32LE(content.length, 18);
    shared.writeUInt16LE(encoded.length, 22);
    shared.writeUInt16LE(0, 24); // no extra field
    const header = Buffer.alloc(4);
    header.writeUInt32LE(0x04034b50);
    local.push(header, shared, encoded, packed);

    const entry = Buffer.alloc(6);
    entry.writeUInt32LE(0x02014b50);
    entry.writeUInt16LE((3 << 8) | 20, 4); // made on a Unix
    const rest = Buffer.alloc(14);
    rest.writeUInt32LE((0o100644 << 16) >>> 0, 6); // a plain file, readable by all
    rest.writeUInt32LE(offset, 10);
    central.push(entry, shared, rest, encoded);
    offset += 30 + encoded.length + packed.length;
  }
  const directory = Buffer.concat(central);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(files.size, 8);
  end.writeUInt16LE(files.size, 10);
  end.writeUInt32LE(directory.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...local, directory, end]);
}

/**
 * Reads what `zip` wrote and verifies every checksum.
 * @param {Uint8Array} bytes
 * @returns {Map<string, Buffer>}
 */
export function unzip(bytes) {
  const buffer = Buffer.from(bytes);
  const end = buffer.length - 22;
  if (buffer.readUInt32LE(end) !== 0x06054b50) throw new Error("not a zip");
  const files = new Map();
  let position = buffer.readUInt32LE(end + 16);
  for (let i = 0; i < buffer.readUInt16LE(end + 10); i += 1) {
    if (buffer.readUInt32LE(position) !== 0x02014b50) throw new Error("damaged directory");
    const checksum = buffer.readUInt32LE(position + 16);
    const packedSize = buffer.readUInt32LE(position + 20);
    const nameLength = buffer.readUInt16LE(position + 28);
    const start = buffer.readUInt32LE(position + 42);
    const name = buffer.toString("utf8", position + 46, position + 46 + nameLength);
    const data = start + 30 + nameLength + buffer.readUInt16LE(start + 28);
    const content = inflateRawSync(buffer.subarray(data, data + packedSize));
    if (crc32(content) !== checksum) throw new Error(`${name} is damaged`);
    files.set(name, content);
    position += 46 + nameLength;
  }
  return files;
}

const FIXED_FILES = [
  "manifest.json",
  "popup.html",
  "background.js",
  "content.js",
  "icons/16.png",
  "icons/32.png",
  "icons/48.png",
  "icons/128.png",
  NOTICES_FILE,
  ...LEGAL_FILES,
];
/** The popup is one script and one style sheet, named after their content. */
const HASHED_FILES = [/^assets\/popup-[\w-]+\.js$/, /^assets\/popup-[\w-]+\.css$/];

const MANIFEST_KEYS = [
  "manifest_version",
  "name",
  "version",
  "description",
  "minimum_chrome_version",
  "permissions",
  "optional_host_permissions",
  "background",
  "action",
  "icons",
  "content_security_policy",
];
const PERMISSIONS = ["storage", "scripting", "alarms"];
const HOSTS = [
  "https://chatgpt.com/*",
  "https://claude.ai/*",
  "http://127.0.0.1/*",
  "http://localhost/*",
];

/** @param {readonly string[]} syncOrigins */
const contentSecurityPolicy = (syncOrigins) =>
  [
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self'",
    ["connect-src 'self' http://127.0.0.1:* http://localhost:*", ...syncOrigins].join(" "),
    "base-uri 'none'",
    "form-action 'none'",
    "frame-ancestors 'none'",
  ].join("; ");

/** What no file of the package may contain. */
const FORBIDDEN = [
  { problem: "refers to a source map", pattern: /sourceMappingURL/ },
  {
    problem: "contains a local path",
    pattern: /\/(Users|home)\/[\w.-]+|[A-Za-z]:\\{1,2}Users\\|file:\/\/\//,
  },
  { problem: "contains test code", pattern: /test_stand_in|testPredictor|fakeSite|@playwright/ },
  {
    problem: "loads remote code",
    pattern: /<(script|link)\b[^>]*(src|href)\s*=\s*["']?(https?:)?\/\/|importScripts\s*\(/i,
  },
];

/**
 * @typedef {object} Expected
 * @property {string} version of `package.json`
 * @property {readonly string[]} syncOrigins named in `ETA_SYNC_ORIGINS`
 * @property {readonly string[]} bundled third-party packages in the bundles
 * @property {ReadonlyMap<string, Uint8Array>} legal the repository's licence and notice
 * @property {readonly string[]} localPaths directories of this machine
 */

/**
 * @param {ReadonlyMap<string, Uint8Array>} files
 * @param {Expected} expected
 * @returns {string[]} what is wrong; empty if nothing is
 */
export function checkPackage(files, { version, syncOrigins, bundled, legal, localPaths }) {
  /** @type {string[]} */
  const problems = [];
  const names = [...files.keys()];
  for (const name of names) {
    if (!FIXED_FILES.includes(name) && !HASHED_FILES.some((pattern) => pattern.test(name))) {
      problems.push(`unexpected file ${name}`);
    }
  }
  for (const name of FIXED_FILES) if (!files.has(name)) problems.push(`missing file ${name}`);
  for (const pattern of HASHED_FILES) {
    const found = names.filter((name) => pattern.test(name)).length;
    if (found !== 1) problems.push(`missing or repeated file ${pattern.source}: ${found}`);
  }

  /** @param {string} name */
  const read = (name) => Buffer.from(files.get(name) ?? []).toString("utf8");
  for (const name of names.filter((name) => !name.endsWith(".png"))) {
    const content = read(name);
    for (const { problem, pattern } of FORBIDDEN) {
      if (pattern.test(content)) problems.push(`${name} ${problem}`);
    }
    if (localPaths.some((path) => content.includes(path))) {
      problems.push(`${name} contains a local path of this machine`);
    }
  }

  for (const [name, content] of legal) {
    const found = files.get(name);
    if (found !== undefined && !Buffer.from(found).equals(content)) {
      problems.push(`${name} differs from the repository's`);
    }
  }

  const notices = read(NOTICES_FILE).split("\n");
  for (const name of bundled) {
    if (!notices.some((line) => line.startsWith(`${name} `))) {
      problems.push(`third-party notices lack ${name}`);
    }
  }

  if (!files.has("manifest.json")) return problems;
  const manifest = JSON.parse(read("manifest.json"));
  /** @param {string} what @param {unknown} found @param {unknown} wanted */
  const same = (what, found, wanted) => {
    if (JSON.stringify(found) !== JSON.stringify(wanted)) {
      problems.push(`${what}: found ${JSON.stringify(found)}, expected ${JSON.stringify(wanted)}`);
    }
  };
  same("manifest keys", Object.keys(manifest).sort(), [...MANIFEST_KEYS].sort());
  same("manifest_version", manifest.manifest_version, 3);
  same("version", manifest.version, version);
  same("permissions", manifest.permissions, PERMISSIONS);
  same("optional_host_permissions", manifest.optional_host_permissions, [
    ...HOSTS,
    ...syncOrigins.map((origin) => `${origin}/*`),
  ]);
  same(
    "content security policy",
    manifest.content_security_policy?.extension_pages,
    contentSecurityPolicy(syncOrigins),
  );
  same("background", manifest.background, { service_worker: "background.js", type: "module" });
  same("popup", manifest.action?.default_popup, "popup.html");
  // Limits of the manifest format.
  if (!/^\d+(\.\d+){0,3}$/.test(manifest.version)) problems.push("version is not numeric");
  if (manifest.name.length > 75) problems.push("name is longer than 75 characters");
  if (manifest.description.length > 132) {
    problems.push("description is longer than 132 characters");
  }
  return problems;
}
