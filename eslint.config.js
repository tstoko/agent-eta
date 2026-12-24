import js from "@eslint/js";
import tseslint from "typescript-eslint";

export default tseslint.config(
  {
    ignores: ["**/dist*/**", "**/test-results/**", "**/node_modules/**", "**/.venv/**", "**/.data/**", ".claude/**"],
  },
  js.configs.recommended,
  ...tseslint.configs.strict,
  {
    // Checked by the TypeScript compiler, which knows the globals of Node and browsers.
    files: ["apps/extension/**/*.{js,mjs}"],
    rules: { "no-undef": "off" },
  },
);
