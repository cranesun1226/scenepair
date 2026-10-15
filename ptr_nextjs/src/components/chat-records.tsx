"use client";

import { useEffect, useRef, useState, useImperativeHandle, type Ref } from "react";
import { matchingApi, type RoomFile, type RoomMessage } from "@/lib/matching-api";
import { ApiError, timestamp, resetProtectedState } from "@/lib/creator-api";
import { EmptyState, Tabs, TabPanel } from "./ui";
import { ExternalResourceLink } from "./external-resource-link";
import { ChatDetailPanel } from "./chat-detail-panel";
import { guardChatNavigation } from "./use-unsaved-changes";

export type RecordActions = { jump: (id: number) => void; close: () => void };
type Material = {
  file?: RoomFile;
  url?: string;
  label?: string;
  source: string;
  side: string;
  created_at: string;
  message_id: number | null;
  submission_id?: number | null;
};
const SIDES: Record<string, string> = {
  business: "광고주",
  creator: "인플루언서",
  operator: "포투런",
};

export function ChatRecords({
  thread,
  prefix,
  csrf,
  fileHref,
  onJump,
  onSubmission,
  actionRef,
  archive,
  onOpenChange,
}: {
  thread: string;
  prefix: string;
  csrf: string;
  fileHref: (id: string) => string;
  onJump: (messages: RoomMessage[], target: number, hasOlder: boolean) => void;
  onSubmission?: (id: number) => void;
  actionRef?: Ref<RecordActions>;
  archive?: { archived: boolean; canArchive: boolean; onChanged: (value: boolean) => void };
  onOpenChange?: (open: boolean) => void;
}) {
  const [mode, setMode] = useState<"" | "search" | "files" | "links">("");
  const [query, setQuery] = useState("");
  const [searched, setSearched] = useState(false);
  const [items, setItems] = useState<(RoomMessage | Material)[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  const origin = useRef<HTMLElement | null>(null);
  const mounted = useRef(true);
  const [denied, setDenied] = useState(false);
  const [archiveBusy, setArchiveBusy] = useState(false);
  const [archiveNotice, setArchiveNotice] = useState("");
  const archiveSending = useRef(false);
  useEffect(() => {
    onOpenChange?.(!!mode);
  }, [mode, onOpenChange]);
  async function changeArchive(value: boolean) {
    if (archiveSending.current) return;
    archiveSending.current = true;
    setArchiveBusy(true);
    setError("");
    const controller = new AbortController();
    request.current?.abort();
    request.current = controller;
    try {
      await matchingApi(
        prefix + "/chat-archive/",
        csrf,
        { thread, archived: value },
        controller.signal,
      );
      if (controller.signal.aborted || !mounted.current) return;
      archive?.onChanged(value);
      setArchiveNotice(value ? "보관함으로 이동했습니다." : "목록에 복원했습니다.");
      window.dispatchEvent(new CustomEvent("porturun:archive-changed"));
    } catch (error) {
      if (!controller.signal.aborted && mounted.current) fail(error);
    } finally {
      archiveSending.current = false;
      if (mounted.current) setArchiveBusy(false);
    }
  }
  const fail = (error: unknown) => {
    if (
      error instanceof ApiError &&
      ["NOT_FOUND", "LOGIN_REQUIRED", "VERIFICATION_REQUIRED", "ACCESS_DENIED"].includes(error.code)
    ) {
      setItems([]);
      setQuery("");
      setCursor(null);
      setMode("");
      setDenied(true);
      setArchiveNotice("");
      resetProtectedState(error.code);
    } else setError((error as Error).message);
  };
  useEffect(() => {
    mounted.current = true;
    const clear = () => {
      request.current?.abort();
      setItems([]);
      setQuery("");
      setMode("");
      setCursor(null);
      setDenied(true);
      setArchiveNotice("");
    };
    window.addEventListener("porturun:access-reset", clear);
    return () => {
      mounted.current = false;
      request.current?.abort();
      window.removeEventListener("porturun:access-reset", clear);
    };
  }, [thread, csrf]);
  async function jump(id: number) {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setBusy(true);
    setError("");
    try {
      const result = await matchingApi<{ items: RoomMessage[]; has_older: boolean }>(
        prefix + "/chat-records/",
        csrf,
        { thread, operation: "context", message_id: id },
        controller.signal,
      );
      if (controller.signal.aborted || !mounted.current) return;
      setMode("");
      setItems([]);
      onJump(result.items, id, result.has_older);
    } catch (error) {
      if (!controller.signal.aborted && mounted.current) fail(error);
    } finally {
      if (!controller.signal.aborted && mounted.current) setBusy(false);
    }
  }
  useImperativeHandle(actionRef, () => ({ jump: (id: number) => void jump(id), close }));
  async function load(nextMode: "search" | "files" | "links", nextCursor: string | null = null) {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setBusy(true);
    setError("");
    try {
      const result = await matchingApi<{
        items: (RoomMessage | Material)[];
        next_cursor: string | null;
      }>(
        prefix + "/chat-records/",
        csrf,
        {
          thread,
          operation: nextMode === "search" ? "search" : "materials",
          query: nextMode === "search" ? query : "",
          kind: nextMode,
          cursor: nextCursor,
        },
        controller.signal,
      );
      if (controller.signal.aborted || !mounted.current) return;
      setItems((previous) => (nextCursor ? [...previous, ...result.items] : result.items));
      setCursor(result.next_cursor);
      setSearched(true);
    } catch (error) {
      if (!controller.signal.aborted && mounted.current) fail(error);
    } finally {
      if (!controller.signal.aborted && mounted.current) setBusy(false);
    }
  }
  function open(next: "search" | "files") {
    origin.current = document.activeElement as HTMLElement;
    request.current?.abort();
    setMode(next);
    setItems([]);
    setCursor(null);
    setError("");
    setSearched(false);
    setBusy(false);
    if (next === "files") void load(next);
  }
  function close() {
    request.current?.abort();
    setMode("");
    setItems([]);
    setCursor(null);
    setBusy(false);
  }
  const results = (
    <>
      {error ? (
        <p role="alert">
          {error}{" "}
          <button className="inline-action" onClick={() => mode && void load(mode)}>
            다시 시도
          </button>
        </p>
      ) : null}
      {busy ? <p role="status">불러오는 중…</p> : null}
      {!busy && !error && searched && !items.length ? (
        <EmptyState
          compact
          title={
            mode === "search"
              ? "검색 결과가 없습니다"
              : mode === "files"
                ? "아직 첨부 파일이 없습니다"
                : "아직 공유한 링크가 없습니다"
          }
          description={
            mode === "search"
              ? "검색어를 짧게 입력하거나 다른 단어로 찾아보세요."
              : mode === "files"
                ? "대화에 첨부한 파일을 여기에서 모아 볼 수 있어요."
                : "대화와 제출물에 공유한 링크를 여기에서 모아 볼 수 있어요."
          }
        />
      ) : null}
      <ul className="chat-record-results">
        {items.map((item, index) => (
          <li key={index}>
            {"kind" in item ? (
              <>
                <small>
                  {SIDES[item.side]} · {timestamp(item.created_at)}
                </small>
                <p>{item.text}</p>
                <button className="button quiet" disabled={busy} onClick={() => void jump(item.id)}>
                  대화에서 보기
                </button>
              </>
            ) : (
              <>
                <small>
                  {SIDES[item.side]} · {timestamp(item.created_at)} ·{" "}
                  {item.source === "submission" ? "제출물" : "대화"}
                </small>
                {item.file ? (
                  <a className="room-file" href={fileHref(item.file.id)}>
                    {item.file.filename}
                  </a>
                ) : item.url ? (
                  <ExternalResourceLink url={item.url} label={item.label || "링크"} />
                ) : null}
                {item.message_id ? (
                  <button
                    className="button quiet"
                    disabled={busy}
                    onClick={() => void jump(item.message_id!)}
                  >
                    대화에서 보기
                  </button>
                ) : item.submission_id && onSubmission ? (
                  <button
                    className="button quiet"
                    onClick={() => {
                      close();
                      onSubmission(item.submission_id!);
                    }}
                  >
                    제출 기록 보기
                  </button>
                ) : null}
              </>
            )}
          </li>
        ))}
      </ul>
      {cursor ? (
        <button
          className="button quiet"
          disabled={busy}
          onClick={() => mode && void load(mode, cursor)}
        >
          {mode === "search"
            ? "검색 결과 더 보기"
            : mode === "files"
              ? "파일 더 보기"
              : "링크 더 보기"}
        </button>
      ) : null}
    </>
  );
  return (
    <div className="chat-record-tools ph-no-capture">
      <button
        className="button quiet"
        disabled={denied || archiveBusy}
        aria-pressed={mode === "search"}
        onClick={() => guardChatNavigation(() => open("search"))}
      >
        대화 검색
      </button>
      <button
        className="button quiet"
        disabled={denied || archiveBusy}
        aria-pressed={mode === "files" || mode === "links"}
        onClick={() => guardChatNavigation(() => open("files"))}
      >
        자료
      </button>
      {archive && (archive.canArchive || archive.archived) ? (
        <button
          className="button quiet"
          disabled={denied || archiveBusy}
          onClick={() => void changeArchive(!archive.archived)}
        >
          {archive.archived ? "목록에 복원" : "목록에서 보관"}
        </button>
      ) : null}
      {archiveNotice ? (
        <p role="status">
          {archiveNotice}{" "}
          {archive?.archived ? (
            <button
              className="inline-action"
              disabled={archiveBusy}
              onClick={() => void changeArchive(false)}
            >
              되돌리기
            </button>
          ) : null}
        </p>
      ) : null}
      {!mode && error ? <p role="alert">{error}</p> : null}
      {mode ? (
        <ChatDetailPanel
          title={mode === "search" ? "대화 검색" : "자료"}
          onClose={close}
          open
          autosave
          presentation="task"
          returnFocus={origin.current}
        >
          {mode === "search" ? (
            <form
              className="matching-form chat-record-search"
              onSubmit={(event) => {
                event.preventDefault();
                if (query.trim() && !busy) void load("search");
              }}
            >
              <label className="field">
                대화 검색
                <input
                  type="search"
                  data-dialog-initial-focus
                  maxLength={120}
                  placeholder="대화에서 찾을 단어를 입력하세요"
                  value={query}
                  onChange={(event) => {
                    request.current?.abort();
                    setBusy(false);
                    setQuery(event.target.value);
                    setItems([]);
                    setCursor(null);
                    setSearched(false);
                  }}
                />
              </label>
              <button className="button primary" disabled={busy || !query.trim()}>
                검색
              </button>
              <p className="small-muted">
                메시지 내용을 검색합니다. 협업 기록은 협업 정보에서 확인하세요.
              </p>
            </form>
          ) : (
            <Tabs
              label="자료 종류"
              items={[
                { key: "files", label: "첨부 파일" },
                { key: "links", label: "링크" },
              ]}
              value={mode}
              onChange={(kind) => {
                if (kind === mode || (kind !== "files" && kind !== "links")) return;
                setMode(kind);
                setItems([]);
                setCursor(null);
                setSearched(false);
                void load(kind);
              }}
            />
          )}
          {mode === "search" ? (
            results
          ) : (
            <TabPanel label="자료 종류" value={mode}>
              {results}
            </TabPanel>
          )}
        </ChatDetailPanel>
      ) : null}
    </div>
  );
}
