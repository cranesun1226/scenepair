export const UNLINKED_COMPANY_LABEL = "가입 계정 미연결 · 운영팀 조사";
export const UNLINKED_COMPANY_NOTICE = "기업의 현재 협업 의사는 확인되지 않았습니다. 역제안은 Porturun이 접수·검토하고 기업 연결을 추진합니다.";
export const UNLINKED_PROPOSAL_NOTICE = "현재 협업 의사는 확인되지 않은 기업입니다. Porturun이 제안을 접수·검토하고 기업 연결을 추진합니다. 접수는 기업 전달을 뜻하지 않으며 가입·회신·협업을 보장하지 않습니다.";

export function creatorProposalAction(deliveryAvailable?: boolean): string {
  return deliveryAvailable === true ? "역제안 보내기" : "포투런에 제안 접수";
}

export function proposalDeliveryConsent(deliveryAvailable?: boolean): string {
  return deliveryAvailable === true
    ? "제안 내용과 공개 채널 정보를 이 기업에 전달하는 데 동의합니다."
    : "Porturun이 제안 내용과 공개 채널 정보를 검토하고 이 기업에 전달하는 데 동의합니다.";
}
