"use client";

import { useEffect, useRef, useState } from "react";
import { dateLabel, number, type Channel } from "@/lib/creator-api";
import { matchingApi, type Advertiser, type CreatorHomeData } from "@/lib/matching-api";
import type { RoomItem } from "@/lib/chat-summary";
import { AdvertiserDetail } from "./advertiser-detail";
import { ContextPanel } from "./chat-detail-panel";
import { DiscoveryAvatar } from "./discovery-shared";
import { PplVideoCard } from "./ppl-video-card";
import { InfoTip } from "./ui";
import { usePanelPerformance } from "./use-panel-performance";

type Props = {
  csrf: string;
  channels: Channel[];
  channelsReady: boolean;
  chats: RoomItem[];
  onOpenThread: (id: string) => void;
  onOpenAdvertiser: (id: string, propose: boolean) => void;
  onMarket: () => void;
  /** 검색어로 탐색을 연다. videos면 PPL 영상 결과를 먼저 보인다. */
  onSearch: (query: string, videos: boolean) => void;
  onConfigureChannel: (id: string) => void;
  onConnectChannel: () => void;
};

const STALE_HOURS = 36;

function updatedLabel(value: string) {
  return new Date(value).toLocaleString("ko-KR", {
    timeZone: "Asia/Seoul",
    month: "long",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

/** 답장·마감처럼 지금 해야 하는 협업만 최대 3개 보인다. */
function todoItems(chats: RoomItem[]) {
  return chats
    .filter((item) => item.section !== "history" && (item.mine || item.dDayUrgent || item.unread))
    .sort((a, b) => Number(b.dDayUrgent) - Number(a.dDayUrgent) || b.unread - a.unread)
    .slice(0, 3);
}

function readSelected() {
  return typeof window === "undefined"
    ? ""
    : new URLSearchParams(window.location.search).get("advertiser") || "";
}

export function CreatorHome({
  csrf,
  channels,
  channelsReady,
  chats,
  onOpenThread,
  onOpenAdvertiser,
  onMarket,
  onSearch,
  onConfigureChannel,
  onConnectChannel,
}: Props) {
  const [data, setData] = useState<CreatorHomeData | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [selected, setSelected] = useState(readSelected);
  const [query, setQuery] = useState("");
  const [queryHint, setQueryHint] = useState("");
  const searchInput = useRef<HTMLInputElement>(null);
  const [detail, setDetail] = useState<Advertiser | null>(null);
  const [detailError, setDetailError] = useState("");
  const [openedFrom, setOpenedFrom] = useState<HTMLElement | null>(null);
  const [stale, setStale] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    void matchingApi<CreatorHomeData>("matching/home/", undefined, undefined, controller.signal)
      .then((next) => {
        if (!controller.signal.aborted) {
          setData(next);
          setError("");
          // 응답을 받은 시점 기준으로 갱신 지연을 판단한다.
          setStale(
            !!next.updated_at &&
              Date.now() - new Date(next.updated_at).getTime() > STALE_HOURS * 60 * 60 * 1000,
          );
        }
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [csrf, retry]);
  useEffect(() => {
    const sync = () => {
      setDetail(null);
      setSelected(readSelected());
    };
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, []);
  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    void matchingApi<{ advertiser: Advertiser }>(
      `matching/advertisers/${selected}/`,
      undefined,
      undefined,
      controller.signal,
    )
      .then(({ advertiser }) => {
        if (!controller.signal.aborted) {
          setDetail(advertiser);
          setDetailError("");
        }
      })
      .catch((e) => {
        if (!controller.signal.aborted) setDetailError(e.message);
      });
    return () => controller.abort();
  }, [selected, csrf, retry]);
  usePanelPerformance("influencer", "home", !!data || !!error);

  function select(id: string, origin: HTMLElement) {
    if (id === selected) return;
    setOpenedFrom(origin);
    const url = new URL(window.location.href);
    url.searchParams.set("advertiser", id);
    if (window.history.state?.homeDetails)
      window.history.replaceState(window.history.state, "", url);
    else window.history.pushState({ ...window.history.state, homeDetails: true }, "", url);
    setDetail(null);
    setDetailError("");
    setSelected(id);
  }
  function close() {
    if (window.history.state?.homeDetails) {
      window.history.back();
      return;
    }
    const url = new URL(window.location.href);
    url.searchParams.delete("advertiser");
    window.history.replaceState(window.history.state, "", url);
    setSelected("");
  }

  const todo = todoItems(chats);
  const lastChecked =
    data?.feed.items.map((item) => item.checked_on).sort((x, y) => y.localeCompare(x))[0] || "";
  const connected = channels.filter((channel) => channel.status === "CONNECTED");
  const ready = connected.some((channel) => channel.eligible_for_pitch);
  return (
    <section className="creator-home" aria-label="홈">
      <header className="home-header">
        <h2>새로 확인된 PPL</h2>
        <p className="home-status" role="status">
          {!data ? (
            error ? (
              "집계를 불러오지 못했어요"
            ) : (
              "불러오는 중…"
            )
          ) : (
            <>
              {stale && data.updated_at ? (
                <span className="home-status-item">
                  갱신이 늦어지고 있어요 · 마지막 {updatedLabel(data.updated_at)}
                </span>
              ) : null}
              {lastChecked ? (
                <span className="home-status-item">마지막 확인 {dateLabel(lastChecked)}</span>
              ) : null}
              <span className="home-status-item">
                {data.feed.new_24h
                  ? `최근 24시간 새로 확인 ${number(data.feed.new_24h)}편`
                  : "최근 24시간 새로 확인된 PPL은 없어요"}
              </span>
            </>
          )}
          <InfoTip label="집계 기준">
            YouTube에서 유료 광고 표시가 있는 한국어 영상 중 포투런이 확인한 결과예요. 유튜브의 모든
            광고 영상은 아니에요.
            {data?.updated_at ? ` ${updatedLabel(data.updated_at)}에 집계를 갱신했어요.` : ""}
          </InfoTip>
        </p>
      </header>

      <form
        className="home-search"
        role="search"
        onSubmit={(event) => {
          event.preventDefault();
          if (query.trim()) {
            setQueryHint("");
            onSearch(query.trim(), false);
          } else {
            setQueryHint("검색어를 입력해 주세요");
            searchInput.current?.focus();
          }
        }}
      >
        <label className="filter-keyword">
          <span className="sr-only">브랜드·제품·키워드 검색</span>
          <input
            ref={searchInput}
            value={query}
            maxLength={120}
            aria-describedby={queryHint ? "home-search-hint" : undefined}
            onChange={(event) => {
              setQuery(event.target.value);
              setQueryHint("");
            }}
            placeholder="브랜드·제품·키워드 검색 (예: 선크림, 가계부 앱)"
          />
        </label>
        <button className="button quiet" type="submit">
          검색
        </button>
        {queryHint ? (
          <p className="home-search-hint" id="home-search-hint" role="status">
            {queryHint}
          </p>
        ) : null}
      </form>

      {todo.length ? (
        <section className="home-todo" aria-label="내 할 일">
          <h3>내 할 일</h3>
          <ul>
            {todo.map((item) => (
              <li key={item.id}>
                <button type="button" onClick={() => onOpenThread(item.id)}>
                  <span className="home-todo-dot" aria-hidden="true" />
                  <strong>{item.title}</strong>
                  <span>
                    {[item.mine ? "답장이 필요해요" : "", item.dDayLabel, item.stage]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {error ? (
        <p className="notice" role="alert">
          {error}{" "}
          <button className="inline-action" onClick={() => setRetry((value) => value + 1)}>
            다시 불러오기
          </button>
        </p>
      ) : null}

      <section className="home-section" aria-labelledby="home-feed-title">
        <div className="home-section-head">
          <h3 id="home-feed-title" className="sr-only">
            새로 확인된 PPL 목록
          </h3>
          <button type="button" className="inline-action" onClick={onMarket}>
            광고주 탐색
          </button>
        </div>
        {!data && !error ? (
          <div className="home-feed" aria-hidden="true">
            {Array.from({ length: 3 }, (_, index) => (
              <div className="home-card home-card--placeholder" key={index}>
                <span className="advertiser-thumb" />
                <span className="advertiser-placeholder advertiser-placeholder-name" />
                <span className="advertiser-placeholder advertiser-placeholder-description" />
              </div>
            ))}
          </div>
        ) : data && !data.feed.items.length ? (
          <p className="home-empty">
            아직 새로 확인한 PPL이 없어요. 탐색에서 PPL 이력이 있는 광고주를 둘러보세요.
          </p>
        ) : data ? (
          <ul className="home-feed">
            {data.feed.items.map((item) => (
              <PplVideoCard
                key={`${item.url}:${item.advertiser.id}`}
                item={item}
                selected={item.advertiser.id === selected}
                onSelect={select}
                proposeLabel="제안하기"
              />
            ))}
            <li className="home-card home-card--more">
              <button type="button" className="home-more" onClick={onMarket}>
                광고주 탐색에서 더 보기 <span aria-hidden="true">→</span>
              </button>
            </li>
          </ul>
        ) : null}
      </section>

      {data && data.keywords.items.length ? (
        <section className="home-section" aria-labelledby="home-keywords-title">
          <div className="home-section-head">
            <h3 id="home-keywords-title">이번 주 많이 나온 키워드</h3>
            <span>
              영상 {number(data.keywords.sample)}편 기준 · 영상 속 홍보 대상에서 자동으로 뽑았어요
            </span>
          </div>
          <ol className="home-keywords">
            {data.keywords.items.map((row) => (
              <li key={row.keyword}>
                <button type="button" onClick={() => onSearch(row.keyword, true)}>
                  <span className="home-keyword-name">{row.keyword}</span>
                  <span className="home-keyword-bar" aria-hidden="true">
                    <span
                      style={{
                        width: `${(row.videos / data.keywords.items[0].videos) * 100}%`,
                      }}
                    />
                  </span>
                  <span className="home-keyword-count">{number(row.videos)}편</span>
                </button>
              </li>
            ))}
          </ol>
        </section>
      ) : null}

      {data && (data.brands.length || data.new_brands.length) ? (
        <div className="home-columns">
          {data.brands.length ? (
            <section className="home-section" aria-labelledby="home-brands-title">
              <div className="home-section-head">
                <h3 id="home-brands-title">이번 주 PPL이 많은 브랜드</h3>
                <span>최근 {data.window_days}일</span>
              </div>
              <ol className="home-rank">
                {data.brands.map((row) => (
                  <li key={row.advertiser.id}>
                    <button
                      type="button"
                      data-selected={row.advertiser.id === selected || undefined}
                      onClick={(event) => select(row.advertiser.id, event.currentTarget)}
                    >
                      <DiscoveryAvatar
                        src={row.advertiser.logo_url}
                        name={row.advertiser.name}
                        company
                        variant="compact"
                      />
                      <span>
                        <strong>{row.advertiser.name}</strong>
                        <small>
                          {[
                            `${number(row.videos)}편`,
                            row.channels ? `채널 ${number(row.channels)}곳` : "",
                            row.last_checked_on ? `${dateLabel(row.last_checked_on)} 확인` : "",
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </small>
                      </span>
                    </button>
                  </li>
                ))}
              </ol>
            </section>
          ) : null}
          {data.new_brands.length ? (
            <section className="home-section" aria-labelledby="home-new-title">
              <div className="home-section-head">
                <h3 id="home-new-title">포투런에 새로 등장한 브랜드</h3>
                <span>최근 {data.window_days}일 첫 확인</span>
              </div>
              <ul className="home-rank">
                {data.new_brands.map((row) => (
                  <li key={row.advertiser.id}>
                    <button
                      type="button"
                      data-selected={row.advertiser.id === selected || undefined}
                      onClick={(event) => select(row.advertiser.id, event.currentTarget)}
                    >
                      <DiscoveryAvatar
                        src={row.advertiser.logo_url}
                        name={row.advertiser.name}
                        company
                        variant="compact"
                      />
                      <span>
                        <strong>{row.advertiser.name}</strong>
                        <small>{dateLabel(row.first_checked_on)} 첫 확인</small>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
        </div>
      ) : null}

      <ContextPanel
        title="광고주 상세"
        formKey="home-detail"
        open={!!selected}
        onClose={close}
        returnFocus={openedFrom}
      >
        {!selected ? (
          <div className="home-readiness">
            {!channelsReady ? (
              <p role="status">채널을 확인하고 있어요…</p>
            ) : ready ? (
              <p>브랜드를 고르면 PPL 이력과 전달 방식을 여기서 볼 수 있어요.</p>
            ) : connected.length ? (
              <>
                <p>협업 조건을 등록하면 광고주에게 직접 제안할 수 있어요.</p>
                <button
                  type="button"
                  className="button quiet"
                  onClick={() => onConfigureChannel(connected[0].id)}
                >
                  협업 조건 등록
                </button>
              </>
            ) : (
              <>
                <p>YouTube 채널을 연결하면 광고주에게 제안할 수 있어요.</p>
                <button type="button" className="button quiet" onClick={onConnectChannel}>
                  YouTube 채널 연결
                </button>
              </>
            )}
          </div>
        ) : detailError ? (
          <p role="alert">
            {detailError}{" "}
            <button className="inline-action" onClick={() => setRetry((value) => value + 1)}>
              다시 불러오기
            </button>
          </p>
        ) : !detail ? (
          <p role="status">불러오는 중…</p>
        ) : (
          <AdvertiserDetail
            company={detail}
            disabled={!detail.contact_thread && (!ready || !detail.eligible)}
            onAct={() =>
              detail.contact_thread
                ? onOpenThread(`${detail.contact_thread.kind}:${detail.contact_thread.id}`)
                : onOpenAdvertiser(detail.id, true)
            }
            onBack={close}
            backLabel="홈으로 돌아가기"
          />
        )}
      </ContextPanel>
    </section>
  );
}
