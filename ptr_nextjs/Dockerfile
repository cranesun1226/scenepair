FROM node:26-slim AS deps

WORKDIR /app
RUN npm install -g pnpm@10.29.3
RUN pnpm config set store-dir /pnpm/store
COPY package.json pnpm-lock.yaml ./
# pnpm 잠금 설치에서 보안 패치도 반드시 적용한다.
COPY patches ./patches
RUN --mount=type=cache,id=porturun-pnpm-store,target=/pnpm/store,sharing=locked pnpm install --frozen-lockfile

FROM deps AS development

ARG NEXT_PUBLIC_SITE_URL=http://localhost:3000
ENV NEXT_PUBLIC_SITE_URL=$NEXT_PUBLIC_SITE_URL
COPY . .
ENV NEXT_TELEMETRY_DISABLED=1
EXPOSE 3000
CMD ["pnpm", "dev"]

# Production compilation depends on shipped source, not browser/unit tests.
FROM deps AS builder

ARG NEXT_PUBLIC_SITE_URL=http://localhost:3000
ENV NEXT_PUBLIC_SITE_URL=$NEXT_PUBLIC_SITE_URL NEXT_TELEMETRY_DISABLED=1
COPY next.config.ts tsconfig.json ./
COPY src ./src
COPY apps ./apps
COPY public ./public
COPY scripts/check-preload-manifest.mjs scripts/check-auth-contract.mjs scripts/product-app.mjs scripts/prepare-runtime.mjs ./scripts/

# 같은 도구·보안 잠금을 사용하되 각 제품은 독립된 앱 산출물을 만든다.
ARG WEB_PRODUCT=compat

ARG API_ORIGIN=http://django:8000
ENV API_ORIGIN=$API_ORIGIN
# 정적 프리렌더가 로컬 주소를 굽지 않도록 공개 진입점도 빌드 시점에 주입한다.
ARG PUBLIC_SITE_URL=http://localhost:3000
ARG INFLUENCER_SITE_URL=http://localhost:3000
ARG ADVERTISER_SITE_URL=http://localhost:3200
ENV PUBLIC_SITE_URL=$PUBLIC_SITE_URL INFLUENCER_SITE_URL=$INFLUENCER_SITE_URL ADVERTISER_SITE_URL=$ADVERTISER_SITE_URL
ARG NEXT_PUBLIC_SENTRY_DSN=""
ARG NEXT_PUBLIC_SENTRY_ENVIRONMENT=""
ARG NEXT_PUBLIC_SENTRY_RELEASE=""
ARG NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE=""
ARG NEXT_PUBLIC_POSTHOG_KEY=""
ARG NEXT_PUBLIC_POSTHOG_UI_HOST=""
ARG POSTHOG_HOST=""
ARG SENTRY_ORG=""
ARG SENTRY_PROJECT=""
ENV NEXT_PUBLIC_SENTRY_DSN=$NEXT_PUBLIC_SENTRY_DSN \
    NEXT_PUBLIC_SENTRY_ENVIRONMENT=$NEXT_PUBLIC_SENTRY_ENVIRONMENT \
    NEXT_PUBLIC_SENTRY_RELEASE=$NEXT_PUBLIC_SENTRY_RELEASE \
    NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE=$NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE \
    NEXT_PUBLIC_POSTHOG_KEY=$NEXT_PUBLIC_POSTHOG_KEY \
    NEXT_PUBLIC_POSTHOG_UI_HOST=$NEXT_PUBLIC_POSTHOG_UI_HOST \
    POSTHOG_HOST=$POSTHOG_HOST \
    SENTRY_ORG=$SENTRY_ORG \
    SENTRY_PROJECT=$SENTRY_PROJECT
# 업로드 토큰은 빌드 명령에만 전달하고 이미지 환경·레이어 메타데이터에는 저장하지 않는다.
RUN --mount=type=cache,id=porturun-next-build,target=/app/.next/cache,sharing=locked \
    --mount=type=secret,id=sentry_auth_token \
    if [ -s /run/secrets/sentry_auth_token ]; then \
      export SENTRY_AUTH_TOKEN="$(cat /run/secrets/sentry_auth_token)"; \
    fi; \
    pnpm build:product "$WEB_PRODUCT" && node scripts/prepare-runtime.mjs "$WEB_PRODUCT"

FROM node:26-slim AS runner

WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
COPY --from=builder --chown=node:node /app/runtime ./
COPY --from=builder --chown=node:node /app/src/lib/auth-config.ts ./src/lib/auth-config.ts
COPY --from=builder --chown=node:node /app/scripts/check-auth-contract.mjs ./scripts/check-auth-contract.mjs
USER node
EXPOSE 3000
CMD ["node", "server.js"]
