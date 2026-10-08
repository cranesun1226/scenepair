import type { BusinessSession } from "@/lib/matching-api";
import type { CreatorSession } from "@/lib/creator-api";

// 기본 콘솔은 첫 서버 응답부터 렌더링하고 무거운 본문만 각 앱에서 코드 분할한다.
export async function BusinessConsole(props: {
  initialSession?: BusinessSession;
  initialTab?: string;
  notice?: string;
  mainHomeUrl: string;
}) {
  const { BusinessApp } = await import("./business-app");
  return <BusinessApp key={props.initialSession?.csrf_token || "session-pending"} {...props} />;
}

export async function CreatorConsole(props: {
  initialSession?: CreatorSession;
  initialTab?: string;
  initialChannelTab?: string;
  notice?: string;
  mainHomeUrl: string;
  connecting?: boolean;
}) {
  const { CreatorApp } = await import("./creator-app");
  return <CreatorApp key={props.initialSession?.csrf_token || "session-pending"} {...props} />;
}
