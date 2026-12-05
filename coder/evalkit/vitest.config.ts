import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    include: [".runs/**/*.test.ts", ".runs/**/*.test.tsx"],
    environment: "node", // React tests opt in with: // @vitest-environment jsdom
    testTimeout: 10000,
    teardownTimeout: 5000,
    reporters: ["dot"],
    // Run 23: the self-test batch sets SC_PROGRESS so the watchdog sees which files started / finished (src/tdd.py).
    setupFiles: process.env.SC_PROGRESS ? ["./progress-setup.ts"] : [],
    // Memory lockdown: one vitest = at most 4 forked workers by default (jsdom workers are the RAM hogs).
    pool: "forks",
    poolOptions: { forks: { minForks: 1, maxForks: Number(process.env.SC_VITEST_FORKS ?? 4), execArgv: ["--max-old-space-size=1024"] } },
  },
});
