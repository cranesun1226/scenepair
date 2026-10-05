"use client";
import { useEffect, useState } from "react";
import { LoadingState, PlaceholderLines } from "./loading-state";
import { matchingApi } from "@/lib/matching-api";
import { legalContent } from "@/lib/legal";
export function DataSharing({ channelId, csrf }: { channelId: string; csrf: string }) {
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [expires, setExpires] = useState("");
  const [options, setOptions] = useState<{ id: string; name: string }[]>([]);
  const [recipients, setRecipients] = useState<string[]>([]);
  const [scopes, setScopes] = useState<string[]>([]);
  const [days, setDays] = useState(30);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setLoading(true);
    setError("");
    type Grant = {
      all_verified_businesses: boolean;
      recipient: string | null;
      scopes: string[];
      expires_at: string;
    };
    void Promise.all([
      matchingApi<{ recipients: { id: string; name: string }[] }>(
        "account/data-sharing-recipients/",
        undefined,
        undefined,
        controller.signal,
      ),
      matchingApi<{ grants: Grant[] }>(
        `account/data-sharing/${channelId}/`,
        undefined,
        undefined,
        controller.signal,
      ),
    ])
      .then(([result, current]) => {
        if (controller.signal.aborted) return;
        setLoaded(true);
        setOptions(result.recipients);
        setRecipients(current.grants.flatMap((g) => (g.recipient ? [g.recipient] : [])));
        setScopes([...new Set(current.grants.flatMap((g) => g.scopes))]);
        const end = current.grants[0]?.expires_at ?? "";
        setExpires(end);
        if (end) setDays(Math.max(1, Math.ceil((Date.parse(end) - Date.now()) / 86400000)));
      })
      .catch(() => {
        if (!controller.signal.aborted)
          setError("현재 제공 동의와 대상 목록을 불러오지 못했습니다.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [open, channelId, csrf, retry]);
  async function save(revoke: boolean) {
    setBusy(true);
    setStatus("");
    const doc = legalContent.documents.privacy;
    try {
      await matchingApi(
        `account/data-sharing/${channelId}/`,
        csrf,
        revoke
          ? { revoke: true }
          : { accepted: confirmed, version: doc.version, hash: doc.hash, recipients, scopes, days },
      );
      setStatus(
        revoke
          ? "비공개 분석 제공을 철회했습니다."
          : "선택한 대상·항목·기간의 제공 동의를 저장했습니다.",
      );
      setExpires(revoke ? "" : new Date(Date.now() + days * 86400000).toISOString());
      setConfirmed(false);
      if (revoke) {
        setRecipients([]);
        setScopes([]);
      }
    } catch (e) {
      setStatus((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <details className="data-sharing" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>비공개 분석 제공 대상·기간</summary>
      {open ? (
        <>
          <p className="small-muted">
            채널의 공개 협업 참여와 별도 선택입니다. 플랫폼 허용 범위를 확인한 후 선택한 검증
            광고주에게만 제공됩니다. 기존 제공 동의는 저장 시 교체됩니다.
          </p>
          <p className="small-muted">
            {loading
              ? "현재 제공 동의 확인 중…"
              : !loaded
                ? "제공 동의를 확인해 주세요."
                : expires
                  ? `현재 허용 종료: ${new Date(expires).toLocaleString("ko-KR")}`
                  : "현재 유효한 제공 동의가 없습니다."}
          </p>
          {error ? (
            <p role="alert">
              {error}{" "}
              <button className="inline-action" onClick={() => setRetry((v) => v + 1)}>
                다시 불러오기
              </button>
            </p>
          ) : null}
          <fieldset disabled={loading || busy || !loaded || !!error}>
            <legend>제공 항목</legend>
            {[
              ["summary", "28·90일 성과"],
              ["audience", "연령·성별 집계"],
              ["countries", "국가별 집계"],
              ["target_metrics", "타깃 CPV 비교"],
            ].map(([key, label]) => (
              <label key={key}>
                <input
                  type="checkbox"
                  className="check"
                  checked={scopes.includes(key)}
                  onChange={(e) =>
                    setScopes(e.target.checked ? [...scopes, key] : scopes.filter((s) => s !== key))
                  }
                />
                {label}
              </label>
            ))}
            <fieldset>
              <legend>제공 대상 · 최대 100곳</legend>
              {loading && !loaded ? (
                <LoadingState label="제공 대상을 불러오고 있습니다…">
                  <PlaceholderLines />
                </LoadingState>
              ) : !loaded ? null : options.length ? (
                options.map((r) => (
                  <label key={r.id}>
                    <input
                      type="checkbox"
                      className="check"
                      checked={recipients.includes(r.id)}
                      disabled={!recipients.includes(r.id) && recipients.length >= 100}
                      onChange={(e) =>
                        setRecipients(
                          e.target.checked
                            ? [...recipients, r.id]
                            : recipients.filter((id) => id !== r.id),
                        )
                      }
                    />
                    {r.name}
                  </label>
                ))
              ) : (
                <p>검증 완료된 광고주가 없습니다.</p>
              )}
            </fieldset>
            <label>
              허용 기간(일)
              <input
                type="number"
                min={1}
                max={365}
                value={days}
                onChange={(e) => setDays(Number(e.target.value))}
              />
            </label>
            <label>
              <input
                className="check"
                type="checkbox"
                checked={confirmed}
                onChange={(e) => setConfirmed(e.target.checked)}
              />{" "}
              선택한 수신 대상·항목·목적(광고 협업 검토)·기간의 제공에 동의합니다. 거부해도 무료
              기본 기능을 이용할 수 있습니다.
            </label>
          </fieldset>
          <div className="form-actions">
            <button
              className="button quiet"
              disabled={
                loading ||
                busy ||
                !loaded ||
                !!error ||
                !confirmed ||
                !scopes.length ||
                !recipients.length
              }
              onClick={() => void save(false)}
            >
              제공 동의 저장
            </button>
            <button
              className="button quiet"
              disabled={loading || busy || !loaded || !!error}
              onClick={() => void save(true)}
            >
              제공 동의 철회
            </button>
          </div>
          <p role="status">{status}</p>
          <a href="/privacy" target="_blank" rel="noreferrer">
            정보 제공·철회 안내
          </a>
        </>
      ) : null}
    </details>
  );
}
