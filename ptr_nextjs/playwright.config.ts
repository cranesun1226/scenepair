import { defineConfig } from "@playwright/test";
import { artifactDirectory } from "./e2e/artifacts";

export default defineConfig({
  testDir: "./e2e",
  outputDir: process.env.E2E_ARTIFACT_DIRECTORY || artifactDirectory,
  fullyParallel: false,
  workers: 1,
  timeout: 90_000,
  expect: { timeout: 10_000 },
  reporter: "list",
  use: {
    headless: true,
    reducedMotion: "reduce",
    screenshot: "off",
    trace: "off",
    video: "off",
  },
  projects: [
    {
      name: "landing-firefox",
      testMatch: /creator-landing\.spec\.ts/,
      use: { browserName: "firefox" },
    },
    {
      name: "landing-webkit",
      testMatch: /creator-landing\.spec\.ts/,
      use: { browserName: "webkit" },
    },
    {
      name: "console-firefox",
      testMatch:
        /(console-polish|ui-refactor|advertiser-proposals|popover-layout|funnel-layout)\.spec\.ts/,
      use: { browserName: "firefox", viewport: { width: 1440, height: 900 } },
    },
    {
      name: "console-webkit",
      testMatch:
        /(console-polish|ui-refactor|advertiser-proposals|mobile-console|mobile-context-scroll|popover-layout|funnel-layout)\.spec\.ts/,
      use: {
        browserName: "webkit",
        viewport: { width: 390, height: 844 },
        isMobile: true,
        hasTouch: true,
      },
    },
    {
      name: "desktop",
      testIgnore: /mobile(?:-console|-context-scroll)?\.spec\.ts/,
      use: { channel: "chrome", viewport: { width: 1440, height: 900 } },
    },
    {
      name: "mobile-390",
      testMatch:
        /(mobile|mobile-console|mobile-context-scroll|creator-home|advertiser-proposals|proposal-actions|chat-experience|chat-stage-a|chat-stage-b|chat-visual|ui-refactor|popover-layout|performance)\.spec\.ts/,
      use: {
        channel: "chrome",
        viewport: { width: 390, height: 844 },
        isMobile: true,
        hasTouch: true,
      },
    },
    {
      name: "mobile-768",
      testMatch: /(mobile|advertiser-proposals)\.spec\.ts/,
      use: {
        channel: "chrome",
        viewport: { width: 768, height: 1024 },
        isMobile: true,
        hasTouch: true,
      },
    },
    {
      name: "chat-firefox",
      testMatch: /chat-experience\.spec\.ts/,
      use: { browserName: "firefox", viewport: { width: 1440, height: 900 } },
    },
    {
      name: "chat-webkit",
      testMatch: /chat-experience\.spec\.ts/,
      use: {
        browserName: "webkit",
        viewport: { width: 390, height: 844 },
        isMobile: true,
        hasTouch: true,
      },
    },
    {
      name: "discovery-firefox",
      testMatch: /discovery\.spec\.ts/,
      grep: /discovery fits/,
      use: { browserName: "firefox", viewport: { width: 1440, height: 1000 } },
    },
    {
      name: "discovery-webkit",
      testMatch: /discovery\.spec\.ts/,
      grep: /discovery fits/,
      use: {
        browserName: "webkit",
        viewport: { width: 390, height: 844 },
        isMobile: true,
        hasTouch: true,
      },
    },
  ],
});
