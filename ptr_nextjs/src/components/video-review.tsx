"use client";

import { useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from "react";
import { redirectHomeIfLoginRequired } from "@/lib/creator-api";
import {
  REVIEW_ACTIVE,
  REVIEW_CATEGORY_LABELS,
  REVIEW_ERRORS,
  REVIEW_STATE_LABELS,
  canRetryReview,
  openFollowup,
  reviewTime,
  validReviewRanges,
  type Review,
  type ReviewCollection,
  type ReviewFinding,
  type ReviewRange,
  type ReviewState,
} from "@/lib/video-review";
import { ContextPanel } from "./chat-detail-panel";
import { ConsolePageHeader } from "./console-page-header";
import { LoadingState, PlaceholderLines } from "./loading-state";
import { useUnsavedChanges, guardNavigation } from "./use-unsaved-changes";
import {
  VideoReviewLoading,
  ReviewUploadField,
  ReviewOptions,
  ReviewConsent,
  REVIEW_DESCRIPTION,
} from "./video-review-loading";
import { ChatIcon } from "./chat-icon";
import { ReviewClauses, StateBadge } from "./video-review-clauses";
import { ReviewAsk } from "./video-review-ask";
import { ReviewExport } from "./video-review-export";
import { ReviewRevision } from "./video-review-revision";
import { Badge, EmptyState, Segmented, Tabs, TabPanel } from "./ui";

async function request<T>(
  path: string,
  signal?: AbortSignal,
  csrf?: string,
  data?: unknown,
): Promise<T> {
  const response = await fetch(path, {
    method: csrf ? "POST" : "GET",
    cache: "no-store",
    credentials: "same-origin",
    signal,
    headers: csrf ? { "X-CSRFToken": csrf, "Content-Type": "application/json" } : undefined,
    body: csrf ? JSON.stringify(data) : undefined,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    redirectHomeIfLoginRequired(payload.error);
    throw new Error(payload.error || "REQUEST_FAILED");
  }
  return payload as T;
}

function subscribeSelection(callback: () => void) {
  window.addEventListener("popstate", callback);
  window.addEventListener("porturun:review-selection", callback);
  return () => {
    window.removeEventListener("popstate", callback);
    window.removeEventListener("porturun:review-selection", callback);
  };
}
function selectionSnapshot() {
  const value = new URL(window.location.href).searchParams.get("review");
  return value && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value)
    ? value
    : value === "new"
      ? "new"
      : null;
}
function serverSelection() {
  return null;
}
function message(error: unknown) {
  return error instanceof Error
    ? REVIEW_ERRORS[error.message] || "처리하지 못했습니다. 잠시 후 다시 시도해 주세요."
    : "처리하지 못했습니다.";
}
const State = StateBadge;
function JobStatus({ status, label }: { status: string; label: string }) {
  return (
    <Badge
      tone={
        status === "COMPLETED"
          ? "success"
          : status === "FAILED"
            ? "danger"
            : status === "AWAITING_SEGMENT"
              ? "warn"
              : "neutral"
      }
    >
      {label}
    </Badge>
  );
}
function ReviewSteps({ status }: { status: string }) {
  const stages = [
    { title: "파일·자막", keys: ["QUEUED", "PREPARING", "TRANSCRIBING"] },
    { title: "광고 구간 확인", keys: ["LOCATING", "AWAITING_SEGMENT"] },
    { title: "컷별 검수", keys: ["QUEUED_REVIEW", "EXTRACTING", "REVIEWING"] },
    { title: "결과 확인", keys: ["COMPLETED"] },
  ];
  const current = stages.findIndex((stage) => stage.keys.includes(status));
  return (
    <ol className="review-steps" aria-label="검수 단계">
      {stages.map((stage, i) => (
        <li
          key={stage.title}
          aria-current={current === i ? "step" : undefined}
          className={current > i ? "is-done" : ""}
        >
          <span>{current > i ? "✓" : i + 1}</span>
          {stage.title}
        </li>
      ))}
    </ol>
  );
}

function UploadForm({
  csrf,
  path,
  available,
  onCreated,
  onBusy,
}: {
  csrf: string;
  path: string;
  available: boolean;
  onCreated: (review: Review) => void;
  onBusy: (busy: boolean) => void;
}) {
  const [guideline, setGuideline] = useState<File | null>(null);
  const [video, setVideo] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState("");
  const key = useRef<string | null>(null);
  const xhr = useRef<XMLHttpRequest | null>(null);
  const guard = useUnsavedChanges(!!guideline || !!video, busy);
  useEffect(() => () => xhr.current?.abort(), []);
  function choose(file: File | null, kind: "guideline" | "video") {
    setError("");
    key.current = null;
    const supported = kind === "video" ? /\.(mp4|mov|webm)$/i : /\.(pdf|docx|txt|md)$/i;
    if (file && !supported.test(file.name)) {
      if (kind === "video") setVideo(null);
      else setGuideline(null);
      setError(REVIEW_ERRORS.UNSUPPORTED_FILE);
      return;
    }
    if (file && file.size > (kind === "video" ? 200 : 10) * 1024 * 1024) {
      if (kind === "video") setVideo(null);
      else setGuideline(null);
      setError(REVIEW_ERRORS.FILE_TOO_LARGE);
      return;
    }
    if (kind === "video") setVideo(file);
    else setGuideline(file);
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!guideline || !video || busy || !available) return;
    const body = new FormData(event.currentTarget);
    body.set("guideline", guideline);
    body.set("video", video);
    key.current ||= crypto.randomUUID();
    body.set("client_key", key.current);
    setBusy(true);
    onBusy(true);
    setError("");
    setProgress(0);
    try {
      const review = await new Promise<Review>((resolve, reject) => {
        const upload = new XMLHttpRequest();
        xhr.current = upload;
        upload.open("POST", path);
        upload.setRequestHeader("X-CSRFToken", csrf);
        // 200MB on a slow mobile uplink can exceed several minutes; progress shows stalls.
        upload.timeout = 20 * 60 * 1000;
        upload.upload.onprogress = (event) => {
          if (event.lengthComputable) setProgress(Math.round((event.loaded / event.total) * 100));
        };
        upload.onload = () => {
          try {
            const data = JSON.parse(upload.responseText);
            if (upload.status >= 200 && upload.status < 300 && data.review?.id)
              resolve(data.review);
            else {
              redirectHomeIfLoginRequired(data.error);
              reject(new Error(data.error));
            }
          } catch {
            reject(new Error("REQUEST_FAILED"));
          }
        };
        upload.onerror =
          upload.ontimeout =
          upload.onabort =
            () => reject(new Error("REQUEST_FAILED"));
        upload.send(body);
      });
      setGuideline(null);
      setVideo(null);
      onCreated(review);
    } catch (error) {
      setError(message(error));
    } finally {
      setBusy(false);
      onBusy(false);
    }
  }
  return (
    <>
      <form onSubmit={submit} className="review-section review-upload-form ph-no-capture">
        {!available ? (
          <p className="notice" role="status">
            검수 서비스를 준비 중입니다. 이전 검수 내역은 계속 확인할 수 있습니다.
          </p>
        ) : null}
        <fieldset disabled={busy || !available}>
          <div className="review-upload-grid">
            <ReviewUploadField
              kind="guideline"
              name={guideline?.name}
              onChange={(file) => choose(file, "guideline")}
            />
            <ReviewUploadField
              kind="video"
              name={video?.name}
              onChange={(file) => choose(file, "video")}
            />
          </div>
          <ReviewOptions />
          <ReviewConsent />
        </fieldset>
        {error ? (
          <p role="alert" className="notice">
            {error}
          </p>
        ) : null}
        {busy ? (
          <div role="status">
            <progress max={100} value={progress} aria-label="영상 업로드 진행률" />
            <p>{progress < 100 ? `업로드 중 ${progress}%` : "업로드를 마무리하고 있습니다…"}</p>
          </div>
        ) : null}
        <div className="review-actions">
          <button className="button primary" disabled={!available || !guideline || !video || busy}>
            {busy ? "업로드 중…" : "검수 시작"}
          </button>
        </div>
      </form>
      {guard.dialog}
    </>
  );
}

function SegmentForm({
  review,
  busy,
  onConfirm,
}: {
  review: Review;
  busy: boolean;
  onConfirm: (ranges: ReviewRange[]) => void;
}) {
  const [rows, setRows] = useState(() =>
    (review.segments.length
      ? review.segments
      : review.proposal.segments?.length
        ? review.proposal.segments
        : [{ start: 0, end: Math.min(review.duration || 0, 60) }]
    ).map((row) => ({ start: String(row.start), end: String(row.end) })),
  );
  const values = rows.map((row) => ({
    start: row.start.trim() ? Number(row.start) : NaN,
    end: row.end.trim() ? Number(row.end) : NaN,
  }));
  const valid = validReviewRanges(values, review.duration || 0);
  return (
    <section className="review-section">
      <h3>광고 구간 확인</h3>
      <p className="small-muted">시작과 끝을 확인한 뒤 검수를 진행하세요.</p>
      {review.proposal.reason ? (
        <details className="review-proposal">
          <summary>AI 제안 근거</summary>
          <p>{review.proposal.reason}</p>
        </details>
      ) : null}
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (valid) onConfirm(values);
        }}
      >
        <fieldset disabled={busy}>
          {rows.map((row, index) => (
            <div className="review-range" key={index}>
              <span>구간 {index + 1}</span>
              {(["start", "end"] as const).map((field) => (
                <label key={field}>
                  {field === "start" ? "시작(초)" : "종료(초)"}
                  <input
                    type="number"
                    min={0}
                    max={review.duration || 0}
                    step="any"
                    required
                    value={row[field]}
                    onChange={(event) =>
                      setRows((previous) =>
                        previous.map((item, i) =>
                          i === index ? { ...item, [field]: event.target.value } : item,
                        ),
                      )
                    }
                  />
                </label>
              ))}
              <button
                className="button quiet"
                type="button"
                disabled={rows.length === 1}
                onClick={() => setRows((previous) => previous.filter((_, i) => i !== index))}
              >
                삭제
              </button>
            </div>
          ))}
        </fieldset>
        <div className="review-actions">
          <button
            type="button"
            className="button quiet"
            disabled={busy || rows.length >= 6}
            onClick={() => setRows((previous) => [...previous, { start: "", end: "" }])}
          >
            구간 추가
          </button>
          <button className="button" disabled={busy || !valid}>
            {busy ? "저장 중…" : "이 구간으로 검수"}
          </button>
        </div>
        {!valid ? (
          <p className="small-muted">
            영상 범위 안에서 겹치지 않는 구간을 선택해 주세요. 합계 10분까지 가능합니다.
          </p>
        ) : null}
      </form>
    </section>
  );
}

export function VideoReviewWorkspace({
  side,
  csrf: initialCsrf,
  guest = false,
}: {
  side: "creator" | "business";
  csrf: string;
  guest?: boolean;
}) {
  const base = `/api/${side === "creator" ? "matching" : "business"}/video-reviews/`;
  const [guestCsrf, setCsrf] = useState("");
  const csrf = guest ? guestCsrf : initialCsrf;
  const [collection, setCollection] = useState<ReviewCollection | null>(null);
  const selected = useSyncExternalStore(subscribeSelection, selectionSnapshot, serverSelection);
  const [review, setReview] = useState<Review | null>(null);
  const [error, setError] = useState("");
  const [pollError, setPollError] = useState("");
  const [busy, setBusy] = useState(false);
  const [uploadBusy, setUploadBusy] = useState(false);
  const [accessReset, setAccessReset] = useState(false);
  const [panelOpen, setPanelOpen] = useState(false);
  const [panelOrigin, setPanelOrigin] = useState<HTMLElement | null>(null);
  const [remove, setRemove] = useState(false);
  const [version, setVersion] = useState(0);
  const [listFilter, setListFilter] = useState("all");
  const [view, setView] = useState("checklist");
  const [filter, setFilter] = useState("all");
  const [videoOpen, setVideoOpen] = useState(false);
  const [finding, setFinding] = useState<{
    title: string;
    state: ReviewState;
    evidence: string;
    suggestion: string;
    quote?: string;
    observed_evidence?: ReviewFinding["observed_evidence"];
  } | null>(null);
  const player = useRef<HTMLVideoElement>(null);
  const mutation = useRef<AbortController | null>(null);
  const readVersion = useRef(0);
  const reads = useRef(new Set<AbortController>());
  useEffect(() => {
    const reset = () => {
      for (const controller of reads.current) controller.abort();
      mutation.current?.abort();
      setCollection(null);
      setReview(null);
      setFinding(null);
      setAccessReset(true);
    };
    window.addEventListener("porturun:access-reset", reset);
    return () => window.removeEventListener("porturun:access-reset", reset);
  }, []);
  useEffect(() => () => mutation.current?.abort(), []);
  useEffect(() => {
    if (accessReset) return;
    const controller = new AbortController();
    reads.current.add(controller);
    const activeReads = reads.current;
    let timer: ReturnType<typeof setTimeout>;
    const load = async () => {
      try {
        const data = await request<ReviewCollection>(base, controller.signal);
        if (!controller.signal.aborted) {
          setCollection(data);
          if (guest && data.csrf_token) setCsrf(data.csrf_token);
          setError("");
        }
      } catch (error) {
        if (!controller.signal.aborted) setError(message(error));
      }
      if (!controller.signal.aborted) timer = setTimeout(() => void load(), 15000);
    };
    void load();
    return () => {
      controller.abort();
      activeReads.delete(controller);
      clearTimeout(timer);
    };
  }, [base, version, accessReset, guest]);
  useEffect(() => {
    if (!selected || selected === "new" || accessReset) return;
    const controller = new AbortController();
    reads.current.add(controller);
    const activeReads = reads.current;
    let timer: ReturnType<typeof setTimeout>;
    const load = async () => {
      const started = readVersion.current;
      try {
        const data = await request<{ review: Review }>(base + selected + "/", controller.signal);
        if (controller.signal.aborted) return;
        if (started === readVersion.current && !mutation.current) {
          setReview(data.review);
          setPollError("");
        }
        if (REVIEW_ACTIVE.has(data.review.status) || openFollowup(data.review))
          timer = setTimeout(() => void load(), 4000);
      } catch (error) {
        if (!controller.signal.aborted) {
          setPollError(message(error));
          timer = setTimeout(() => void load(), 15000);
        }
      }
    };
    void load();
    return () => {
      controller.abort();
      activeReads.delete(controller);
      clearTimeout(timer);
    };
  }, [base, selected, version, accessReset]);
  function select(id: string | null, created?: Review) {
    mutation.current?.abort();
    mutation.current = null;
    readVersion.current += 1;
    setBusy(false);
    setReview(created || null);
    setFinding(null);
    setRemove(false);
    setView("shots");
    setFilter("all");
    setVideoOpen(false);
    setError("");
    setPollError("");
    setPanelOpen(false);
    const url = new URL(window.location.href);
    if (id) url.searchParams.set("review", id);
    else url.searchParams.delete("review");
    window.history.replaceState(window.history.state, "", url);
    window.dispatchEvent(new Event("porturun:review-selection"));
  }
  function seek(time: number, focus = true) {
    if (player.current) {
      setVideoOpen(true);
      player.current.currentTime = time;
      if (focus) requestAnimationFrame(() => player.current?.focus({ preventScroll: true }));
    }
  }
  async function act(action: string, data = {}): Promise<boolean> {
    if (!review || busy) return false;
    const controller = new AbortController();
    mutation.current = controller;
    readVersion.current += 1;
    setBusy(true);
    setPollError("");
    try {
      const result = await request<{ review?: Review }>(
        base + review.id + "/",
        controller.signal,
        csrf,
        { action, ...data },
      );
      if (controller.signal.aborted) return false;
      if (action === "delete") select(null);
      else if (result.review) setReview(result.review);
      setVersion((value) => value + 1);
      return true;
    } catch (error) {
      if (!controller.signal.aborted) setPollError(message(error));
      return false;
    } finally {
      if (mutation.current === controller) {
        mutation.current = null;
        readVersion.current += 1;
        if (!controller.signal.aborted) setBusy(false);
      }
    }
  }
  function inspect(title: string, row: ReviewFinding, origin: HTMLElement) {
    setPanelOrigin(origin);
    setFinding({
      title,
      ...row,
      quote: review?.requirements.find((item) => item.id === row.requirement_id)?.quote,
    });
    setPanelOpen(true);
    seek(row.start, false);
  }
  const selectedReview = review?.id === selected ? review : null;
  const inProgress = !!selectedReview && REVIEW_ACTIVE.has(selectedReview.status);
  if (accessReset)
    return (
      <div className="notice" role="status">
        검수 자료에 접근할 권한을 다시 확인해 주세요.{" "}
        <button className="button quiet" onClick={() => window.location.reload()}>
          세션 다시 확인
        </button>
      </div>
    );
  if (!collection && !error)
    return (
      <VideoReviewLoading creating={selected === "new"} detail={!!selected && selected !== "new"} />
    );
  return (
    <div className="video-review-view ph-no-capture">
      <ConsolePageHeader
        title="검수"
        description={guest ? "이 브라우저에서 7일간 확인할 수 있어요." : REVIEW_DESCRIPTION}
        actions={
          <>
            <button
              className="button quiet context-panel-trigger"
              aria-expanded={panelOpen}
              onClick={(event) => {
                setFinding(null);
                setPanelOrigin(event.currentTarget);
                setPanelOpen(true);
              }}
            >
              검수 정보
            </button>
            {selected !== "new" ? (
              <button
                className="button primary"
                disabled={busy}
                onClick={() => guardNavigation(() => select("new"))}
              >
                새 검수
              </button>
            ) : null}
          </>
        }
      />
      {error ? (
        <p role="alert" className="notice">
          {error}
          <button className="button quiet" onClick={() => setVersion((value) => value + 1)}>
            다시 불러오기
          </button>
        </p>
      ) : null}
      {pollError ? (
        <p role="alert" className="notice">
          {pollError}
        </p>
      ) : null}
      {selected ? (
        <div className="review-back-row">
          <button
            className="inline-action"
            disabled={busy || uploadBusy}
            onClick={() => guardNavigation(() => select(null))}
          >
            <ChatIcon name="back" />
            검수 목록
          </button>
          {selected === "new" ? <span>새 검수</span> : null}
        </div>
      ) : null}
      {!selected ? (
        <>
          <Tabs
            label="검수 목록 보기"
            variant="pill"
            value={listFilter}
            onChange={setListFilter}
            items={[
              { key: "all", label: `전체 ${collection?.reviews.length || 0}` },
              {
                key: "active",
                label: `진행 중 ${collection?.reviews.filter((row) => !["COMPLETED", "FAILED"].includes(row.status)).length || 0}`,
              },
              {
                key: "completed",
                label: `완료 ${collection?.reviews.filter((row) => row.status === "COMPLETED").length || 0}`,
              },
            ]}
          />
          <TabPanel label="검수 목록 보기" value={listFilter}>
            <div className="review-list">
              {(collection?.reviews || [])
                .filter(
                  (row) =>
                    listFilter === "all" ||
                    (listFilter === "completed"
                      ? row.status === "COMPLETED"
                      : !["COMPLETED", "FAILED"].includes(row.status)),
                )
                .map((row) => (
                  <button className="review-list-row" key={row.id} onClick={() => select(row.id)}>
                    <span className="review-list-icon">
                      <ChatIcon name="file" />
                    </span>
                    <span className="review-list-name">
                      <strong>{row.title}</strong>
                      <span>
                        {new Date(row.created_at).toLocaleDateString("ko-KR", {
                          timeZone: "Asia/Seoul",
                        })}
                      </span>
                    </span>
                    <JobStatus status={row.status} label={row.status_label} />
                    <span aria-hidden="true">→</span>
                  </button>
                ))}
            </div>
            {!(collection?.reviews || []).some(
              (row) =>
                listFilter === "all" ||
                (listFilter === "completed"
                  ? row.status === "COMPLETED"
                  : !["COMPLETED", "FAILED"].includes(row.status)),
            ) ? (
              <EmptyState
                title={listFilter === "all" ? "첫 영상을 검수해 보세요" : "아직 검수 내역이 없어요"}
                description={
                  listFilter === "all" ? "가이드라인과 영상을 함께 올려 주세요." : undefined
                }
                actions={
                  listFilter === "all" ? (
                    <button className="button primary" onClick={() => select("new")}>
                      새 검수
                    </button>
                  ) : undefined
                }
              />
            ) : null}
          </TabPanel>
        </>
      ) : selected === "new" ? (
        <UploadForm
          csrf={csrf}
          path={base}
          available={!!collection?.available}
          onBusy={setUploadBusy}
          onCreated={(row) => {
            select(row.id, row);
            setVersion((value) => value + 1);
          }}
        />
      ) : !selectedReview ? (
        <LoadingState label="선택한 검수를 불러오고 있습니다…">
          <PlaceholderLines count={7} />
        </LoadingState>
      ) : (
        <>
          <section className="review-job-heading">
            <div>
              <h3>{selectedReview.title}</h3>
              <p className="small-muted">
                {selectedReview.video_name} ·{" "}
                {selectedReview.duration ? reviewTime(selectedReview.duration) : "영상 확인 중"}
              </p>
            </div>
            <span role="status">
              <JobStatus status={selectedReview.status} label={selectedReview.status_label} />
            </span>
          </section>
          {selectedReview.status !== "COMPLETED" ? (
            <ReviewSteps status={selectedReview.status} />
          ) : null}
          {selectedReview.parent_id || selectedReview.status === "COMPLETED" ? (
            <ReviewRevision
              review={selectedReview}
              path={base}
              csrf={csrf}
              available={!!collection?.available}
              onCreated={(row) => {
                select(row.id, row);
                setVersion((value) => value + 1);
              }}
              onOpen={(id) => select(id)}
            />
          ) : null}
          {selectedReview.duration ? (
            <section className="review-section review-player-section">
              {selectedReview.status === "COMPLETED" ? (
                <button
                  className="review-player-toggle"
                  aria-expanded={videoOpen}
                  onClick={() => {
                    if (videoOpen) player.current?.pause();
                    setVideoOpen(!videoOpen);
                  }}
                >
                  <span>원본 영상</span>
                  <span className="small-muted">{reviewTime(selectedReview.duration)}</span>
                  <span aria-hidden="true">{videoOpen ? "−" : "+"}</span>
                </button>
              ) : null}
              <div hidden={selectedReview.status === "COMPLETED" && !videoOpen}>
                <video
                  ref={player}
                  key={selectedReview.id}
                  src={selectedReview.video_url}
                  controls
                  preload="metadata"
                  aria-label="검수 원본 영상"
                >
                  <track
                    kind="captions"
                    src={selectedReview.video_url.replace("/video/", "/captions/")}
                    srcLang="ko"
                    label="AI 추출 자막"
                  />
                </video>
                {selectedReview.clip_urls.length ? (
                  <div className="review-actions">
                    {selectedReview.clip_urls.map((url, i) => (
                      <a
                        key={url}
                        className="button quiet"
                        href={url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        광고 클립 {i + 1}
                      </a>
                    ))}
                  </div>
                ) : null}
              </div>
            </section>
          ) : null}
          {inProgress ? (
            <section className="review-section">
              <p role="status">{selectedReview.status_label} 중…</p>
              <LoadingState label="분석을 진행하고 있습니다…">
                <PlaceholderLines count={2} />
              </LoadingState>
            </section>
          ) : null}
          {selectedReview.status === "FAILED" ? (
            <section className="review-section">
              <h3>검수를 마무리하지 못했습니다</h3>
              <p>
                {REVIEW_ERRORS[selectedReview.error_code] ||
                  "분석 결과를 충분히 확인하지 못했습니다. 저장된 단계부터 다시 시도해 주세요."}
              </p>
              <button
                className="button"
                disabled={busy || !canRetryReview(selectedReview) || !collection?.available}
                onClick={() => void act("retry")}
              >
                저장된 단계부터 재시도
              </button>
            </section>
          ) : null}
          {selectedReview.status === "AWAITING_SEGMENT" ||
          (selectedReview.status === "FAILED" && selectedReview.requirements.length > 0) ? (
            <SegmentForm
              key={selectedReview.id}
              review={selectedReview}
              busy={busy || !collection?.available}
              onConfirm={(segments) => void act("confirm_segments", { segments })}
            />
          ) : null}
          {selectedReview.transcript.length || selectedReview.status === "COMPLETED" ? (
            <>
              <Tabs
                label="검수 결과 보기"
                variant="pill"
                className="review-result-tabs"
                value={selectedReview.status === "COMPLETED" ? view : "transcript"}
                onChange={(key) => {
                  setView(key);
                  setFilter("all");
                }}
                items={(selectedReview.status === "COMPLETED"
                  ? [
                      ["checklist", "조항별"],
                      ["checks", "종합"],
                      ["shots", "컷별"],
                      ["transcript", "자막"],
                    ]
                  : [["transcript", "자막"]]
                ).map(([key, label]) => ({ key, label }))}
              />
              <TabPanel
                label="검수 결과 보기"
                value={selectedReview.status === "COMPLETED" ? view : "transcript"}
                className="review-result-body"
              >
                {selectedReview.status === "COMPLETED" && view === "checklist" ? (
                  <Segmented
                    label="판정"
                    value={filter}
                    onChange={setFilter}
                    options={[
                      { value: "all", label: "전체" },
                      ...(["issue", "uncertain", "met", "not_applicable"] as const).map(
                        (state) => ({
                          value: state,
                          label: `${REVIEW_STATE_LABELS[state]} ${(selectedReview.result.checklist || []).filter((row) => row.state === state).length}`,
                        }),
                      ),
                    ]}
                  />
                ) : null}
                {view === "transcript" || selectedReview.status !== "COMPLETED" ? (
                  <section className="review-section review-transcript" aria-label="전체 자막">
                    {!selectedReview.transcript.length ? (
                      <p className="small-muted">
                        인식된 음성 자막이 없습니다. 화면 검수 결과를 확인해 주세요.
                      </p>
                    ) : null}
                    {selectedReview.transcript.map((row, i) => (
                      <div key={i}>
                        <button
                          className="review-time"
                          onClick={() => seek(row.start)}
                          aria-label={`${reviewTime(row.start)}로 이동`}
                        >
                          {reviewTime(row.start)}
                        </button>
                        <p>{row.text}</p>
                      </div>
                    ))}
                  </section>
                ) : null}
                {selectedReview.status === "COMPLETED" && view === "checklist" ? (
                  <ReviewClauses
                    review={selectedReview}
                    rows={(selectedReview.result.checklist || []).filter(
                      (row) => filter === "all" || row.state === filter,
                    )}
                    selected={finding?.title}
                    onPlay={(time) => seek(time)}
                    onInspect={inspect}
                    reevaluation={{
                      remaining: selectedReview.followups?.reevaluations ?? 0,
                      waiting: busy || openFollowup(selectedReview),
                      submit: (id, reason) => act("reevaluate", { requirement_ids: [id], reason }),
                    }}
                  />
                ) : null}
                {selectedReview.status === "COMPLETED" && view === "checks" ? (
                  <div className="review-findings">
                    {(selectedReview.result.checks || [])
                      .sort((a, b) => {
                        const order = { issue: 0, uncertain: 1, met: 2, not_applicable: 3 };
                        return order[a.state] - order[b.state];
                      })
                      .map((row, i) => {
                        const title = row.category
                          ? REVIEW_CATEGORY_LABELS[row.category] || row.category
                          : selectedReview.requirements.find(
                              (item) => item.id === row.requirement_id,
                            )?.requirement || "가이드라인";
                        return (
                          <button
                            className="review-finding"
                            aria-pressed={finding?.title === title}
                            key={row.category || row.requirement_id || i}
                            onClick={(event) => inspect(title, row, event.currentTarget)}
                          >
                            <div>
                              <strong>{title}</strong>
                              <State state={row.state} />
                            </div>
                            <p>{row.evidence}</p>
                            <span className="review-time">
                              {reviewTime(row.start)}–{reviewTime(row.end)}
                              <span aria-hidden="true"> →</span>
                            </span>
                          </button>
                        );
                      })}
                  </div>
                ) : null}
                {selectedReview.status === "COMPLETED" &&
                view === "checklist" &&
                filter !== "all" &&
                !(selectedReview.result.checklist || []).some((row) => row.state === filter) ? (
                  <p className="review-empty" role="status">
                    해당 항목이 없습니다.
                  </p>
                ) : null}
                {selectedReview.status === "COMPLETED" && view === "shots" ? (
                  <div className="review-shots">
                    {selectedReview.frames.map((frame) => {
                      const shot = selectedReview.result.shots?.find(
                        (row) => row.frame_id === frame.id,
                      );
                      return (
                        <button
                          className="review-shot"
                          aria-pressed={
                            finding?.title ===
                            `${frame.scope === "ad" ? "광고 컷" : "앞뒤 맥락"} · ${reviewTime(frame.time)}`
                          }
                          key={frame.id}
                          onClick={(event) => {
                            setPanelOrigin(event.currentTarget);
                            seek(frame.time, false);
                            if (shot)
                              setFinding({
                                title: `${frame.scope === "ad" ? "광고 컷" : "앞뒤 맥락"} · ${reviewTime(frame.time)}`,
                                state: shot.state,
                                evidence: shot.observation,
                                suggestion: shot.suggestion,
                                observed_evidence: shot.alternatives?.map((item) => ({
                                  observation_id: `B${item.batch}`,
                                  evidence: item.observation,
                                  state: item.state,
                                })),
                              });
                            setPanelOpen(true);
                          }}
                        >
                          {/* Authenticated private images must bypass the public image cache. */}
                          {/* eslint-disable-next-line @next/next/no-img-element */}
                          <img
                            src={frame.url}
                            alt={`${frame.scope === "ad" ? "광고 컷" : "맥락 이미지"} ${reviewTime(frame.time)}`}
                            loading="lazy"
                          />
                          <div>
                            <span className="review-time">
                              {reviewTime(frame.time)} · {frame.scope === "ad" ? "광고 컷" : "맥락"}
                            </span>
                            {shot ? <State state={shot.state} /> : null}
                          </div>
                          <p>{shot?.observation}</p>
                        </button>
                      );
                    })}
                  </div>
                ) : null}
              </TabPanel>
            </>
          ) : null}
        </>
      )}
      <ContextPanel
        title={finding ? "피드백" : "검수 정보"}
        onClose={() => setPanelOpen(false)}
        open={panelOpen}
        returnFocus={panelOrigin}
        protectForm={false}
        busy={busy || uploadBusy}
      >
        {finding ? (
          <section className="review-rail-section">
            <State state={finding.state} />
            <h3>{finding.title}</h3>
            {finding.quote ? (
              <>
                <h4>가이드라인 원문</h4>
                <blockquote>{finding.quote}</blockquote>
              </>
            ) : null}
            <h4>확인 근거</h4>
            <p>{finding.evidence}</p>
            {finding.observed_evidence?.length ? (
              <details>
                <summary>확인된 관찰 · {finding.observed_evidence.length}개</summary>
                {finding.observed_evidence.map((item) => (
                  <p key={item.observation_id}>{item.evidence}</p>
                ))}
              </details>
            ) : null}
            {finding.state !== "not_applicable" ? (
              <>
                <h4>수정·확인 제안</h4>
                <p>{finding.suggestion || "원본을 확인한 뒤 담당자가 판단해 주세요."}</p>
              </>
            ) : null}
            <button className="button quiet" onClick={() => setFinding(null)}>
              검수 정보 보기
            </button>
          </section>
        ) : null}
        {!finding ? (
          <>
            {selectedReview ? (
              <>
                {selectedReview.status === "COMPLETED" ? (
                  <>
                    <ReviewAsk
                      review={selectedReview}
                      busy={busy || !collection?.available}
                      onAsk={(question) => act("ask", { question })}
                      onPlay={(time) => seek(time)}
                    />
                    <ReviewExport review={selectedReview} />
                  </>
                ) : null}
                <section className="review-rail-section review-info-section">
                  <h3>검수 자료</h3>
                  <a className="review-document-link" href={selectedReview.guideline_url}>
                    <ChatIcon name="file" />
                    <span>{selectedReview.guideline_name}</span>
                    <ChatIcon name="down" />
                  </a>
                </section>
                {selectedReview.result.summary ? (
                  <section className="review-rail-section review-info-section">
                    <details className="review-rail-details">
                      <summary>AI 요약</summary>
                      <p>{selectedReview.result.summary}</p>
                    </details>
                  </section>
                ) : null}
                {selectedReview.requirements.length ? (
                  <section className="review-rail-section review-info-section">
                    <details className="review-rail-details">
                      <summary>가이드라인 원문 · {selectedReview.requirements.length}개</summary>
                      <ol className="review-requirements">
                        {selectedReview.requirements.map((row) => (
                          <li key={row.id}>
                            <blockquote>{row.quote}</blockquote>
                          </li>
                        ))}
                      </ol>
                    </details>
                  </section>
                ) : null}
                <section className="review-rail-section review-info-section">
                  <details className="review-rail-details">
                    <summary>보관 및 삭제</summary>
                    <p className="small-muted">
                      {new Date(selectedReview.expires_at).toLocaleString("ko-KR", {
                        timeZone: "Asia/Seoul",
                        month: "long",
                        day: "numeric",
                      })}{" "}
                      자동 삭제
                    </p>
                    {!inProgress ? (
                      remove ? (
                        <div>
                          <p>파일과 검수 결과를 삭제할까요?</p>
                          <div className="review-actions">
                            <button
                              className="button danger"
                              disabled={busy}
                              onClick={() => void act("delete")}
                            >
                              삭제 확인
                            </button>
                            <button
                              className="button quiet"
                              disabled={busy}
                              onClick={() => setRemove(false)}
                            >
                              취소
                            </button>
                          </div>
                        </div>
                      ) : (
                        <button
                          className="button quiet"
                          disabled={busy}
                          onClick={() => setRemove(true)}
                        >
                          검수 삭제
                        </button>
                      )
                    ) : null}
                  </details>
                </section>
              </>
            ) : null}
            {!selectedReview ? (
              <section className="review-rail-section review-info-section">
                <h3>영상 검수</h3>
                <p className="small-muted">가이드라인과 영상을 함께 확인합니다.</p>
                <Badge>7일 후 자동 삭제</Badge>
              </section>
            ) : null}
            <section className="review-rail-section review-info-section">
              <details className="review-rail-details">
                <summary>검수 기준·이용 안내</summary>
                <p className="small-muted">AI 제안입니다. 게시 전 최종 확인해 주세요.</p>
                <ul className="review-limitations">
                  {(selectedReview?.result.limitations || collection?.limitations || []).map(
                    (text) => (
                      <li key={text}>{text}</li>
                    ),
                  )}
                </ul>
                {(selectedReview?.result.sources || collection?.sources || []).map((source) => (
                  <p key={source.id}>
                    <a href={source.url} target="_blank" rel="noreferrer">
                      {source.title}
                    </a>
                    <br />
                    <span className="small-muted">기준 확인 {source.checked_at}</span>
                  </p>
                ))}
              </details>
            </section>
          </>
        ) : null}
      </ContextPanel>
    </div>
  );
}
