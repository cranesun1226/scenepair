"use client";

import { useEffect, useRef, useState } from "react";
import { useDiscoveryData } from "./use-discovery-data";
import { prefetchDiscovery } from "@/lib/discovery-data";
import { usePanelPerformance } from "./use-panel-performance";
import { channelTitle, dateLabel, number, type Channel } from "@/lib/creator-api";
import { matchingApi, type Advertiser, type SearchMatch } from "@/lib/matching-api";
import {
  ADVERTISER_SORTS,
  readAdvertiserParams,
  writeAdvertiserParams,
  type AdvertiserFilters,
} from "@/lib/advertiser-params";
import { latestPplVideo } from "@/lib/external-links";
import { EmptyState, InfoTip, Modal, Select } from "./ui";
import { IdentityAvatar } from "./identity-avatar";
import {
  DiscoveryPagination,
  saveDiscoveryPosition,
  useDiscoveryPosition,
} from "./discovery-shared";
import { ContextPanel } from "./chat-detail-panel";
import { AdvertiserDetail, delivery } from "./advertiser-detail";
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
  const countRef = useRef<HTMLParagraphElement>(null);
  const openedFrom = useRef<HTMLElement | null>(null);
  const pageTurn = useRef(false);
  const previousDetail = useRef(detailId);
  useEffect(() => {
    if (previousDetail.current && !detailId && openedFrom.current?.isConnected)
      openedFrom.current.focus({ preventScroll: true });
    previousDetail.current = detailId;
  }, [detailId]);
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
          const next = { ...filters, keyword: advertiser.name, hideContacted: false, page: 1 };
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
  const params = new URLSearchParams({
    keyword: filters.keyword,
    ordering: filters.sort,
    limit: "20",
    offset: String((filters.page - 1) * 20),
  });
  if (filters.hideContacted) params.set("hide_contacted", "1");
  if (activeChannel) params.set("channel_id", activeChannel);
  const query = params.toString();
  const companyResult = useDiscoveryData<{ advertisers: Advertiser[]; total: number }>(
    `matching/advertisers/?${query}`,
    csrf,
    retry,
  );
  const companies = companyResult.data?.advertisers || [];
  const total = companyResult.data?.total || 0;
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
    countRef.current?.focus({ preventScroll: true });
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
    const selected =
      channel || (eligible.length === 1 ? channels.find((c) => c.id === eligible[0]) : undefined);
    setPitch({
      company,
      channelId: selected?.id || "",
      channelName: selected ? channelTitle(selected) : "",
    });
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
      <div className="section-header advertiser-heading">
        <h2>광고주 탐색</h2>
        <p className="discovery-count" ref={countRef} tabIndex={-1}>
          <span className="sr-only">광고주 </span>
          {currentResults ? `${number(total)}곳` : error ? "집계 불가" : <LoadingCount />}
          {loading ? (
            <span className="sr-only" role="status">
              불러오는 중…
            </span>
          ) : null}
        </p>
      </div>
      <p className="small-muted advertiser-intro">내 콘텐츠와 어울리는 광고주를 찾아보세요.</p>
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
            <div className="advertiser-filters">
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
          <div className="advertiser-notice">
            확인된 광고 이력을 바탕으로 살펴보세요.
            <InfoTip label="광고주 공개 기준">
              PPL이나 공식 자료로 확인한 광고주예요. 현재 협업 모집이나 제안 수락을 뜻하지 않아요.
            </InfoTip>
          </div>
          {error ? (
            <p className="notice" role="alert">
              {error}{" "}
              <button className="inline-action" onClick={() => setRetry((v) => v + 1)}>
                다시 불러오기
              </button>
            </p>
          ) : null}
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
              const signal = pplSignal(company);
              const status = delivery(company);
              const description = (company.description || company.products).trim();
              return (
                <article
                  key={company.id}
                  className="discovery-row company-row advertiser-row"
                  data-market-key={company.id}
                  data-selected={company.id === detailId || undefined}
                  onPointerEnter={() =>
                    prefetchDiscovery(`matching/advertisers/${company.id}/`, csrf)
                  }
                  onFocus={() => prefetchDiscovery(`matching/advertisers/${company.id}/`, csrf)}
                  onClick={(event) => {
                    // 행의 빈 곳을 눌러도 상세를 연다. 내부 버튼·링크는 각자의 동작을 따른다.
                    if ((event.target as HTMLElement).closest("a, button, input")) return;
                    showDetails(company, event.currentTarget.querySelector("button"));
                  }}
                >
                  <IdentityAvatar src={company.logo_url} name={company.name} company />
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
                    {description ? (
                      <p className="advertiser-products" title={description}>
                        {description}
                      </p>
                    ) : null}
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
                    ) : null}
                    <span className={`advertiser-status advertiser-status--${status.tone}`}>
                      {status.label}
                    </span>
                  </div>
                  <div className="discovery-actions">
                    <button
                      className="button quiet"
                      onClick={(event) =>
                        company.contact_thread
                          ? act(company)
                          : showDetails(company, event.currentTarget)
                      }
                    >
                      {company.contact_thread ? "대화 이어가기" : "상세 보기"}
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
        </div>
      </div>
      {detailId && !pitch ? (
        <ContextPanel
          title="광고주 상세"
          formKey="advertiser-detail"
          open={!!detailId && !pitch}
          onClose={closeDetails}
          returnFocus={openedFrom.current}
        >
          {detailError ? (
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
