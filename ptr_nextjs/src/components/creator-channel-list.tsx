"use client";
import { useEffect, useRef, useState } from "react";
import { ContextPanel } from "./chat-detail-panel";
import { usePanelPerformance } from "./use-panel-performance";
import { number, timestamp } from "@/lib/creator-api";
import { walletApi, type CreditWallet, type QuoteSelection } from "@/lib/credits";
import {
  matchingApi,
  type BusinessCreator,
  type ChannelAccess,
  type CreatorPrice,
} from "@/lib/matching-api";
import { AUDIENCE_AGE_OPTIONS, PPL_TYPES, cpvLabel, feeWonLabel } from "@/lib/matching-options";
import { youtubeChannelUrl } from "@/lib/external-links";
import { LoadingCount } from "./loading-state";
import { CreditSelectionToolsLoading, CreatorPlaceholderRows } from "./console-loading";
import { FeeRangePicker } from "./fee-range";
import { Chips, DisclosureCaret, EmptyState, InfoTip, SectionHeader, Select } from "./ui";
import {
  DiscoveryAmount,
  DiscoveryFilterSummary,
  DiscoveryIdentity,
  DiscoveryPagination,
  DiscoveryRow,
  discoveryParams,
  openDiscoveryChat,
  useDiscoveryFilters,
  useDiscoveryPosition,
} from "./discovery-shared";
import { UnlockDialog } from "./credit-unlock";
import { ChannelDetail } from "./channel-detail";

const ORDERINGS = [
  { value: "cpv_asc", label: "CPV 낮은 순" },
  { value: "cpv_desc", label: "CPV 높은 순" },
  { value: "target_cpv_asc", label: "타깃 CPV 낮은 순" },
  { value: "target_cpv_desc", label: "타깃 CPV 높은 순" },
  { value: "target_share_desc", label: "타깃 비중 높은 순" },
  { value: "fee_asc", label: "광고비 낮은 순" },
  { value: "fee_desc", label: "광고비 높은 순" },
  { value: "updated", label: "최신 조건 순" },
];
type Row = BusinessCreator & {
  access?: ChannelAccess;
  primary_ppl_type?: string | null;
  metric_status?: string;
  avg_views_at?: string | null;
  sample_count?: number;
  prices?: CreatorPrice[];
};
const STORAGE = "porturun.credit-selection";

export function CreatorChannelList({
  csrf,
  onOpenThread,
}: {
  csrf: string;
  onChanged: () => Promise<void>;
  onOpenThread: (id: string) => void;
}) {
  const { filters, update } = useDiscoveryFilters(ORDERINGS, "cpv_asc", "business");
  const [keyword, setKeyword] = useState(filters.keyword);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [rows, setRows] = useState<Row[]>([]);
  const [total, setTotal] = useState(0);
  const [analytics, setAnalytics] = useState(false);
  const [walletReady, setWalletReady] = useState(false);
  const [walletError, setWalletError] = useState("");
  const [walletRetry, setWalletRetry] = useState(0);
  const [wallet, setWallet] = useState<CreditWallet>();
  const [resultQuery, setResultQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [expanded, setExpanded] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [unlock, setUnlock] = useState<QuoteSelection>();
  const unlockOrigin = useRef<HTMLElement | null>(null);
  const sectionRef = useRef<HTMLElement>(null);
  const countRef = useRef<HTMLParagraphElement>(null);
  const pageTurn = useRef(false);
  const target = !!filters.ages.length || filters.gender !== "all";
  const numericKey = JSON.stringify({ min: filters.min, max: filters.max, ranges: filters.ranges });
  const [numbers, setNumbers] = useState(numericKey);
  useEffect(() => {
    const timer = setTimeout(() => setNumbers(numericKey), 300);
    return () => clearTimeout(timer);
  }, [numericKey]);
  const waiting = numbers !== numericKey;
  const params = discoveryParams({ ...filters, ...JSON.parse(numbers) });
  const legacy =
    typeof window === "undefined" ? "" : new URLSearchParams(location.search).get("creator");
  if (legacy) params.set("channel_id", legacy.split(":")[0]);
  const query = params.toString();
  const currentResults = resultQuery === query;
  const quoteParams = discoveryParams(filters);
  const quoteFilters = Object.fromEntries(
    [...new Set([...quoteParams.keys()])]
      .filter((key) => !["limit", "offset"].includes(key))
      .map((key) => [key, quoteParams.getAll(key)]),
  );
  const selectionKey = JSON.stringify(quoteFilters);
  const previousKey = useRef(selectionKey);
  const restoredScope = useRef("");
  const currentSelectionKey = useRef(selectionKey);
  currentSelectionKey.current = selectionKey;
  useEffect(() => {
    const controller = new AbortController();
    setWalletError("");
    void walletApi(0, controller.signal)
      .then((value) => {
        if (controller.signal.aborted) return;
        // CSRF masks change on fresh page loads; the authenticated wallet is the stable account scope.
        if (restoredScope.current !== value.customer_key) {
          restoredScope.current = value.customer_key;
          setSelected([]);
          try {
            const saved = JSON.parse(sessionStorage.getItem(STORAGE) || "null");
            if (
              saved?.accountScope === value.customer_key &&
              saved?.filters === currentSelectionKey.current &&
              Array.isArray(saved.ids)
            )
              setSelected(saved.ids.filter((id: unknown): id is string => typeof id === "string"));
          } catch {}
        }
        setWallet(value);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setWalletError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setWalletReady(true);
      });
    const clear = () => {
      controller.abort();
      restoredScope.current = "";
      setWallet(undefined);
      setWalletReady(true);
    };
    window.addEventListener("porturun:access-reset", clear);
    return () => {
      controller.abort();
      window.removeEventListener("porturun:access-reset", clear);
    };
  }, [csrf, walletRetry]);
  useEffect(() => {
    if (previousKey.current !== selectionKey) {
      previousKey.current = selectionKey;
      setSelected([]);
      return;
    }
    if (!wallet) return;
    try {
      sessionStorage.setItem(
        STORAGE,
        JSON.stringify({
          accountScope: wallet.customer_key,
          filters: selectionKey,
          ids: selected,
          returnUrl: location.pathname + location.search,
        }),
      );
    } catch {}
  }, [selectionKey, selected, wallet]);
  useEffect(() => setKeyword(filters.keyword), [filters.keyword]);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    void matchingApi<{ creators: Row[]; total: number; analytics_enabled: boolean }>(
      `business/creator-channels/?${query}`,
      undefined,
      undefined,
      controller.signal,
    )
      .then((result) => {
        if (!controller.signal.aborted) {
          setRows(result.creators);
          setTotal(result.total);
          setResultQuery(query);
          setAnalytics(result.analytics_enabled);
        }
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    const clear = () => {
      controller.abort();
      try {
        sessionStorage.removeItem(STORAGE);
      } catch {}
      setRows([]);
      setSelected([]);
      setWallet(undefined);
      setUnlock(undefined);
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
  useDiscoveryPosition(loading || waiting, setExpanded);
  usePanelPerformance("advertiser", "discovery", !loading && !waiting && !error);
  useEffect(() => {
    const expiries = rows
      .filter((r) => r.access?.state === "ACTIVE" && r.access.expires_at)
      .map((r) => Date.parse(r.access!.expires_at!))
      .filter((expiry) => expiry > Date.now());
    if (!expiries.length) return;
    const timer = setTimeout(
      () => {
        setRows((current) =>
          current.map((row) =>
            row.access?.state === "ACTIVE" && Date.parse(row.access.expires_at!) <= Date.now()
              ? {
                  ...row,
                  access: { ...row.access, state: "EXPIRED" },
                  cpv: null,
                  target_cpv: null,
                  target_share: null,
                  avg_views: null,
                  prices: row.prices?.map((p) => ({ ...p, cpv: null, target_cpv: null })),
                }
              : row,
          ),
        );
        setExpanded("");
        setRetry((v) => v + 1);
      },
      Math.min(2147483647, Math.max(0, Math.min(...expiries) - Date.now())),
    );
    return () => clearTimeout(timer);
  }, [rows]);
  useEffect(() => {
    if (!loading && pageTurn.current) {
      pageTurn.current = false;
      countRef.current?.focus({ preventScroll: true });
    }
  }, [loading]);
  function reset() {
    setKeyword("");
    setSelected([]);
    update({
      keyword: "",
      ppl: [],
      min: "",
      max: "",
      ages: [],
      gender: "all",
      hideContacted: false,
      ranges: {},
      ordering: "cpv_asc",
    });
  }
  function updateTarget(ages: string[], gender: string) {
    const cleared = !ages.length && gender === "all";
    update({
      ages,
      gender,
      ...(cleared
        ? {
            ranges: Object.fromEntries(
              Object.entries(filters.ranges || {}).filter(([key]) => !key.startsWith("target_")),
            ),
            ordering: filters.ordering.startsWith("target_") ? "cpv_asc" : filters.ordering,
          }
        : {}),
    });
  }
  function requestUnlock(mode: QuoteSelection["mode"], ids?: string[]) {
    unlockOrigin.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setUnlock({ mode, channel_ids: ids, filters: quoteFilters });
  }
  function closeUnlock() {
    setUnlock(undefined);
    requestAnimationFrame(() => {
      if (unlockOrigin.current?.isConnected) unlockOrigin.current.focus({ preventScroll: true });
    });
  }
  function goPage(page: number) {
    setExpanded("");
    pageTurn.current = true;
    update({ page }, true);
    sectionRef.current?.scrollIntoView({ block: "start" });
  }
  function toggle(id: string, checked: boolean) {
    setSelected((values) =>
      checked ? [...new Set([...values, id])] : values.filter((value) => value !== id),
    );
  }
  return (
    <section ref={sectionRef} className="creator-market discovery" aria-label="탐색">
      <SectionHeader title="인플루언서 탐색" />
      <div className="discovery-panel-layout">
        <div className="discovery-panel-results">
          <form
            className="discovery-toolbar"
            role="search"
            aria-label="검색 조건"
            onSubmit={(e) => {
              e.preventDefault();
              update({ keyword });
            }}
          >
            <div className="market-keyword-search">
              <label className="filter-keyword">
                <span className="sr-only">검색</span>
                <input
                  maxLength={120}
                  value={keyword}
                  onChange={(e) => setKeyword(e.target.value)}
                  placeholder="채널명 검색"
                />
              </label>
              <button className="button quiet">검색</button>
            </div>
            <Select
              id="discovery-ordering"
              label="정렬"
              hideLabel
              value={filters.ordering}
              onChange={(ordering) => update({ ordering })}
              options={ORDERINGS.filter(
                (item) =>
                  (target || !item.value.startsWith("target_")) &&
                  (wallet?.enabled || item.value !== "target_cpv_desc"),
              )}
            />
            <button
              className="button quiet filter-toggle context-panel-trigger context-mobile-only"
              type="button"
              aria-expanded={filtersOpen}
              aria-controls="discovery-filter-panel"
              onClick={(event) => {
                event.currentTarget.focus({ preventScroll: true });
                setFiltersOpen((v) => !v);
              }}
            >
              <span className="disclosure-label">필터</span>
              <DisclosureCaret />
            </button>
          </form>
          {!walletReady ? <CreditSelectionToolsLoading /> : null}
          {walletError ? (
            <p className="notice" role="alert">
              {walletError}{" "}
              <button className="inline-action" onClick={() => setWalletRetry((v) => v + 1)}>
                다시 불러오기
              </button>
            </p>
          ) : null}
          {wallet?.enabled ? (
            <div className="credit-selection-tools ph-no-capture">
              <span>
                잔액 <strong>{number(wallet.balance)}크레딧</strong>
              </span>
              <a href="/?tab=credits">충전·내역</a>
              <button
                className="button quiet"
                disabled={loading || waiting || !!error || !rows.length}
                onClick={() =>
                  setSelected([...new Set([...selected, ...rows.map((r) => r.channel_id)])])
                }
              >
                현재 페이지 선택
              </button>
              <button
                className="button quiet"
                disabled={!selected.length || loading || waiting || !wallet.writes_enabled}
                onClick={() => requestUnlock("selected", selected)}
              >
                선택 {selected.length}개 해제
              </button>
              <button
                className="button quiet"
                disabled={loading || waiting || !!error || !wallet.writes_enabled}
                onClick={() => requestUnlock("top10")}
              >
                상위 10개
              </button>
              <button
                className="button quiet"
                disabled={loading || waiting || !!error || !wallet.writes_enabled}
                onClick={() => requestUnlock("top100")}
              >
                상위 100개
              </button>
              <button
                className="button quiet"
                disabled={loading || waiting || !!error || !wallet.writes_enabled}
                onClick={() => requestUnlock("all")}
              >
                검색 결과 전체
              </button>
              {selected.length ? (
                <button className="button quiet" onClick={() => setSelected([])}>
                  선택 해제
                </button>
              ) : null}
            </div>
          ) : null}
          <div className="discovery-heading-tools">
            <div className="discovery-types">
              <button
                className={filters.ppl.length ? "chip" : "chip active"}
                type="button"
                aria-pressed={!filters.ppl.length}
                onClick={() => update({ ppl: [] })}
              >
                전체
              </button>
              <Chips
                label="PPL 유형"
                options={PPL_TYPES}
                values={filters.ppl}
                onChange={(ppl) => update({ ppl })}
              />
            </div>
          </div>
          <DiscoveryFilterSummary filters={filters} onReset={reset} />
          <div className="discovery-list-heading">
            <p className="discovery-count" ref={countRef} tabIndex={-1}>
              {currentResults ? (
                <>채널 {number(total)}개</>
              ) : error ? (
                "채널 집계 불가"
              ) : (
                <>
                  채널 <LoadingCount />개
                </>
              )}
              {loading ? (
                <span className="sr-only" role="status">
                  {" "}
                  · 불러오는 중…
                </span>
              ) : null}
            </p>
            <span className="metric-definition">
              CPV{" "}
              <InfoTip label="CPV 정의">
                확정가 ÷ 같은 콘텐츠 유형의 최근 공개 영상 최대 50개 평균 누적 조회수. 쇼츠와 일반
                영상을 섞지 않습니다.
              </InfoTip>
              {analytics ? (
                <>
                  타깃 CPV{" "}
                  <InfoTip label="타깃 CPV 정의">
                    평균 조회수에 같은 영상 표본의 최근 90일 로그인 시청자 비중을 반영한 비교용
                    추정치입니다. 구독자 연령 분포나 보장된 광고 성과가 아닙니다. 성별만 선택하면
                    성인 전체 연령을 대상으로 합니다.
                  </InfoTip>
                </>
              ) : null}
            </span>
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
            aria-label="협업 가능 인플루언서 목록"
            role="group"
            aria-busy={!error && (loading || waiting || !currentResults)}
          >
            {((loading && !rows.length) || !currentResults) && !error ? (
              <CreatorPlaceholderRows credits={!walletReady || wallet?.enabled} />
            ) : null}
            {(currentResults ? rows : []).map((row) => {
              const locked =
                row.access?.state === "LOCKED" ||
                row.access?.state === "EXPIRED" ||
                (row.access?.state === "ACTIVE" &&
                  !!row.access.expires_at &&
                  Date.parse(row.access.expires_at) <= Date.now());
              const contact =
                row.contact_thread ||
                (row.my_proposal
                  ? { kind: "offer" as const, id: row.my_proposal.offer_id }
                  : undefined);
              const open = expanded === row.channel_id;
              const code = row.primary_ppl_type || row.ppl_type;
              const primary = row.prices?.find((p) => p.ppl_type === code) || row.prices?.[0];
              const cpv = target ? row.target_cpv : (row.cpv ?? primary?.cpv);
              return (
                <DiscoveryRow
                  key={row.channel_id}
                  itemKey={row.channel_id}
                  className={`discovery-row creator-row${open ? " expanded" : ""}${selected.includes(row.channel_id) ? " credit-selected" : ""}`}
                >
                  <div className="discovery-row-main">
                    {wallet?.enabled ? (
                      <label className="credit-row-select">
                        <input
                          className="check"
                          type="checkbox"
                          checked={selected.includes(row.channel_id)}
                          onChange={(e) => toggle(row.channel_id, e.target.checked)}
                        />
                        <span className="sr-only">{row.title} 선택</span>
                      </label>
                    ) : null}
                    <DiscoveryIdentity
                      name={row.title}
                      image={row.thumbnail}
                      href={youtubeChannelUrl(row.youtube_id)}
                      subtitle={
                        <>
                          구독자{" "}
                          <span className="discovery-subscriber-count">
                            {row.subscriber_count == null
                              ? "비공개"
                              : `${number(row.subscriber_count)}명`}
                          </span>
                        </>
                      }
                    />
                    <p className="discovery-description">
                      평균 조회{" "}
                      {locked
                        ? "해제 후 확인"
                        : row.avg_views == null
                          ? "미제공"
                          : `${number(row.avg_views)}회`}
                      {row.sample_count != null ? ` · 표본 ${row.sample_count}개` : ""}
                    </p>
                  </div>
                  <div className="discovery-price">
                    <span className="discovery-type">
                      {row.ppl_type_label ||
                        PPL_TYPES.find((p) => p.value === code)?.label ||
                        "보수 협의"}
                    </span>
                    <DiscoveryAmount
                      label={feeWonLabel(row.price ?? primary?.price) || "보수 협의"}
                    />
                    <small>대표 확정가</small>
                  </div>
                  <div className="discovery-metric">
                    <span>{target ? "타깃 CPV" : "CPV"}</span>
                    <strong>
                      {locked ? (
                        <span className="credit-metric-placeholder" aria-label="해제 후 확인">
                          — —
                        </span>
                      ) : cpv == null ? (
                        "미제공"
                      ) : (
                        cpvLabel(cpv)
                      )}
                    </strong>
                    {target ? (
                      <small>
                        타깃 비중{" "}
                        {locked
                          ? "해제 후 확인"
                          : row.target_share == null
                            ? "미제공"
                            : `${number(row.target_share, 1)}%`}
                      </small>
                    ) : null}
                    {row.access?.state === "ACTIVE" && !locked ? (
                      <small>{timestamp(row.access.expires_at)}까지</small>
                    ) : null}
                  </div>
                  <div className="discovery-actions">
                    {!locked || contact ? (
                      <button
                        className="button quiet"
                        type="button"
                        aria-expanded={locked ? undefined : open}
                        aria-controls={locked ? undefined : `channel-${row.channel_id}`}
                        onClick={() =>
                          locked
                            ? requestUnlock("single", [row.channel_id])
                            : setExpanded(open ? "" : row.channel_id)
                        }
                      >
                        {locked ? "분석 이용권 확인" : open ? "성과 접기" : "성과 보기"}
                      </button>
                    ) : null}
                    <button
                      className="button primary"
                      disabled={
                        loading || waiting || !!error || (row.eligible === false && !contact)
                      }
                      onClick={() =>
                        locked && !contact
                          ? requestUnlock("single", [row.channel_id])
                          : openDiscoveryChat(
                              { channel_id: row.channel_id, ppl_type: code },
                              contact,
                              onOpenThread,
                              expanded,
                            )
                      }
                    >
                      {contact
                        ? "대화 이어가기"
                        : row.eligible === false
                          ? "재연결 대기"
                          : locked
                            ? "이용권·비용 확인"
                            : "제안하기"}
                    </button>
                    {locked && !contact ? <small>채널당 1크레딧 · 168시간</small> : null}
                  </div>
                  {open && !locked ? (
                    <div id={`channel-${row.channel_id}`} className="discovery-expanded">
                      <ChannelDetail
                        channelId={row.channel_id}
                        ages={filters.ages}
                        gender={filters.gender}
                        analytics={analytics}
                        pplType={code}
                      />
                    </div>
                  ) : null}
                </DiscoveryRow>
              );
            })}
            {currentResults && !loading && !error && !rows.length ? (
              <EmptyState
                title="조건에 맞는 인플루언서가 없습니다"
                actions={
                  <button className="button quiet" onClick={reset}>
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
            loading={loading || waiting}
            onPage={goPage}
          />
        </div>
        {
          <ContextPanel
            open={filtersOpen}
            title="탐색 조건"
            onClose={() => setFiltersOpen(false)}
            autosave
          >
            <div id="discovery-filter-panel" className="discovery-filter-panel">
              <div className="discovery-filter-body">
                <FeeRangePicker
                  label="광고비"
                  live
                  value={{ min: filters.min, max: filters.max }}
                  resetLabel="전체"
                  onChange={(range) => update(range)}
                />
                {analytics ? (
                  <div className="discovery-target">
                    <span className="chip-label">타깃 연령 · 18세 이상</span>
                    <Chips
                      label="목표 연령"
                      options={AUDIENCE_AGE_OPTIONS}
                      values={filters.ages}
                      onChange={(ages) => updateTarget(ages, filters.gender)}
                    />
                    <Select
                      id="discovery-target-gender"
                      label="목표 성별"
                      value={filters.gender}
                      onChange={(gender) => updateTarget(filters.ages, gender)}
                      options={[
                        { value: "all", label: "전체" },
                        { value: "female", label: "여성" },
                        { value: "male", label: "남성" },
                      ]}
                    />
                  </div>
                ) : null}
                {wallet?.enabled ? (
                  <div className="discovery-numeric-filters">
                    {[
                      ["cpv", "CPV · 원"],
                      ["target_cpv", "타깃 CPV · 원"],
                      ["target_share", "타깃 비중 · %"],
                      ["subscriber", "구독자 · 명"],
                    ].map(([prefix, label]) => (
                      <fieldset key={prefix}>
                        <legend>{label}</legend>
                        {["min", "max"].map((edge) => (
                          <label key={edge}>
                            <span>{edge === "min" ? "최소" : "최대"}</span>
                            <input
                              type="number"
                              min={0}
                              max={prefix === "target_share" ? 100 : undefined}
                              step={prefix === "subscriber" ? 1 : "any"}
                              value={filters.ranges?.[`${prefix}_${edge}`] || ""}
                              disabled={prefix.startsWith("target_") && !target}
                              onChange={(e) =>
                                update({
                                  ranges: {
                                    ...filters.ranges,
                                    [`${prefix}_${edge}`]: e.target.value,
                                  },
                                })
                              }
                            />
                          </label>
                        ))}
                      </fieldset>
                    ))}
                  </div>
                ) : null}
                <label className="consent">
                  <input
                    className="check"
                    type="checkbox"
                    checked={filters.hideContacted}
                    onChange={(e) => update({ hideContacted: e.target.checked })}
                  />
                  <span>진행 중 제외</span>
                </label>
              </div>
            </div>
            <DiscoveryFilterSummary filters={filters} onReset={reset} />
            <button type="button" className="button quiet" onClick={reset}>
              검색 조건 초기화
            </button>
          </ContextPanel>
        }
      </div>
      {unlock ? (
        <UnlockDialog
          csrf={csrf}
          selection={unlock}
          onClose={closeUnlock}
          onUnlocked={() => {
            setUnlock(undefined);
            setRetry((v) => v + 1);
            setWalletRetry((v) => v + 1);
          }}
        />
      ) : null}
    </section>
  );
}
