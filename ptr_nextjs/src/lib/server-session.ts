import { cache } from "react";
import { headers } from "next/headers";

import type { CreatorSession } from "./creator-api";
import type { BusinessSession } from "./matching-api";
import {
  SESSION_HEADER,
  asBusinessSession,
  asCreatorSession,
  decodeSessionHeader,
  sessionHasUser,
} from "./session-transfer";

const readTransfer = cache(async (): Promise<unknown> =>
  decodeSessionHeader((await headers()).get(SESSION_HEADER)),
);

/** 미들웨어가 전달한 인플루언서 세션. 없거나 형태가 다르면 null이라 클라이언트 로딩 경로를 쓴다. */
export const getCreatorSession = cache(async (): Promise<CreatorSession | null> =>
  asCreatorSession(await readTransfer()),
);

/** 미들웨어가 전달한 광고주 세션. */
export const getBusinessSession = cache(async (): Promise<BusinessSession | null> =>
  asBusinessSession(await readTransfer()),
);

/** 레이아웃이 로그인 전용 분기를 SSR 단계에서 결정할 때 쓴다. */
export const hasSessionUser = cache(async (): Promise<boolean> =>
  sessionHasUser(await readTransfer()),
);
