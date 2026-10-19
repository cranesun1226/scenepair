"use client";

import { ContextPanel } from "./chat-detail-panel";
import { ConsolePageHeader } from "./console-page-header";
import { ChatIcon } from "./chat-icon";
import { Tabs } from "./ui";
import { LoadingState, PlaceholderLines } from "./loading-state";

export const REVIEW_DESCRIPTION = "영상의 수정할 부분을 확인하고 관리하세요.";
export const REVIEW_CONSENT =
  "문서·영상의 업로드 및 분석 권한을 보유하며, 음성과 추출 이미지·문서 내용이 OpenAI로 전송되어 분석되는 데 동의합니다. 포투런에 보관한 파일과 결과는 7일 후 삭제되며 직접 삭제할 수 있습니다. OpenAI에 전송한 데이터에는 OpenAI의 별도 보관 정책이 적용됩니다.";

export function ReviewUploadField({
  kind,
  name,
  onChange,
}: {
  kind: "guideline" | "video";
  name?: string;
  onChange?: (file: File | null) => void;
}) {
  const video = kind === "video";
  const title = video ? "검수할 영상" : "가이드라인";
  return (
    <label className={`review-upload${name ? " is-selected" : ""}`}>
      <span className="review-upload-icon">
        {name ? (
          <ChatIcon name="check" />
        ) : video ? (
          <svg
            width="24"
            height="24"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.6"
            aria-hidden="true"
          >
            <rect x="3" y="4" width="18" height="16" rx="3" />
            <path d="m10 8 6 4-6 4Z" />
          </svg>
        ) : (
          <ChatIcon name="file" />
        )}
      </span>
      <strong>{title}</strong>
      <span className="review-upload-meta">
        {video ? "MP4 · MOV · WebM / 200MB" : "PDF · DOCX · TXT · MD / 10MB"}
      </span>
      <span className="review-upload-choice">{name || "파일 선택"}</span>
      <input
        type="file"
        accept={video ? ".mp4,.mov,.webm" : ".pdf,.docx,.txt,.md"}
        aria-label={video ? "유료광고 영상" : "가이드라인 문서"}
        required
        onChange={(event) => onChange?.(event.target.files?.[0] || null)}
      />
    </label>
  );
}

export function ReviewOptions() {
  return (
    <details className="review-options">
      <summary>
        검수 설정 <span className="small-muted">이름 · 업종 · 음성 언어</span>
      </summary>
      <div className="review-options-fields">
        <label className="field">
          검수 이름
          <input name="title" maxLength={120} placeholder="영상 파일명으로 저장" />
        </label>
        <label className="field">
          광고 업종
          <select name="category" defaultValue="general">
            <option value="general">일반 제품·서비스</option>
            <option value="food">식품</option>
            <option value="health">건강기능식품</option>
            <option value="beauty">화장품·뷰티</option>
            <option value="medical">의료·의약품</option>
            <option value="finance">금융·투자</option>
            <option value="alcohol">주류</option>
          </select>
        </label>
        <label className="field">
          음성 언어
          <select name="transcription_language" defaultValue="ko">
            <option value="ko">한국어</option>
            <option value="en">영어</option>
            <option value="ja">일본어</option>
            <option value="zh">중국어</option>
            <option value="">자동 감지</option>
          </select>
          <span className="small-muted">음성이 없는 영상도 화면으로 검수할 수 있습니다.</span>
        </label>
      </div>
    </details>
  );
}

export function ReviewConsent({
  checked,
  onChange,
}: {
  checked?: boolean;
  onChange?: (checked: boolean) => void;
}) {
  return (
    <div className="review-consent-block">
      <label className="review-consent">
        <input
          type="checkbox"
          required
          checked={checked}
          onChange={(event) => onChange?.(event.target.checked)}
        />
        <span>업로드 권한이 있으며 OpenAI 분석에 동의합니다.</span>
      </label>
      <details className="review-data-notice">
        <summary>7일 후 자동 삭제 · 데이터 처리 안내</summary>
        <p>{REVIEW_CONSENT}</p>
      </details>
    </div>
  );
}

export function VideoReviewLoading({
  creating = false,
  detail = false,
}: {
  creating?: boolean;
  detail?: boolean;
}) {
  return (
    <>
      <LoadingState label="검수 정보를 불러오고 있습니다…">
        <div className="video-review-view">
          <ConsolePageHeader
            title="검수"
            description={REVIEW_DESCRIPTION}
            actions={
              <>
                <button className="button quiet context-panel-trigger" disabled>
                  검수 정보
                </button>
                {!creating ? (
                  <button className="button primary" disabled>
                    새 검수
                  </button>
                ) : null}
              </>
            }
          />
          {creating || detail ? (
            <div className="review-back-row">
              <button className="inline-action" disabled>
                <ChatIcon name="back" />
                검수 목록
              </button>
              {creating ? <span>새 검수</span> : null}
            </div>
          ) : (
            <Tabs
              label="검수 목록 보기"
              variant="pill"
              value="all"
              onChange={() => {}}
              items={[
                { key: "all", label: "전체" },
                { key: "active", label: "진행 중" },
                { key: "completed", label: "완료" },
              ]}
            />
          )}
          {creating ? (
            <section className="review-section review-upload-form">
              <fieldset disabled>
                <div className="review-upload-grid">
                  <ReviewUploadField kind="guideline" />
                  <ReviewUploadField kind="video" />
                </div>
                <ReviewOptions />
                <ReviewConsent checked={false} />
              </fieldset>
              <div className="review-actions">
                <button className="button primary" disabled>
                  검수 시작
                </button>
              </div>
            </section>
          ) : detail ? (
            <div className="review-result-body">
              <PlaceholderLines count={2} />
              <div className="review-shots">
                {[0, 1, 2].map((key) => (
                  <div className="review-detail-placeholder" key={key}>
                    <PlaceholderLines count={3} />
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <div className="review-list" aria-label="검수 목록 불러오는 중">
              {[0, 1, 2, 3].map((key) => (
                <div className="review-list-row review-list-placeholder" key={key}>
                  <span className="review-list-icon">
                    <ChatIcon name="file" />
                  </span>
                  <PlaceholderLines count={2} />
                </div>
              ))}
            </div>
          )}
        </div>
      </LoadingState>
      <ContextPanel title="검수 정보" open={false} onClose={() => {}} protectForm={false}>
        <LoadingState label="검수 내역을 불러오고 있습니다…">
          <PlaceholderLines count={3} />
        </LoadingState>
      </ContextPanel>
    </>
  );
}
