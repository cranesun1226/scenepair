"use client";

import { ConsolePageHeader } from "./console-page-header";
import { useBetaPreview } from "./beta-context";

import { useEffect, useRef, useState } from "react";
import { useDiscoveryData } from "./use-discovery-data";
import { prefetchDiscovery } from "@/lib/discovery-data";
import { usePanelPerformance } from "./use-panel-performance";
import { channelTitle, dateLabel, number, type Channel } from "@/lib/creator-api";
import { matchingApi, type Advertiser, type SearchMatch } from "@/lib/matching-api";
import {
  ADVERTISER_SORTS,
  advertiserPageSize,
  readAdvertiserParams,
  writeAdvertiserParams,
  type AdvertiserFilters,
} from "@/lib/advertiser-params";
import { EmptyState, Modal, Select } from "./ui";
import {
  DiscoveryPagination,
  saveDiscoveryPosition,
  useDiscoveryPosition,
} from "./discovery-shared";
import { ContextPanel } from "./chat-detail-panel";
import { AdvertiserDetail } from "./advertiser-detail";
import { ProposalForm } from "./proposal-form";
import { guardNavigation } from "./use-unsaved-changes";
import { LoadingCount } from "./loading-state";
import { useDiscoverySummary } from "./discovery-summary-provider";
import {
  AdvertiserPlaceholderRows,
  AdvertiserOverviewPlaceholders,
} from "./advertiser-discovery-loading";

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
  const beta = useBetaPreview();
  const [filters, setFilters] = useState<AdvertiserFilters>(() =>
    readAdvertiserParams(
      new URLSearchParams(typeof window === "undefined" ? "" : window.location.search),
    ),
  );
  const [keyword, setKeyword] = useState(filters.keyword);
  const [legacyError, setLegacyError] = useState("");
  const [retry, setRetry] = useState(0);
  const [detailId, setDetailId] = useState(() =>
    typeof window === "undefined"
      ? ""
      : new URLSearchParams(window.location.search).get("advertiser") || "",
  );
  const [pitch, setPitch] = useState<{
    company: Advertiser;
    channelId: string;
    channelName: string;
  } | null>(null);
  const eligible = channels
    .filter((c) => c.status === "CONNECTED" && c.eligible_for_pitch)
    .map((c) => c.id);
  const [senderChoice, setSenderChoice] = useState<{ selectedChannel?: string; id: string } | null>(
    null,
  );
  const requestedSender =
    typeof window === "undefined"
      ? ""
      : new URLSearchParams(window.location.search).get("proposal_channel");
  const preferredSender =
    requestedSender && eligible.includes(requestedSender) ? requestedSender : selectedChannel || "";
  const sender =
    senderChoice && senderChoice.selectedChannel === selectedChannel
      ? senderChoice.id
      : preferredSender;
  const [legacyNotice, setLegacyNotice] = useState(false);
  const sectionRef = useRef<HTMLElement>(null);
  const resultsRef = useRef<HTMLDivElement>(null);
  const [openedFrom, setOpenedFrom] = useState<HTMLElement | null>(null);
  const pageTurn = useRef(false);
  const pointerStart = useRef({ x: 0, y: 0 });
  const previousDetail = useRef(detailId);
  useEffect(() => {
    if (previousDetail.current && !detailId && openedFrom?.isConnected)
      openedFrom.focus({ preventScroll: true });
    previousDetail.current = detailId;
  }, [detailId, openedFrom]);
  const activeChannel = eligible.includes(sender) ? sender : "";
  useEffect(() => {
    const sync = () => {
      const next = readAdvertiserParams(new URLSearchParams(window.location.search));
      setFilters(next);
      setKeyword(next.keyword);
      const nextDetail = new URLSearchParams(window.location.search).get("advertiser") || "";
      setDetailId(nextDetail);
      setPitch((current) => (current?.company.id === nextDetail ? current : null));
    };
    const initial = new URLSearchParams(window.location.search);
    const legacy = initial.get("opportunity") || "";
    setLegacyNotice(legacy.startsWith("campaign:") || initial.has("campaign"));
    if (legacy.startsWith("company:") && /^\d+$/.test(legacy.slice(8))) {
      void matchingApi<{ advertiser: Advertiser }>(`matching/companies/${legacy.slice(8)}/`)
        .then(({ advertiser }) => {
          const next = { ...filters, keyword: advertiser.name, page: 1 };
          setKeyword(advertiser.name);
          setFilters(next);
          const linked = new URL(window.location.href);
          writeAdvertiserParams(linked, next);
          linked.searchParams.set("advertiser", advertiser.id);
          window.history.replaceState(window.history.state, "", linked);
          setDetailId(advertiser.id);
        })
        .catch((e) => setLegacyError(e.message));
    }
    const url = new URL(window.location.href);
    writeAdvertiserParams(url, filters);
    window.history.replaceState(window.history.state, "", url);
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, []);
  useEffect(() => {
    const media = window.matchMedia("(max-width: 600px)");
    const sync = () => {
      const pageSize = advertiserPageSize();
      if (pageSize === filters.pageSize) return;
      const next = { ...filters, page: 1, pageSize };
      const url = new URL(window.location.href);
      writeAdvertiserParams(url, next);
      window.history.replaceState(window.history.state, "", url);
      setFilters(next);
    };
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, [filters]);
  const pageSize = filters.pageSize || 12;
  const params = new URLSearchParams({
    keyword: filters.keyword,
    ordering: filters.sort,
    limit: String(pageSize),
    offset: String((filters.page - 1) * pageSize),
  });
  if (activeChannel) params.set("channel_id", activeChannel);
  const query = params.toString();
  const summary = useDiscoverySummary();
  const countResult = useDiscoveryData<{ total: number }>(
    filters.keyword ? `matching/advertisers/?${query}&counts_only=1` : null,
    csrf,
    retry,
  );
  const companyResult = useDiscoveryData<{ advertisers: Advertiser[]; total: number }>(
    `matching/advertisers/?${query}`,
    csrf,
    retry,
  );
  const companies = companyResult.data?.advertisers || [];
  const total = companyResult.data?.total || 0;
  const visibleTotal =
    companyResult.data?.total ??
    (filters.keyword ? countResult.data?.total : summary?.directory_advertisers);
  const currentResults = !!companyResult.data;
  const loading = companyResult.loading;
  const error = companyResult.error;
  const detailResult = useDiscoveryData<{ advertiser: Advertiser }>(
    detailId ? `matching/advertisers/${detailId}/` : null,
    csrf,
    retry,
  );
  const detail = detailResult.data?.advertiser;
  const detailError = detailResult.error;
  const resultsLoading = loading;
  useEffect(() => {
    if (resultsLoading || !pageTurn.current) return;
    pageTurn.current = false;
    sectionRef.current?.scrollIntoView({ block: "start" });
    resultsRef.current?.focus({ preventScroll: true });
  }, [resultsLoading, query]);
  useEffect(() => {
    const clear = () => {
      setPitch(null);
      setDetailId("");
    };
    window.addEventListener("porturun:access-reset", clear);
    return () => window.removeEventListener("porturun:access-reset", clear);
  }, []);
  useDiscoveryPosition(resultsLoading);
  usePanelPerformance("influencer", "discovery", currentResults);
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
    setOpenedFrom(origin || null);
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
    const selected =
      channel || (eligible.length === 1 ? channels.find((c) => c.id === eligible[0]) : undefined);
    setPitch({
      company,
      channelId: selected?.id || "",
      channelName: selected ? channelTitle(selected) : "",
    });
  }
  function act(company: Advertiser) {
    if (beta) {
      beta("proposal");
      return;
    }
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
  const disabled = (company: Advertiser) => !company.contact_thread && !company.eligible;
  // 홈의 "이 광고주에게 제안하기"로 들어오면 상세와 목록 상태를 확인한 뒤 바로 제안 작성을 연다.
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
    const target = abandoned ? null : shown;
    queueMicrotask(() => {
      const url = new URL(window.location.href);
      url.searchParams.delete("propose");
      const state = { ...window.history.state };
      // Next treats these markers as its own writes and skips updating the canonical URL.
      // A cached panel may mount before the tab transition commits, so notify Next too.
      delete state.__NA;
      delete state._N;
      window.history.replaceState(state, "", url);
      if (target && url.searchParams.get("advertiser") === intended && !disabled(target))
        act(target);
    });
  });
  return (
    <section
      className="creator-market discovery advertiser-discovery"
      aria-label="탐색"
      ref={sectionRef}
    >
      <ConsolePageHeader
        title="광고주 탐색"
        description="내 콘텐츠와 어울리는 광고주를 찾아보세요."
      />
      <div className="discovery-panel-layout">
        <div className="discovery-panel-results">
          {legacyNotice ? (
            <p className="small-muted" role="status">
              캠페인 탐색이 광고주 탐색으로 변경되었습니다.
            </p>
          ) : null}
          {legacyError ? (
            <p className="notice" role="status">
              이전 광고주 링크를 열지 못했어요. 아래 탐색에서 다시 찾아보세요.
              <button
                type="button"
                className="inline-action"
                aria-label="이전 광고주 링크 안내 닫기"
                onClick={() => setLegacyError("")}
              >
                닫기
              </button>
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
            <div className="advertiser-sort-options" role="group" aria-label="광고주 정렬">
              {ADVERTISER_SORTS.map((option) => (
                <button
                  type="button"
                  key={option.value}
                  aria-pressed={filters.sort === option.value}
                  onClick={() => update({ sort: option.value })}
                >
                  {option.label}
                </button>
              ))}
            </div>
          </form>
          {filters.keyword ? (
            <div className="discovery-applied" aria-label="적용한 검색 조건">
              {filters.keyword ? <span>“{filters.keyword}”</span> : null}
              <button
                type="button"
                className="inline-action"
                onClick={() => {
                  setKeyword("");
                  update({ keyword: "" });
                }}
              >
                초기화
              </button>
            </div>
          ) : null}
          <div
            className="discovery-list"
            ref={resultsRef}
            tabIndex={-1}
            role="group"
            aria-label="광고주 목록"
            aria-busy={!error && (loading || !currentResults)}
          >
            {((loading && !companies.length) || !currentResults) && !error ? (
              <AdvertiserPlaceholderRows count={pageSize} />
            ) : null}
            {(currentResults ? companies : []).map((company) => {
              return (
                <article
                  key={company.id}
                  className="discovery-row company-row advertiser-row"
                  role="button"
                  tabIndex={0}
                  aria-label={`${company.name} 상세 보기`}
                  aria-pressed={company.id === detailId}
                  data-market-key={company.id}
                  data-selected={company.id === detailId || undefined}
                  onPointerEnter={() =>
                    prefetchDiscovery(`matching/advertisers/${company.id}/`, csrf)
                  }
                  onFocus={() => prefetchDiscovery(`matching/advertisers/${company.id}/`, csrf)}
                  onPointerDown={(event) => {
                    pointerStart.current = { x: event.clientX, y: event.clientY };
                  }}
                  onClick={(event) => {
                    if (
                      event.detail &&
                      Math.hypot(
                        event.clientX - pointerStart.current.x,
                        event.clientY - pointerStart.current.y,
                      ) > 8
                    )
                      return;
                    showDetails(company, event.currentTarget);
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      showDetails(company, event.currentTarget);
                    }
                  }}
                >
                  <div className="advertiser-info">
                    <h3 className="advertiser-name">{company.name}</h3>
                    <ul className="keyword-chips" aria-label="홍보 대상 키워드">
                      {(company.keywords || []).slice(0, 3).map((value) => (
                        <li key={value}>{value}</li>
                      ))}
                    </ul>
                    {filters.keyword && company.match ? (
                      <p className="advertiser-match">{matchLabel(company.match)}</p>
                    ) : null}
                  </div>
                  <dl className="advertiser-card-metrics">
                    <div>
                      <dt>PPL 영상</dt>
                      <dd>
                        {number(
                          company.ppl_videos ??
                            company.evidence.filter((item) => item.source === "YOUTUBE").length,
                        )}
                        <small>편</small>
                      </dd>
                    </div>
                    <div>
                      <dt>최근 확인</dt>
                      <dd>
                        {company.last_ppl_checked_on ? dateLabel(company.last_ppl_checked_on) : "—"}
                      </dd>
                    </div>
                  </dl>
                </article>
              );
            })}
            {currentResults || error ? (
              <AdvertiserPlaceholderRows
                count={Math.max(0, pageSize - (currentResults ? companies.length : 0))}
                reserve
              />
            ) : null}
            {error ? (
              <p className="notice discovery-result-message" role="alert">
                {error}{" "}
                <button className="inline-action" onClick={() => setRetry((v) => v + 1)}>
                  다시 불러오기
                </button>
              </p>
            ) : null}
            {currentResults && !loading && !error && !companies.length ? (
              <EmptyState
                title="조건에 맞는 광고주가 없습니다"
                actions={
                  <button
                    className="button quiet"
                    onClick={() => {
                      setKeyword("");
                      update({ keyword: "" });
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
            pageSize={pageSize}
            total={total}
            ready={currentResults}
            loading={loading}
            onPage={goPage}
          />
        </div>
      </div>
      {!pitch ? (
        <ContextPanel
          title={detailId ? "광고주 상세" : "광고주 둘러보기"}
          formKey="advertiser-detail"
          open={!!detailId && !pitch}
          onClose={closeDetails}
          returnFocus={openedFrom}
        >
          {!detailId ? (
            <div className="advertiser-overview">
              <h3>
                {filters.keyword ? `“${filters.keyword}” 검색 결과` : "내 콘텐츠와 맞는 광고주"}
              </h3>
              <p className="small-muted">
                관심 있는 광고주를 선택해 홍보 제품과 영상 이력을 살펴보세요.
              </p>
              <strong>
                {visibleTotal !== undefined ? (
                  `${number(visibleTotal)}곳의 광고주`
                ) : error ? (
                  "집계 불가"
                ) : (
                  <LoadingCount />
                )}
              </strong>
              <h3>현재 목록의 광고주</h3>
              {!currentResults ? (
                <AdvertiserOverviewPlaceholders reserve={!!error} />
              ) : (
                companies.slice(0, 5).map((company) => (
                  <button
                    type="button"
                    className="advertiser-overview-item"
                    key={company.id}
                    onClick={(event) => showDetails(company, event.currentTarget)}
                  >
                    <span>
                      <strong>{company.name}</strong>
                      <small>
                        {company.ppl_videos
                          ? `PPL ${number(company.ppl_videos)}편`
                          : "광고 이력 보기"}
                      </small>
                    </span>
                    <span aria-hidden="true">→</span>
                  </button>
                ))
              )}
              {currentResults ? (
                <AdvertiserOverviewPlaceholders count={Math.max(0, 5 - companies.length)} reserve />
              ) : null}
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
      ) : null}
      {pitch ? (
        <Modal
          title={`${pitch.company.name}에 제안하기`}
          onClose={() => guardNavigation(() => setPitch(null))}
        >
          {channelError ? (
            <p role="alert">
              {channelError}{" "}
              <button className="inline-action" onClick={onRetryChannels}>
                채널 다시 불러오기
              </button>
            </p>
          ) : channelsLoading ? (
            <p role="status">제안할 채널을 확인하고 있어요…</p>
          ) : eligible.length ? (
            <>
              {eligible.length > 1 || !pitch.channelId ? (
                <Select
                  id="advertiser-channel"
                  label="제안 채널"
                  value={pitch.channelId}
                  placeholder="제안할 채널 선택"
                  options={channels
                    .filter((c) => eligible.includes(c.id))
                    .map((c) => ({ value: c.id, label: channelTitle(c) }))}
                  onChange={(value) =>
                    guardNavigation(() => {
                      const channel = channels.find((c) => c.id === value);
                      setSenderChoice({ selectedChannel, id: value });
                      setPitch({
                        ...pitch,
                        channelId: value,
                        channelName: channel ? channelTitle(channel) : "",
                      });
                    })
                  }
                />
              ) : null}
              {pitch.channelId ? (
                <ProposalForm
                  key={`${pitch.company.id}:${pitch.channelId}`}
                  side="creator"
                  csrf={csrf}
                  channelId={pitch.channelId}
                  channelName={pitch.channelName}
                  showSenderSummary={eligible.length <= 1}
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
              ) : (
                <p className="small-muted">제안을 보낼 채널을 선택해 주세요.</p>
              )}
            </>
          ) : (
            <div className="advertiser-proposal-setup">
              <p>제안하려면 연결한 채널의 협업 조건이 필요해요.</p>
              <button
                className="button primary"
                onClick={() => {
                  const connected = channels.find((c) => c.status === "CONNECTED");
                  setPitch(null);
                  if (connected) onConfigureChannel(connected.id);
                  else onConnectChannel();
                }}
              >
                {channels.some((c) => c.status === "CONNECTED")
                  ? "채널 협업 조건 등록"
                  : "YouTube 채널 연결"}
              </button>
            </div>
          )}
        </Modal>
      ) : null}
    </section>
  );
}
