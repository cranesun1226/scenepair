"use client";

import { ContextPanel } from "./chat-detail-panel";
import { FeeRangePicker } from "./fee-range";
import { LoadingState } from "./loading-state";

/** API 상태를 추측하지 않고, 로딩 중에도 탐색 조건의 위치를 유지한다. */
export function DiscoveryFilterLoading({ creator = false }: { creator?: boolean }) {
  return (
    <ContextPanel open={false} title="탐색 조건" onClose={() => {}} autosave>
      <LoadingState label="탐색 조건을 불러오고 있습니다…">
        <div className="discovery-filter-body" inert>
          {creator ? (
            <FeeRangePicker
              label="광고비"
              value={{ min: "", max: "" }}
              onChange={() => {}}
              disabled
              resetLabel="전체"
            />
          ) : null}
          <label className="consent">
            <input className="check" type="checkbox" disabled />
            <span>진행 중 제외</span>
          </label>
          {!creator ? <p className="small-muted">기업 검색 조건은 변경 즉시 적용됩니다.</p> : null}
          <button type="button" className="button quiet" disabled>
            검색 조건 초기화
          </button>
        </div>
      </LoadingState>
    </ContextPanel>
  );
}
