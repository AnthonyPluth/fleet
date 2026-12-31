import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    coverage: {
      provider: "v8",
      include: ["src/**/*.ts"],
      exclude: ["src/**/*.test.ts", "src/main.ts"],
      reporter: ["text-summary", "lcovonly"],
      thresholds: { statements: 70, lines: 70, functions: 70, branches: 70 },
    },
  },
});
