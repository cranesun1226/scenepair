import { defineConfig } from "@playwright/test";
import { artifactDirectory } from "./e2e/artifacts";

export default defineConfig({
  testDir: "./e2e",
  outputDir: process.env.E2E_ARTIFACT_DIRECTORY || artifactDirectory,
  fullyParallel: false,
  workers: 1,
  timeout: 30_000,
  expect: { timeout: 10_000 },
  reporter: "list",
  use: {
    actionTimeout: 10_000,
    navigationTimeout: 30_000,
    headless: true,
    reducedMotion: "reduce",
    screenshot: "only-on-failure",
    trace: "off",
    video: "off",
  },
  projects: [
    {
      name: "desktop",
      testIgnore: /mobile(?:-console|-context-scroll)?\.spec\.ts/,
      use: { channel: "chrome", viewport: { width: 1440, height: 900 } },
    },
    {
      name: "mobile-390",
      use: {
        channel: "chrome",
        viewport: { width: 390, height: 844 },
        isMobile: true,
        hasTouch: true,
      },
    },
    {
      name: "firefox",
      use: { browserName: "firefox", viewport: { width: 1440, height: 900 } },
    },
    {
      name: "webkit",
      use: {
        browserName: "webkit",
        viewport: { width: 390, height: 844 },
        isMobile: true,
        hasTouch: true,
      },
    },
  ],
});
