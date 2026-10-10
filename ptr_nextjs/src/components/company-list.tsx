"use client";

import { useEffect, useRef, useState } from "react";
import { usePanelPerformance } from "./use-panel-performance";
import { channelTitle, dateLabel, number, type Channel } from "@/lib/creator-api";
import { matchingApi, type Advertiser, type PplVideo, type SearchMatch } from "@/lib/matching-api";
import {
  ADVERTISER_SORTS,
  readAdvertiserParams,
  writeAdvertiserParams,
  type AdvertiserFilters,
} from "@/lib/advertiser-params";
import { latestPplVideo } from "@/lib/external-links";
import { EmptyState, InfoTip, Modal, Segmented, Select } from "./ui";
import { PplVideoCard } from "./ppl-video-card";
import {
  DiscoveryPagination,
  saveDiscoveryPosition,
  useDiscoveryPosition,
} from "./discovery-shared";
import { ContextPanel } from "./chat-detail-panel";
import { AdvertiserDetail, EvidenceThumbnail, delivery } from "./advertiser-detail";
import { ProposalForm } from "./proposal-form";
import { guardNavigation } from "./use-unsaved-changes";
import { LoadingCount } from "./loading-state";
import { AdvertiserPlaceholderRows } from "./advertiser-discovery-loading";

type Props = {
  channels: Channel[];
  channelsLoading?: boolean;
  channelError?: string;
  onRetryChannels?: () => void;
  selectedChannel?: string;
  csrf: string;
  onChanged: () => Promise<void>;
  onOpenThread: (id: string) => void;
  onConnectChannel: () => void;
  onConfigureChannel: (id: string) => void;
};

/** 검색했을 때 이 광고주가 나온 이유를 한 줄로 보인다. */
function matchLabel(match: SearchMatch) {
  switch (match.field) {
    case "name":
      return "기업명 일치";
    case "brand":
      return `브랜드 '${match.value}' 일치`;
    case "keyword":
      return `키워드 '${match.value}' 일치`;
    case "product":
      return `제품명 '${match.value}' 일치`;
    case "title":
      return "PPL 영상 제목 일치";
    default:
      return "소개 일치";
  }
}

/** 목록 한 줄이 "왜 지금 이 광고주인가"를 PPL 근거로 답한다. */
function pplSignal(company: Advertiser) {
  const latest = latestPplVideo(company.evidence);
  if (!company.ppl_videos && !latest) return null;
  return [
    company.ppl_videos ? `PPL ${number(company.ppl_videos)}편` : "PPL 확인",
    company.last_ppl_checked_on ? `최근 ${dateLabel(company.last_ppl_checked_on)} 확인` : "",
    latest?.product || "",
  ]
    .filter(Boolean)
    .join(" · ");
}

export function CompanyList({
  channels,
  channelsLoading = false,
  channelError,
  onRetryChannels,
  selectedChannel,
  csrf,
  onChanged,
  onOpenThread,
  onConnectChannel,
  onConfigureChannel,
}: Props) {
  const [filters, setFilters] = useState<AdvertiserFilters>(() =>
    readAdvertiserParams(
      new URLSearchParams(typeof window === "undefined" ? "" : window.location.search),
    ),
  );
  const [keyword, setKeyword] = useState(filters.keyword);
  const [companies, setCompanies] = useState<Advertiser[]>([]);
  const [total, setTotal] = useState(0);
  const [resultQuery, setResultQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [detailId, setDetailId] = useState(() =>
    typeof window === "undefined"
      ? ""
      : new URLSearchParams(window.location.search).get("advertiser") || "",
  );
  const [detail, setDetail] = useState<Advertiser | null>(null);
  const [detailError, setDetailError] = useState("");
  const [pitch, setPitch] = useState<{
    company: Advertiser;
    channelId: string;
    channelName: string;
  } | null>(null);
  const eligible = channels
    .filter((c) => c.status === "CONNECTED" && c.eligible_for_pitch)
    .map((c) => c.id);
  const [sender, setSender] = useState(() => {
    const requested =
      typeof window === "undefined"
        ? ""
        : new URLSearchParams(window.location.search).get("proposal_channel");
    return requested && eligible.includes(requested) ? requested : selectedChannel || "";
  });
  const [legacyNotice, setLegacyNotice] = useState(false);
  const sectionRef = useRef<HTMLElement>(null);
  const countRef = useRef<HTMLParagraphElement>(null);
  const openedFrom = useRef<HTMLElement | null>(null);
  const pageTurn = useRef(false);
  const activeChannel = eligible.includes(sender) ? sender : "";
  useEffect(() => {
    const requested = new URLSearchParams(window.location.search).get("proposal_channel");
    setSender(
      requested &&
        channels.some((channel) => channel.id === requested && channel.eligible_for_pitch)
        ? requested
        : selectedChannel || "",
    );
  }, [selectedChannel, channels]);
  useEffect(() => {
    const sync = () => {
      const next = readAdvertiserParams(new URLSearchParams(window.location.search));
      setFilters(next);
      setKeyword(next.keyword);
      setDetailId(new URLSearchParams(window.location.search).get("advertiser") || "");
      setPitch(null);
    };
    const initial = new URLSearchParams(window.location.search);
    const legacy = initial.get("opportunity") || "";
    setLegacyNotice(legacy.startsWith("campaign:") || initial.has("campaign"));
    if (legacy.startsWith("company:") && /^\d+$/.test(legacy.slice(8))) {
      void matchingApi<{ advertiser: Advertiser }>(`matching/companies/${legacy.slice(8)}/`)
        .then(({ advertiser }) => {
          const next = { ...filters, keyword: advertiser.name, hideContacted: false, page: 1 };
          setKeyword(advertiser.name);
          setFilters(next);
          const linked = new URL(window.location.href);
          writeAdvertiserParams(linked, next);
          linked.searchParams.set("advertiser", advertiser.id);
          window.history.replaceState(window.history.state, "", linked);
          setDetailId(advertiser.id);
        })
        .catch((e) => setError(e.message));
    }
    const url = new URL(window.location.href);
    writeAdvertiserParams(url, filters);
    window.history.replaceState(window.history.state, "", url);
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, []);
  const params = new URLSearchParams({
    keyword: filters.keyword,
    ordering: filters.sort,
    limit: "20",
    offset: String((filters.page - 1) * 20),
  });
  if (filters.hideContacted) params.set("hide_contacted", "1");
  if (activeChannel) params.set("channel_id", activeChannel);
  const query = params.toString();
  const currentResults = resultQuery === query;
  // 같은 검색어로 PPL 영상을 본다. 영상은 포투런이 확인한 시각의 최신순이다.
  const [videos, setVideos] = useState<PplVideo[]>([]);
  const [videoTotal, setVideoTotal] = useState(0);
  const [videoQuery, setVideoQuery] = useState("");
  const [videoError, setVideoError] = useState("");
  const videoParams = new URLSearchParams({
    q: filters.keyword,
    limit: "20",
    offset: String((filters.page - 1) * 20),
  }).toString();
  const videosReady = videoQuery === videoParams;
  useEffect(() => {
    if (!filters.videos) return;
    const controller = new AbortController();
    void matchingApi<{ videos: PplVideo[]; total: number }>(
      `matching/videos/?${videoParams}`,
      undefined,
      undefined,
      controller.signal,
    )
      .then((result) => {
        if (controller.signal.aborted) return;
        setVideos(result.videos);
        setVideoTotal(result.total);
        setVideoQuery(videoParams);
        setVideoError("");
      })
      .catch((e) => {
        if (!controller.signal.aborted) setVideoError(e.message);
      });
    return () => controller.abort();
  }, [filters.videos, videoParams, retry, csrf]);
  useEffect(() => {
    // PPL 영상 보기에서는 보이지 않는 광고주 목록을 다시 조회하지 않는다.
    if (filters.videos) return;
    const controller = new AbortController();
    setLoading(true);
    setError("");
    void matchingApi<{ advertisers: Advertiser[]; total: number }>(
      `matching/advertisers/?${query}`,
      undefined,
      undefined,
      controller.signal,
    )
      .then((r) => {
        if (!controller.signal.aborted) {
          setCompanies(r.advertisers);
          setTotal(r.total);
          setResultQuery(query);
        }
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
          if (pageTurn.current) {
            pageTurn.current = false;
            sectionRef.current?.scrollIntoView({ block: "start" });
            countRef.current?.focus({ preventScroll: true });
          }
        }
      });
    const clear = () => {
      controller.abort();
      setCompanies([]);
      setPitch(null);
      setDetailId("");
      setDetail(null);
      setResultQuery("");
      setLoading(false);
      setError("접근 권한을 확인한 뒤 다시 불러와 주세요.");
    };
    window.addEventListener("porturun:access-reset", clear);
    return () => {
      controller.abort();
      window.removeEventListener("porturun:access-reset", clear);
    };
  }, [query, retry, csrf, filters.videos]);
  useEffect(() => {
    setDetail(null);
    setDetailError("");
    if (!detailId) return;
    const controller = new AbortController();
    void matchingApi<{ advertiser: Advertiser }>(
      `matching/advertisers/${detailId}/`,
      undefined,
      undefined,
      controller.signal,
    )
      .then(({ advertiser }) => {
        if (!controller.signal.aborted) setDetail(advertiser);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setDetailError(e.message);
      });
    return () => controller.abort();
  }, [detailId, retry, csrf]);
  useDiscoveryPosition(loading);
  usePanelPerformance("influencer", "discovery", !loading && !error);
  function update(patch: Partial<AdvertiserFilters>, page = false) {
    const next = { ...filters, ...patch, page: page ? patch.page || 1 : 1 };
    const url = new URL(window.location.href);
    writeAdvertiserParams(url, next);
    url.searchParams.delete("advertiser");
    if (url.href !== window.location.href) window.history.pushState(window.history.state, "", url);
    setFilters(next);
    setDetailId("");
    pageTurn.current = page;
  }
  function showDetails(company: Pick<Advertiser, "id">, origin?: HTMLElement | null) {
    if (company.id === detailId) return;
    openedFrom.current = origin || null;
    saveDiscoveryPosition();
    const url = new URL(window.location.href);
    url.searchParams.set("advertiser", company.id);
    // 상세를 바꿔 볼 때는 히스토리를 쌓지 않는다. 목록에서 처음 열 때만 뒤로 가기로 닫는다.
    if (window.history.state?.advertiserDetails)
      window.history.replaceState(window.history.state, "", url);
    else window.history.pushState({ ...window.history.state, advertiserDetails: true }, "", url);
    setDetailId(company.id);
  }
  function closeDetails() {
    if (window.history.state?.advertiserDetails) {
      window.history.back();
      return;
    }
    const url = new URL(window.location.href);
    url.searchParams.delete("advertiser");
    window.history.replaceState(window.history.state, "", url);
    setDetailId("");
  }
  function propose(company: Advertiser) {
    const channel = channels.find((c) => c.id === activeChannel);
    if (channel) setPitch({ company, channelId: channel.id, channelName: channelTitle(channel) });
  }
  function act(company: Advertiser) {
    if (company.contact_thread) open(`${company.contact_thread.kind}:${company.contact_thread.id}`);
    else propose(company);
  }
  function goPage(page: number) {
    update({ page }, true);
  }
  function open(id: string) {
    saveDiscoveryPosition();
    onOpenThread(id);
    window.history.replaceState(
      { ...window.history.state, discoveryOrigin: true },
      "",
      window.location.href,
    );
  }
  const listed = companies.find((company) => company.id === detailId);
  const shown = detail
    ? { ...detail, contact_thread: detail.contact_thread ?? listed?.contact_thread ?? null }
    : null;
  // 광고주 목록을 쓰지 않는 PPL 영상 보기에서는 목록 로딩·오류로 상세 버튼을 막지 않는다.
  const listBusy = !filters.videos && (loading || !!error);
  const disabled = (company: Advertiser) =>
    listBusy || (!company.contact_thread && (!activeChannel || !company.eligible));
  // 홈의 "이 브랜드에 제안하기"로 들어오면 상세와 목록 상태를 확인한 뒤 바로 제안 작성을 연다.
  // 의도는 처음 연 광고주에게만 적용하고, 그 상세를 불러오지 못하면 버린다.
  const proposeIntent = useRef(
    typeof window !== "undefined" &&
      new URLSearchParams(window.location.search).get("propose") === "1"
      ? new URLSearchParams(window.location.search).get("advertiser") || ""
      : "",
  );
  useEffect(() => {
    const intended = proposeIntent.current;
    if (!intended) return;
    // 다른 광고주로 옮기거나 상세를 불러오지 못하면 의도를 버린다.
    const abandoned = detailId !== intended || !!detailError;
    const ready = shown?.id === intended && currentResults && !loading && !channelsLoading;
    if (!abandoned && !ready) return;
    proposeIntent.current = "";
    const url = new URL(window.location.href);
    url.searchParams.delete("propose");
    window.history.replaceState(window.history.state, "", url);
    if (abandoned || !shown) return;
    const target = shown;
    queueMicrotask(() => {
      if (!disabled(target)) act(target);
    });
  });
  return (
    <section
      className="creator-market discovery advertiser-discovery"
      aria-label="탐색"
      ref={sectionRef}
    >
      <div className="section-header advertiser-heading">
        <h2>광고주 탐색</h2>
        <p className="discovery-count" ref={countRef} tabIndex={-1}>
          <span className="sr-only">광고주 </span>
          {filters.videos ? (
            videosReady ? (
              `PPL 영상 ${number(videoTotal)}편`
            ) : videoError ? (
              "집계 불가"
            ) : (
              <LoadingCount />
            )
          ) : currentResults ? (
            `${number(total)}곳`
          ) : error ? (
            "집계 불가"
          ) : (
            <LoadingCount />
          )}
          {loading ? (
            <span className="sr-only" role="status">
              불러오는 중…
            </span>
          ) : null}
        </p>
      </div>
      <div className="discovery-panel-layout">
        <div className="discovery-panel-results">
          {legacyNotice ? (
            <p className="small-muted" role="status">
              캠페인 탐색이 광고주 탐색으로 변경되었습니다.
            </p>
          ) : null}
          <form
            className="discovery-toolbar"
            role="search"
            onSubmit={(e) => {
              e.preventDefault();
              update({ keyword });
            }}
          >
            <div className="market-keyword-search">
              <label className="filter-keyword">
                <span className="sr-only">기업 검색</span>
                <input
                  value={keyword}
                  maxLength={120}
                  onChange={(e) => setKeyword(e.target.value)}
                  placeholder="브랜드·제품·키워드 검색"
                />
              </label>
              <button className="button quiet" type="submit">
                검색
              </button>
            </div>
            <div className="advertiser-filters">
              <Segmented
                label="보기"
                value={filters.videos ? "videos" : "advertisers"}
                onChange={(value) => update({ videos: value === "videos" })}
                options={[
                  { value: "advertisers", label: "광고주" },
                  { value: "videos", label: "PPL 영상" },
                ]}
              />
              {filters.videos ? null : (
                <>
                  <Select
                    id="advertiser-sort"
                    label="정렬"
                    hideLabel
                    inlineLabel="정렬"
                    value={filters.sort}
                    onChange={(value) => update({ sort: value === "recent" ? "recent" : "ppl" })}
                    options={ADVERTISER_SORTS}
                  />
                  <div className="advertiser-contact-filter">
                    <label className="consent">
                      <input
                        className="check"
                        type="checkbox"
                        checked={filters.hideContacted}
                        onChange={(e) => update({ hideContacted: e.target.checked })}
                      />
                      <span>진행 중 제외</span>
                    </label>
                    <InfoTip label="진행 중 제외 안내">
                      내 계정의 모든 채널에서 문의·제안·협업이 진행 중인 기업을 숨깁니다.
                    </InfoTip>
                  </div>
                </>
              )}
              {eligible.length > 1 || (!activeChannel && eligible.length) ? (
                <Select
                  id="advertiser-channel"
                  label="제안 채널"
                  hideLabel
                  inlineLabel="제안 채널"
                  value={activeChannel}
                  placeholder="제안할 채널 선택"
                  onChange={(value) => guardNavigation(() => setSender(value))}
                  options={channels
                    .filter((c) => eligible.includes(c.id))
                    .map((c) => ({ value: c.id, label: channelTitle(c) }))}
                />
              ) : null}
            </div>
          </form>
          {filters.keyword || filters.hideContacted ? (
            <div className="discovery-applied" aria-label="적용한 검색 조건">
              {filters.keyword ? <span>“{filters.keyword}”</span> : null}
              {filters.hideContacted ? <span>진행 중 제외</span> : null}
              <button
                type="button"
                className="inline-action"
                onClick={() => {
                  setKeyword("");
                  update({ keyword: "", hideContacted: false });
                }}
              >
                초기화
              </button>
            </div>
          ) : null}
          <p className="advertiser-notice">
            포투런이 확인한 PPL이나 공식 자료로 공개한 기업이에요. 공개는 협업 의사나 모집을 뜻하지
            않아요.
          </p>
          {channelError ? (
            <p className="notice" role="alert">
              {channelError}
              <button type="button" className="inline-action" onClick={onRetryChannels}>
                채널 다시 불러오기
              </button>
            </p>
          ) : channelsLoading ? (
            <p className="small-muted" role="status">
              제안할 채널을 확인하고 있습니다…
            </p>
          ) : null}
          {!activeChannel && !channelsLoading && !channelError ? (
            <p className="setup-notice">
              {eligible.length ? (
                "현재 선택한 채널로는 제안할 수 없습니다. 제안할 채널을 직접 선택해 주세요."
              ) : channels.some((c) => c.status === "CONNECTED") ? (
                <button
                  className="inline-action"
                  onClick={() =>
                    onConfigureChannel(channels.find((c) => c.status === "CONNECTED")!.id)
                  }
                >
                  역제안할 채널의 협업 조건 등록
                </button>
              ) : (
                <button className="inline-action" onClick={onConnectChannel}>
                  YouTube 채널 연결
                </button>
              )}
            </p>
          ) : null}
          {error ? (
            <p className="notice" role="alert">
              {error}{" "}
              <button className="inline-action" onClick={() => setRetry((v) => v + 1)}>
                다시 불러오기
              </button>
            </p>
          ) : null}
          {filters.videos ? (
            <>
              {videoError ? (
                <p className="notice" role="alert">
                  {videoError}{" "}
                  <button className="inline-action" onClick={() => setRetry((v) => v + 1)}>
                    다시 불러오기
                  </button>
                </p>
              ) : null}
              <ul
                className="home-feed ppl-video-results"
                aria-label="PPL 영상 목록"
                aria-busy={!videoError && !videosReady}
              >
                {(videosReady ? videos : []).map((item) => (
                  <PplVideoCard
                    key={item.video_id || item.url}
                    item={item}
                    selectedAdvertiserId={detailId}
                    onSelect={(id, origin) => showDetails({ id }, origin)}
                  />
                ))}
              </ul>
              {videosReady && !videos.length ? (
                <EmptyState
                  title="포투런이 확인한 PPL 중에는 아직 없어요"
                  description="검색어를 줄이거나 다른 표현으로 찾아보세요."
                />
              ) : null}
              <DiscoveryPagination
                page={filters.page}
                total={videoTotal}
                ready={videosReady}
                loading={!videosReady && !videoError}
                onPage={goPage}
              />
            </>
          ) : (
            <>
              <div
                className="discovery-list"
                role="group"
                aria-label="광고주 목록"
                aria-busy={!error && (loading || !currentResults)}
              >
                {((loading && !companies.length) || !currentResults) && !error ? (
                  <AdvertiserPlaceholderRows />
                ) : null}
                {(currentResults ? companies : []).map((company) => {
                  const latest = latestPplVideo(company.evidence);
                  const signal = pplSignal(company);
                  const status = delivery(company);
                  const description = (company.description || company.products).trim();
                  return (
                    <article
                      key={company.id}
                      className="discovery-row company-row advertiser-row"
                      data-market-key={company.id}
                      data-selected={company.id === detailId || undefined}
                      onClick={(event) => {
                        // 행의 빈 곳을 눌러도 상세를 연다. 내부 버튼·링크는 각자의 동작을 따른다.
                        if ((event.target as HTMLElement).closest("a, button, input")) return;
                        showDetails(company, event.currentTarget.querySelector("button"));
                      }}
                    >
                      <div className="advertiser-info">
                        <button
                          type="button"
                          className="advertiser-name"
                          aria-expanded={company.id === detailId}
                          onClick={(event) => showDetails(company, event.currentTarget)}
                        >
                          {company.name}
                          <span className="sr-only"> 상세 보기</span>
                        </button>
                        {company.keywords?.length ? (
                          <ul className="keyword-chips" aria-label="홍보 대상 키워드">
                            {company.keywords.map((value) => (
                              <li key={value}>{value}</li>
                            ))}
                          </ul>
                        ) : null}
                        {signal ? (
                          <p className="advertiser-signal">{signal}</p>
                        ) : (
                          <p className="advertiser-signal advertiser-signal--quiet">
                            PPL 이력 확인 전 · 공식 자료로 공개
                          </p>
                        )}
                        {filters.keyword && company.match ? (
                          <p className="advertiser-match">{matchLabel(company.match)}</p>
                        ) : description ? (
                          <p className="advertiser-products" title={description}>
                            {description}
                          </p>
                        ) : null}
                      </div>
                      <div className="advertiser-media">
                        {latest ? <EvidenceThumbnail item={latest} /> : null}
                      </div>
                      <span className={`advertiser-status advertiser-status--${status.tone}`}>
                        {status.label}
                      </span>
                      <div className="discovery-actions">
                        <button
                          className="button quiet"
                          disabled={disabled(company)}
                          onClick={() => act(company)}
                        >
                          {company.contact_thread ? "대화 이어가기" : "제안하기"}
                        </button>
                      </div>
                    </article>
                  );
                })}
                {currentResults && !loading && !error && !companies.length ? (
                  <EmptyState
                    title="조건에 맞는 광고주가 없습니다"
                    actions={
                      <button
                        className="button quiet"
                        onClick={() => {
                          setKeyword("");
                          update({ keyword: "", hideContacted: false });
                        }}
                      >
                        검색 조건 초기화
                      </button>
                    }
                  />
                ) : null}
              </div>
              <DiscoveryPagination
                page={filters.page}
                total={total}
                ready={currentResults}
                loading={loading}
                onPage={goPage}
              />
            </>
          )}
        </div>
      </div>
      <ContextPanel
        title="광고주 상세"
        formKey="advertiser-detail"
        open={!!detailId && !pitch}
        onClose={closeDetails}
        returnFocus={openedFrom.current}
      >
        {!detailId ? (
          <div className="advertiser-panel-empty">
            <p>광고주를 고르면 확인된 PPL 이력과 전달 방식을 여기서 볼 수 있어요.</p>
          </div>
        ) : detailError ? (
          <p role="alert">
            {detailError}{" "}
            <button className="inline-action" onClick={() => setRetry((v) => v + 1)}>
              다시 불러오기
            </button>
          </p>
        ) : !shown ? (
          <p role="status">불러오는 중…</p>
        ) : (
          <AdvertiserDetail
            company={shown}
            disabled={disabled(shown)}
            onAct={() => act(shown)}
            onBack={closeDetails}
          />
        )}
      </ContextPanel>
      {pitch ? (
        <Modal
          title={`${pitch.company.name}에 역제안`}
          onClose={() => guardNavigation(() => setPitch(null))}
        >
          <ProposalForm
            key={`${pitch.company.id}:${pitch.channelId}`}
            side="creator"
            csrf={csrf}
            channelId={pitch.channelId}
            channelName={pitch.channelName}
            channelEligible={eligible.includes(pitch.channelId)}
            advertiserId={pitch.company.id}
            advertiserName={pitch.company.name}
            accountLinked={pitch.company.account_linked}
            deliveryAvailable={pitch.company.delivery_available}
            onChanged={onChanged}
            onOpenThread={(id) => {
              setPitch(null);
              open(id);
            }}
          />
        </Modal>
      ) : null}
    </section>
  );
}
