import { defineConfig } from "vitest/config";
export default defineConfig({
  test: {
    include: ["src/**/*.test.ts", "src/**/*.test.tsx"],
    environment: "jsdom",
    globals: true,
    setupFiles: ["./setup.ts"],
    testTimeout: 5000,
    pool: "forks",
    poolOptions: { forks: { singleFork: true, execArgv: ["--max-old-space-size=1024"] } },
    reporters: ["default"],
    dangerouslyIgnoreUnhandledErrors: false,
  },
});
