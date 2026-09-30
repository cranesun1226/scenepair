import { UNLINKED_COMPANY_LABEL, UNLINKED_COMPANY_NOTICE, UNLINKED_PROPOSAL_NOTICE } from "../lib/proposal-routing";

export function AdvertiserDirectoryNotice() {
  return <p className="advertiser-directory-notice">운영팀 등록 기업도 함께 보여드립니다. 가입 계정이 미연결된 기업의 현재 협업 의사는 확인되지 않았으며, 역제안은 Porturun이 접수·검토하고 기업 연결을 추진합니다.</p>;
}

export function UnlinkedCompanyBadge({ accountLinked }: { accountLinked?: boolean }) {
  if (accountLinked !== false) return null;
  return <span className="advertiser-operations-badge" aria-label="운영팀 등록 · 가입 계정 미연결">운영팀 등록<span> · 계정 미연결</span></span>;
}

export function UnlinkedCompanyNotice({ accountLinked, proposal = false }: { accountLinked?: boolean; proposal?: boolean }) {
  if (accountLinked !== false) return null;
  return <div className="small-muted unlinked-company-notice">
    <p><strong>{UNLINKED_COMPANY_LABEL}</strong></p>
    <p>{proposal ? UNLINKED_PROPOSAL_NOTICE : UNLINKED_COMPANY_NOTICE}</p>
  </div>;
}
