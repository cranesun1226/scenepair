import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTypescript from "eslint-config-next/typescript";
import prettier from "eslint-config-prettier/flat";

export default defineConfig([
  ...nextVitals,
  ...nextTypescript,
  prettier,
  {
    rules: {
      "react-hooks/exhaustive-deps": "error",
    },
  },
  {
    // These entry/recovery links intentionally reload server session and host routing.
    files: [
      "src/app/error.tsx",
      "src/components/app-shell.tsx",
      "src/products/creator/app.tsx",
      "src/components/creator-channel-list.tsx",
      "src/components/legal-document.tsx",
      "src/components/payment-return.tsx",
      "src/components/reset-password-form.tsx",
    ],
    rules: { "@next/next/no-html-link-for-pages": "off" },
  },
  {
    // Auth mutations require a fresh document, clearing protected client state.
    files: [
      "src/products/advertiser/app.tsx",
      "src/components/business-entry.tsx",
      "src/products/creator/app.tsx",
      "src/components/gate-account.tsx",
      "src/lib/creator-api.ts",
    ],
    rules: { "@next/next/no-location-assign-relative-destination": "off" },
  },
  {
    // Local blob previews and external thumbnails use direct images with fallback handling.
    files: [
      "src/components/business-logo-field.tsx",
      "src/components/advertiser-detail.tsx",
      "src/components/ppl-video-card.tsx",
      "src/components/creator-channel-videos.tsx",
      "src/components/identity-avatar.tsx",
    ],
    rules: { "@next/next/no-img-element": "off" },
  },
  globalIgnores([
    ".next/**",
    "apps/*/.next/**",
    "apps/*/next-env.d.ts",
    "out/**",
    "build/**",
    "next-env.d.ts",
    "playwright-report/**",
    "test-results/**",
  ]),
]);
