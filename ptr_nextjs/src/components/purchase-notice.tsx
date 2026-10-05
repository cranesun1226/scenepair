import { legalContent } from "@/lib/legal";
import { BusinessIdentity } from "./business-identity";
export function PurchaseNotice({
  checked,
  onChange,
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
}) {
  return (
    <div className="purchase-notice">
      <p className="small-muted">
        1크레딧 1,000원(부가세 포함), 채널당 168시간입니다. 충전금은 만료되지 않고, 미사용 크레딧은
        원화로 환불합니다. 사용한 이용권의 단순 변심 환불은 법령상 제한 요건을 충족하는 범위에서
        제외하며 미공급·중복결제 등 법정 반환 권리는 유지됩니다.
      </p>
      <details>
        <summary>제공 범위·상품 예시 확인</summary>
        {legalContent.documents.purchase.sections.map((s) => (
          <div key={s.title}>
            <strong>{s.title}</strong>
            {s.paragraphs.map((p) => (
              <p key={p}>{p}</p>
            ))}
          </div>
        ))}
        <a href="/pricing" target="_blank" rel="noreferrer">
          전체 상품·환불 안내
        </a>
      </details>
      <label>
        <input
          className="check"
          type="checkbox"
          checked={checked}
          onChange={(e) => onChange(e.target.checked)}
        />{" "}
        상품 예시와 비용·기간·환불 조건을 확인했습니다. 이용권 사용 시 즉시 공급이 시작됩니다.
      </label>
      <BusinessIdentity />
    </div>
  );
}
