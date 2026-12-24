// @ts-check
/**
 * Licence texts of the third-party npm packages inside a built bundle. Minifying removes the
 * comments, and the MIT licence requires that the notice travels with every copy.
 */
import { copyFile, readFile, readdir } from "node:fs/promises";
import { join } from "node:path";

export const NOTICES_FILE = "THIRD_PARTY_NOTICES.txt";

/**
 * The npm package a module of a bundle comes from, or `null` for the project's own code.
 * @param {string} moduleId a path, or a virtual module of the bundler
 */
export function packageOf(moduleId) {
  if (moduleId.startsWith("\0rolldown/")) return "rolldown";
  if (moduleId.startsWith("\0vite/")) return "vite";
  const parts = moduleId.replaceAll("\\", "/").split("/node_modules/");
  const inside = parts.length > 1 ? (parts.at(-1) ?? "") : "";
  if (inside === "") return null;
  const [first = "", second = ""] = inside.split("/");
  return first.startsWith("@") ? `${first}/${second}` : first;
}

/**
 * @param {Iterable<string>} names package names
 * @param {string} root directory with the `node_modules` of the workspace
 */
export async function noticesFor(names, root) {
  const sections = [];
  for (const name of [...new Set(names)].sort()) {
    const directory = join(root, "node_modules", name);
    const manifest = JSON.parse(await readFile(join(directory, "package.json"), "utf8"));
    const licenceFiles = (await readdir(directory))
      .filter((file) => /^(licen[cs]e|notice|copying)/i.test(file))
      .sort();
    if (licenceFiles.length === 0) throw new Error(`${name} has no licence file to include`);
    const texts = await Promise.all(licenceFiles.map((file) => readFile(join(directory, file), "utf8")));
    sections.push(
      `${name} ${manifest.version} (${manifest.license})\n\n${texts.map((t) => t.trim()).join("\n\n")}`,
    );
  }
  const rule = `\n\n${"-".repeat(80)}\n\n`;
  return `This program includes the following third-party software.${rule}${sections.join(rule)}\n`;
}

/** The project's own licence and notice, which go wherever its built code goes. */
export const LEGAL_FILES = ["LICENSE", "NOTICE"];

/**
 * @param {string} repository root of the repository
 * @param {string} directory where the built files are
 */
export async function copyLegalFiles(repository, directory) {
  for (const name of LEGAL_FILES) await copyFile(join(repository, name), join(directory, name));
}
