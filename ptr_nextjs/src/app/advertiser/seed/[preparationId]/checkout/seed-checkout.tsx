"use client";

import { AlertCircle, ArrowLeft, CheckCircle2, Clock3, FlaskConical, LoaderCircle, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";

import { createEnrollmentQuote, createSeedOrder, formatWon, type EnrollmentQuote } from "@/lib/billing";
import { ApiError } from "@/lib/api";
import { getSeedPreparation, type SeedPreparation } from "@/lib/seed";

const confirmationLabels = {
  facts: "소재와 제품 정보가 맞습니다.",
  rights: "이미지·브랜드·사이트 자료를 사용할 권리가 있습니다.",
  amount_and_cancel: "소재당 금액과 주문 전체 취소 조건을 확인했습니다.",
  future_visibility: "향후 실제 참가 시 경쟁군에 제품과 집행 소재가 공개될 수 있음을 확인했습니다.",
  test_only: "실제 청구·광고 집행 없는 테스트이며 7일 후 자동 취소될 수 있음을 확인했습니다.",
};

type ConfirmationKey = keyof typeof confirmationLabels;
const emptyConfirmations = { facts: false, rights: false, amount_and_cancel: false, future_visibility: false, test_only: false };

export function SeedCheckout({ preparationId }: { preparationId: string }) {
  const router = useRouter();
  const [preparation, setPreparation] = useState<SeedPreparation | null>(null);
  const [quote, setQuote] = useState<EnrollmentQuote | null>(null);
  const [confirmations, setConfirmations] = useState(emptyConfirmations);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError("");
    setQuote(null);
    setConfirmations(emptyConfirmations);
    try {
      const detail = await getSeedPreparation(preparationId);
      if (!detail.preparation.can_enroll || !detail.preparation.active_batch) {
        throw new ApiError("현재 준비 상태에서는 테스트 참가 신청을 시작할 수 없어요.", 409, detail.preparation.enrollment_block_reason);
      }
      setPreparation(detail.preparation);
      const nextQuote = await createEnrollmentQuote(preparationId, detail.preparation.active_batch.id);
      setQuote(nextQuote);
      setConfirmations(emptyConfirmations);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        router.replace(`/login?return_to=${encodeURIComponent(`/advertiser/seed/${preparationId}/checkout`)}`);
        return;
      }
      setError(caught instanceof Error ? caught.message : "참가 조건을 불러오지 못했어요.");
    }
  }, [preparationId, router]);

  useEffect(() => { void load(); }, [load]);
  const allConfirmed = useMemo(() => Object.values(confirmations).every(Boolean), [confirmations]);

  async function submit() {
    if (!quote || !allConfirmed) return;
    setBusy(true); setError("");
    try {
      const order = await createSeedOrder(quote, confirmations);
      router.push(`/advertiser/seed/orders/${order.id}/pay`);
    } catch (caught) {
      if (caught instanceof ApiError && ["QUOTE_EXPIRED", "QUOTE_STALE", "VERSION_CONFLICT", "NOTICE_STALE"].includes(caught.code)) {
        setConfirmations(emptyConfirmations);
        await load();
        setError("준비 내용이나 참가 조건이 바뀌어 새 견적을 불러왔어요. 내용을 다시 확인해주세요.");
      } else {
        setError(caught instanceof Error ? caught.message : "주문을 만들지 못했어요.");
      }
    } finally { setBusy(false); }
  }

  if (!preparation || !quote) return <><Link className="seed-back" href={`/advertiser/seed/${preparationId}`}><ArrowLeft /> Seed 준비로 돌아가기</Link>{error ? <section className="billing-load-error" role="alert"><AlertCircle /><h1>참가 신청을 시작하지 못했어요</h1><p>{error}</p><button className="button secondary" onClick={() => void load()}>다시 확인</button></section> : <div className="billing-loading" role="status"><LoaderCircle className="spin" /> 참가 조건과 승인 소재를 확인하고 있어요…</div>}</>;

  const assets = new Map(preparation.active_batch?.items.map(item => [item.slot, item.content_url]));
  return <>
    <Link className="seed-back" href={`/advertiser/seed/${preparationId}`}><ArrowLeft /> Seed 준비로 돌아가기</Link>
    <header className="billing-heading"><span><FlaskConical /> TEST ENROLLMENT</span><h1>승인한 소재로<br />테스트 참가를 신청하세요.</h1><p>실제 청구나 광고 집행 없이 참가 계약과 광고비 처리 흐름을 확인합니다.</p></header>
    <div className="test-payment-banner"><FlaskConical /><div><strong>테스트 결제 · 실제 청구 없음</strong><p>결제와 환급 기록은 테스트 환경에만 남고 실제 카드 청구와 광고 집행은 발생하지 않습니다.</p></div></div>
    <div className="checkout-layout"><div className="checkout-main">
      <section className="billing-card"><div className="billing-section-heading"><span>01</span><div><h2>제품과 참가 소재</h2><p>{quote.snapshot.product.provider_name} · {new URL(quote.snapshot.product.url).hostname}</p></div></div><div className="checkout-product"><strong>{quote.snapshot.product.name}</strong><span>{quote.snapshot.cohort.name} · Seed v{quote.snapshot.cohort.version}</span></div><div className="checkout-assets">{quote.snapshot.items.map(item => <article key={item.slot}><button type="button" onClick={() => window.open(assets.get(item.slot), "_blank", "noopener,noreferrer")} aria-label={`승인 소재 ${item.slot} 크게 보기`}><img src={assets.get(item.slot)} alt={`승인 소재 ${item.slot}: ${item.payload.copy?.headline ?? "광고 이미지"}`} /></button><div><span>승인 소재 {item.slot}</span><strong>{item.payload.copy?.headline}</strong><p>{item.payload.copy?.primary_text}</p><small>{formatWon(item.amount)} 예약 예정</small></div></article>)}</div><p className="asset-zoom-hint">이미지를 선택하면 1440×1800 원본을 새 창에서 확인할 수 있습니다.</p></section>
      <section className="billing-card"><div className="billing-section-heading"><span>02</span><div><h2>참가 조건 확인</h2><p>체크한 내용은 이 주문의 계약 스냅샷으로 보존됩니다.</p></div></div><div className="enrollment-conditions"><p><Clock3 /> 참가 대기는 결제 확인 후 최대 7일이며 만료되면 주문 전체가 자동 취소됩니다.</p><p><ShieldCheck /> 부분 취소는 지원하지 않으며 승인 소재 {quote.snapshot.item_count}개를 함께 취소합니다.</p><p><CheckCircle2 /> 이 계약은 Meta 광고 생성이나 자동 집행을 승인하지 않습니다.</p></div><fieldset className="billing-confirmations"><legend className="sr-only">필수 참가 조건</legend>{Object.entries(confirmationLabels).map(([key, label]) => <label key={key}><input type="checkbox" checked={confirmations[key as ConfirmationKey]} onChange={event => setConfirmations(current => ({ ...current, [key]: event.target.checked }))} /><span>{label}</span></label>)}</fieldset></section>
    </div><aside className="checkout-summary"><span>서버 확정 견적</span><h2>테스트 결제 합계</h2><dl><div><dt>소재 {quote.snapshot.item_count}개</dt><dd>{formatWon(quote.snapshot.total_amount)}</dd></div><div><dt>서비스 수수료</dt><dd>0원</dd></div><div className="total"><dt>합계</dt><dd>{formatWon(quote.snapshot.total_amount)}</dd></div></dl><p>견적 만료 {new Intl.DateTimeFormat("ko-KR", { hour: "2-digit", minute: "2-digit" }).format(new Date(quote.expires_at))}</p>{error && <p className="error" role="alert">{error}</p>}<button className="button full" onClick={() => void submit()} disabled={!allConfirmed || busy}>{busy ? "계약 사본을 확인하는 중…" : "동의하고 주문 만들기"}</button><small>주문을 만든 뒤 테스트 카드 결제 화면으로 이동합니다.</small></aside></div>
  </>;
}
