import type { Offer } from "@/lib/matching-api";
import { offerFeeLines } from "@/lib/chat-presentation";

export function OfferFeeSummary({ offer }: { offer: Offer }) {
  return (
    <>
      {offer.status !== "CONFIRMED" && !offer.final_terms ? (
        <p className="small-muted">보수 협의 중</p>
      ) : null}
      <dl className="chat-fee-summary">
        {offerFeeLines(offer).map((line) => (
          <div key={line.label}>
            <dt>{line.label}</dt>
            <dd>{line.value}</dd>
          </div>
        ))}
      </dl>
    </>
  );
}
