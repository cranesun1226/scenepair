"use client";

import { useEffect, useRef, useState } from "react";
import { usePanelPerformance } from "./use-panel-performance";
import { channelTitle, dateLabel, number, type Channel } from "@/lib/creator-api";
import { matchingApi, type Advertiser, type AdvertisingEvidence } from "@/lib/matching-api";
import {
  ADVERTISER_SORTS,
  readAdvertiserParams,
  writeAdvertiserParams,
  type AdvertiserFilters,
} from "@/lib/advertiser-params";
import { latestPplVideo, safeExternalUrl, youtubeThumbnail } from "@/lib/external-links";
import { directoryExternalOpened } from "@/lib/directory-analytics";
import { EmptyState, InfoTip, Modal, Select } from "./ui";
import {
  DiscoveryAvatar,
  DiscoveryPagination,
  saveDiscoveryPosition,
  useDiscoveryPosition,
} from "./discovery-shared";
import { ContextPanel } from "./chat-detail-panel";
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

/** 행마다 다른 전달 방식만 보인다. 공개가 협업 의사를 뜻하지 않는다는 고지는 목록 위에 한 번 둔다. */
function delivery(company: Advertiser) {
  if (company.contact_thread) return { label: "진행 중", tone: "wait" as const };
  if (!company.eligible) return { label: "지금은 전달할 수 없음", tone: "muted" as const };
  if (company.account_linked && company.delivery_available)
    return { label: "가입 · 바로 전달", tone: "ok" as const };
  return { label: "포투런이 전달", tone: "muted" as const };
}

function deliverySentence(company: Advertiser) {
  if (!company.eligible) return "지금은 이 기업에 제안을 전달할 수 없어요.";
  if (company.account_linked && company.delivery_available)
    return "가입한 기업이라 제안이 바로 전달돼요. 현재 협업 모집 여부는 따로 확인해 주세요.";
  return "가입하지 않은 기업이라 포투런이 검토한 뒤 전달해요. 협업 의사나 모집 여부는 확인되지 않았어요.";
}

function EvidenceThumbnail({
  item,
  compact = false,
}: {
  item: AdvertisingEvidence;
  compact?: boolean;
}) {
  const href = safeExternalUrl(item.url);
  const src = youtubeThumbnail(item.url);
  const [failed, setFailed] = useState(false);
  if (!href || !src) return null;
  const title = item.title.trim() || "YouTube 영상";
  return (
    <a
      className={`advertiser-thumb${compact ? " advertiser-thumb--compact" : ""}`}
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={`PPL 영상 보기: ${title}`}
      title={title}
      onClick={() => directoryExternalOpened("business")}
    >
      {failed ? null : (
        <img src={src} alt="" loading="lazy" decoding="async" onError={() => setFailed(true)} />
      )}
    </a>
  );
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
  const [sender, setSender] = useState(selectedChannel || "");
  const [legacyNotice, setLegacyNotice] = useState(false);
  const sectionRef = useRef<HTMLElement>(null);
  const countRef = useRef<HTMLParagraphElement>(null);
  const openedFrom = useRef<HTMLElement | null>(null);
  const pageTurn = useRef(false);
  const activeChannel = eligible.includes(sender) ? sender : "";
  useEffect(() => {
    setSender(selectedChannel || "");
  }, [selectedChannel]);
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
  useEffect(() => {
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
  }, [query, retry, csrf]);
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
  function showDetails(company: Advertiser, origin?: HTMLElement | null) {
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
  // 상세 API에는 내 대화 연결이 없으므로 목록에서 확인한 상태를 함께 쓴다.
  const shown = detail ? { ...detail, contact_thread: listed?.contact_thread ?? null } : null;
  const disabled = (company: Advertiser) =>
    loading || !!error || (!company.contact_thread && (!activeChannel || !company.eligible));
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
                  placeholder="브랜드·제품 검색"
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
                  <DiscoveryAvatar src={company.logo_url} name={company.name} company />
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
                    {signal ? (
                      <p className="advertiser-signal">{signal}</p>
                    ) : (
                      <p className="advertiser-signal advertiser-signal--quiet">
                        PPL 이력 확인 전 · 공식 자료로 공개
                      </p>
                    )}
                    {description ? (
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

function AdvertiserDetail({
  company,
  disabled,
  onAct,
  onBack,
}: {
  company: Advertiser;
  disabled: boolean;
  onAct: () => void;
  onBack: () => void;
}) {
  const website = safeExternalUrl(company.website);
  const history = company.evidence.filter((item) => safeExternalUrl(item.url));
  const ppl = history.filter((item) => item.source === "YOUTUBE").length;
  return (
    <div className="advertiser-detail">
      <div className="advertiser-detail-identity">
        <DiscoveryAvatar src={company.logo_url} name={company.name} company />
        <div>
          <strong>{company.name}</strong>
          {website ? (
            <a
              href={website}
              target="_blank"
              rel="noopener noreferrer"
              onClick={() => directoryExternalOpened("business")}
            >
              공식 사이트 <span aria-hidden="true">↗</span>
            </a>
          ) : null}
        </div>
      </div>
      {company.description ? <p>{company.description}</p> : null}
      {company.products && company.products !== company.description ? (
        <p className="small-muted">{company.products}</p>
      ) : null}
      <section aria-label="확인된 광고 이력" className="advertiser-history">
        <h3>{ppl ? `확인된 PPL ${number(ppl)}편` : "확인된 광고 이력"}</h3>
        {history.length ? (
          <ul>
            {history.map((item) => (
              <li key={`${item.url}:${item.brand || ""}`}>
                {item.source === "YOUTUBE" ? <EvidenceThumbnail item={item} compact /> : null}
                <div>
                  <a
                    href={safeExternalUrl(item.url)!}
                    target="_blank"
                    rel="noopener noreferrer"
                    onClick={() => directoryExternalOpened("business")}
                  >
                    {item.title || item.source_label} <span aria-hidden="true">↗</span>
                  </a>
                  <p className="small-muted">
                    {[
                      item.published_on ? `${dateLabel(item.published_on)} 게시` : "",
                      item.channel_name,
                      item.brand,
                      item.product,
                      `${dateLabel(item.checked_on)} 확인`,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                    {item.verification === "AUTOMATIC" ? " · 공개 근거 자동 확인" : ""}
                  </p>
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <p className="small-muted">
            아직 확인된 PPL 영상이 없어요. 공식 자료로 공개한 기업이에요.
          </p>
        )}
        <p className="small-muted">
          포투런이 확인한 이력만 게시일순으로 보여 줘요. 전체 집행 내역이나 현재 모집을 뜻하지
          않아요.
        </p>
      </section>
      <section aria-label="전달 방식" className="advertiser-delivery">
        <h3>전달 방식</h3>
        <p>{deliverySentence(company)}</p>
      </section>
      <div className="advertiser-detail-actions">
        <button
          className={company.contact_thread ? "button quiet" : "button primary"}
          disabled={disabled}
          onClick={onAct}
        >
          {company.contact_thread ? "대화 이어가기" : "이 브랜드에 제안하기"}
        </button>
        <button type="button" className="inline-action" onClick={onBack}>
          목록으로 돌아가기
        </button>
      </div>
    </div>
  );
}
