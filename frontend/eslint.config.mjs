import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

export default defineConfig([
  ...nextVitals,
  ...nextTs,
  {
    rules: {
      // The existing pages reset local state in effects when the incident or the
      // artifact list changes. The rule targets the React Compiler, which this app
      // does not use. Keep it visible as a warning until those effects are refactored.
      "react-hooks/set-state-in-effect": "warn",
    },
  },
  globalIgnores([".next/**", "out/**", "build/**", "test-results/**", "playwright-report/**", "next-env.d.ts"]),
]);
