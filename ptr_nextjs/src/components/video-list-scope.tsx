import { timestamp } from "@/lib/creator-api";
import { Placeholder } from "./loading-state";

export function VideoListScope({
  collectedAt,
  loading = false,
}: {
  collectedAt?: string | null;
  loading?: boolean;
}) {
  return (
    <p className="small-muted video-list-scope">
      <span>최근 수집한 최대 50개 영상의 누적 통계</span>
      <span className="video-sync-time">
        {loading ? (
          <Placeholder className="skeleton-short" />
        ) : collectedAt ? (
          `${timestamp(collectedAt)} 갱신`
        ) : (
          "아직 수집되지 않음"
        )}
      </span>
    </p>
  );
}
