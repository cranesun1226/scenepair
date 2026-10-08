"use client";

import { useEffect, useRef, useState } from "react";
import { usePanelPerformance } from "./use-panel-performance";
import { channelTitle, number, type Channel } from "@/lib/creator-api";
import { matchingApi, type Advertiser } from "@/lib/matching-api";
import {
  readAdvertiserParams,
  writeAdvertiserParams,
  type AdvertiserFilters,
} from "@/lib/advertiser-params";
import { latestPplVideo, safeExternalUrl } from "@/lib/external-links";
import { directoryExternalOpened } from "@/lib/directory-analytics";
import { EmptyState, InfoTip, Modal, Select } from "./ui";
import {
  DiscoveryIdentity,
  DiscoveryPagination,
  saveDiscoveryPosition,
  useDiscoveryPosition,
} from "./discovery-shared";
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
          setKeyword(advertiser.name);
          setFilters({ keyword: advertiser.name, hideContacted: false, page: 1 });
          const linked = new URL(window.location.href);
          writeAdvertiserParams(linked, {
            keyword: advertiser.name,
            hideContacted: false,
            page: 1,
          });
          linked.searchParams.set("advertiser", advertiser.id);
          window.history.replaceState(window.history.state, "", linked);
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
    ordering: "recent",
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
    pageTurn.current = page;
  }
  function showDetails(company: Advertiser) {
    saveDiscoveryPosition();
    const url = new URL(window.location.href);
    url.searchParams.set("advertiser", company.id);
    window.history.pushState({ ...window.history.state, advertiserDetails: true }, "", url);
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
                  placeholder="기업명·사업·제품 검색"
                />
              </label>
              <button className="button quiet" type="submit">
                검색
              </button>
            </div>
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
              const website = safeExternalUrl(company.website);
              const latest = latestPplVideo(company.evidence);
              const videoLabel = latest
                ? `${latest.published_on ? "최근 PPL" : "PPL 영상"}: ${latest.title.trim() || "YouTube 영상"}`
                : "";
              const products = company.products.trim();
              const description = company.description.trim();
              return (
                <article
                  key={company.id}
                  className="discovery-row company-row advertiser-row"
                  data-market-key={company.id}
                >
                  <div className="discovery-row-main">
                    <DiscoveryIdentity name={company.name} image={company.logo_url} company />
                    {description || products ? (
                      <p className="advertiser-products" title={description || products}>
                        {description || products}
                      </p>
                    ) : null}
                  </div>
                  <div className="advertiser-links">
                    {website ? (
                      <a
                        className="button quiet"
                        href={website}
                        target="_blank"
                        rel="noopener noreferrer"
                        aria-label="공식 사이트"
                        onClick={() => directoryExternalOpened("business")}
                      >
                        <span>공식 사이트</span>
                        <span aria-hidden="true">↗</span>
                      </a>
                    ) : null}
                    {latest ? (
                      <a
                        className="button quiet advertiser-video"
                        href={safeExternalUrl(latest.url)!}
                        target="_blank"
                        rel="noopener noreferrer"
                        aria-label={videoLabel}
                        title={videoLabel}
                        onClick={() => directoryExternalOpened("business")}
                      >
                        <span>{latest.published_on ? "최근 PPL 사례" : "PPL 사례"}</span>
                        <span aria-hidden="true">↗</span>
                      </a>
                    ) : null}
                    <button
                      type="button"
                      className="button quiet"
                      onClick={() => showDetails(company)}
                      aria-label={`${company.name} 상세 보기`}
                    >
                      상세 보기
                    </button>
                    <span className="advertiser-video-title">
                      {company.account_linked
                        ? "현재 협업 모집 여부 별도 확인"
                        : "협업 의사·모집·가입 여부 미확인"}
                    </span>
                  </div>
                  <div className="discovery-actions">
                    <button
                      className="button primary"
                      disabled={
                        loading ||
                        !!error ||
                        (!company.contact_thread && (!activeChannel || !company.eligible))
                      }
                      onClick={() =>
                        company.contact_thread
                          ? open(`${company.contact_thread.kind}:${company.contact_thread.id}`)
                          : propose(company)
                      }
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
      {detailId && !pitch ? (
        <Modal title={detail?.name || "광고주 상세"} onClose={closeDetails}>
          {detailError ? (
            <p role="alert">
              {detailError}{" "}
              <button className="inline-action" onClick={() => setRetry((v) => v + 1)}>
                다시 불러오기
              </button>
            </p>
          ) : !detail ? (
            <p role="status">불러오는 중…</p>
          ) : (
            <div className="advertiser-detail">
              <DiscoveryIdentity name={detail.name} image={detail.logo_url} company />
              <p className="small-muted">
                {detail.account_linked
                  ? "가입 계정 연결 · 현재 협업 모집 여부 별도 확인"
                  : "협업 의사·모집·가입 여부 미확인 · Porturun 접수·검토"}
              </p>
              {detail.description ? <p>{detail.description}</p> : null}
              {detail.products && detail.products !== detail.description ? (
                <p>
                  <strong>제품·서비스</strong>
                  <br />
                  {detail.products}
                </p>
              ) : null}
              <div className="advertiser-detail-links">
                {safeExternalUrl(detail.website) ? (
                  <a
                    className="button quiet"
                    href={safeExternalUrl(detail.website)!}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    공식 사이트 ↗
                  </a>
                ) : null}
              </div>
              {detail.evidence.length ? (
                <section aria-label="확인된 광고 이력">
                  <h3>확인된 광고 이력</h3>
                  <p className="small-muted">
                    발견한 이력을 게시일순으로 표시합니다. 전체 집행 내역이나 현재 모집을 뜻하지
                    않습니다.
                  </p>
                  <ul>
                    {detail.evidence
                      .filter((item) => safeExternalUrl(item.url))
                      .map((item) => (
                        <li key={`${item.url}:${item.brand || ""}`}>
                          <a
                            href={safeExternalUrl(item.url)!}
                            target="_blank"
                            rel="noopener noreferrer"
                          >
                            {item.title || item.source_label} ↗
                          </a>
                          <p className="small-muted">
                            {[item.published_on, item.channel_name, item.brand, item.product]
                              .filter(Boolean)
                              .join(" · ")}
                            {item.verification === "AUTOMATIC" ? " · 공개 근거 자동 확인" : ""}
                          </p>
                        </li>
                      ))}
                  </ul>
                </section>
              ) : null}
              <div className="form-actions">
                <button className="button quiet" onClick={closeDetails}>
                  검색 결과로 돌아가기
                </button>
                <button
                  className="button primary"
                  disabled={!detail.contact_thread && (!activeChannel || !detail.eligible)}
                  onClick={() =>
                    detail.contact_thread
                      ? open(`${detail.contact_thread.kind}:${detail.contact_thread.id}`)
                      : propose(detail)
                  }
                >
                  {detail.contact_thread ? "대화 이어가기" : "제안하기"}
                </button>
              </div>
            </div>
          )}
        </Modal>
      ) : null}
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
