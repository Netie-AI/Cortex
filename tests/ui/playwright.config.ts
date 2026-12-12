import { defineConfig, devices } from "@playwright/test";
import path from "node:path";

const repoRoot = path.resolve(__dirname, "../..");
const port = process.env.CREW_PORT || "18020";
const crewUrl = process.env.CREW_URL || `http://127.0.0.1:${port}/`;
const python = process.env.PYTHON || "python3";

export default defineConfig({
  testDir: ".",
  testMatch: "*.spec.ts",
  timeout: 45_000,
  fullyParallel: false,
  retries: 0,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: crewUrl,
    trace: "off",
  },
  projects: [
    {
      name: "desktop-1280",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1280, height: 800 },
      },
    },
    {
      name: "phone-390",
      use: {
        ...devices["Pixel 5"],
        hasTouch: true,
        viewport: { width: 390, height: 844 },
      },
    },
  ],
  webServer: process.env.CREW_URL
    ? undefined
    : {
        command: `${python} tests/ui/start_crew.py`,
        cwd: repoRoot,
        url: crewUrl,
        reuseExistingServer: false,
        timeout: 60_000,
        stdout: "pipe",
        stderr: "pipe",
      },
});
