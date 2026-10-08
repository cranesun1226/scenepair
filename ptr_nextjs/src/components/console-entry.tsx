import type { BusinessSession } from "@/lib/matching-api";
import type { CreatorSession } from "@/lib/creator-api";
import { BusinessApp } from "@/products/advertiser/app";
import { CreatorApp } from "@/products/creator/app";

// 기본 콘솔은 첫 서버 응답부터 렌더링하고 무거운 본문만 각 앱에서 코드 분할한다.
export function BusinessConsole(props: {
  initialSession?: BusinessSession;
  initialTab?: string;
  notice?: string;
  mainHomeUrl: string;
}) {
  return <BusinessApp key={props.initialSession?.csrf_token || "session-pending"} {...props} />;
}

export function CreatorConsole(props: {
  initialSession?: CreatorSession;
  initialTab?: string;
  initialChannelTab?: string;
  notice?: string;
  mainHomeUrl: string;
  connecting?: boolean;
}) {
  return <CreatorApp key={props.initialSession?.csrf_token || "session-pending"} {...props} />;
}
