export type CollaborationCheck = {
  status: "checking" | "ready" | "error";
  eligible?: boolean;
};

export type CollaborationGate = "connect" | "checking" | "eligible" | "setup" | "error";

/** 연결 채널의 확인이 끝나고 참여 가능한 프로필이 있을 때만 지원·역제안을 허용한다. */
export function collaborationGate(
  connectedChannelCount: number,
  checks: readonly CollaborationCheck[],
): CollaborationGate {
  if (connectedChannelCount === 0) return "connect";
  if (checks.length < connectedChannelCount || checks.some(check => check.status === "checking")) return "checking";
  if (checks.some(check => check.status === "ready" && check.eligible === true)) return "eligible";
  if (checks.some(check => check.status === "error")) return "error";
  return "setup";
}
