import {
  UNLINKED_COMPANY_LABEL,
  UNLINKED_COMPANY_NOTICE,
  UNLINKED_PROPOSAL_NOTICE,
} from "../lib/proposal-routing";

export function UnlinkedCompanyNotice({
  accountLinked,
  proposal = false,
}: {
  accountLinked?: boolean;
  proposal?: boolean;
}) {
  if (accountLinked !== false) return null;
  return (
    <div className="small-muted unlinked-company-notice">
      <p>
        <strong>{UNLINKED_COMPANY_LABEL}</strong>
      </p>
      <p>{proposal ? UNLINKED_PROPOSAL_NOTICE : UNLINKED_COMPANY_NOTICE}</p>
    </div>
  );
}
