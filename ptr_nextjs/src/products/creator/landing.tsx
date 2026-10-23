import { ServiceLanding, type LandingContent } from "@/components/service-landing";
const content: LandingContent = {
  badge: "인플루언서",
  title: ["PPL 영업,", "포투런에 맡기세요"],
  lead: ["PPL 하는 브랜드 찾기부터 제안·협의까지.", "단가는 내가 정해요."],
  navStart: "무료로 시작",
  story: {
    summary:
      "예시 화면: 광고주를 탐색하고, 내가 정한 기획 PPL 단가 1,500,000원으로 제안을 받고, 채팅으로 협의하는 흐름",
    list: {
      title: "광고주 탐색",
      badge: "PPL 사례 확인",
      action: "제안하기",
      rows: [
        { initial: "S", tone: "rose", name: "스킨케어 브랜드", detail: "최근 PPL 사례 ↗" },
        { initial: "K", tone: "amber", name: "간편식 브랜드", detail: "PPL 사례 ↗" },
        { initial: "G", tone: "green", name: "게이밍 기어", detail: "최근 PPL 사례 ↗" },
      ],
    },
    offer: {
      label: "내 PPL 단가",
      type: "기획 PPL",
      detail: "1~3분 광고 구간",
      amount: 1500000,
      note: "내가 정한 조건",
    },
    toast: { title: "새 PPL 제안이 도착했어요", detail: "스킨케어 브랜드 · 기획 PPL" },
    chat: {
      initial: "S",
      tone: "rose",
      name: "스킨케어 브랜드",
      them: "제안 잘 봤어요. 촬영 일정 맞춰볼까요?",
      mine: "좋아요, 다음 주 가능해요!",
      status: "협의 중",
    },
  },
  split: {
    title: "귀찮은 영업은 포투런이,\n콘텐츠는 내가.",
    usLabel: "포투런이 해요",
    us: [
      ["search", "PPL 하는 브랜드 찾기", "사람이 확인한 기업과 PPL 사례를 모아 둬요"],
      ["send", "제안 전달", "미가입 브랜드도 포투런이 접수해 연결을 추진해요"],
      ["chat", "협의 한곳에서", "보수·일정을 한 채팅방에서 이어가요"],
    ],
    meLabel: "나는 이것만",
    me: ["단가 정하기", "마음에 드는 제안 고르기", "영상 만들기"],
    note: "보수와 지급 조건은 광고주와 직접 정해요.",
  },
  steps: [
    ["카카오로 가입", "가입과 로그인을 한 번에"],
    ["YouTube 연결", "내 채널 정보를 불러와요"],
    ["단가 등록", "PPL 형식별로 정해요"],
  ],
  stepsNext: "이제 브랜드에 제안하고, 받은 제안에 답하면 돼요",
  final: {
    title: "다음 영상엔\nPPL을 넣어 보세요",
    cta: "무료로 시작하기",
  },
};
export function CreatorLanding({ notice, beta = false }: { notice?: string; beta?: boolean }) {
  return (
    <ServiceLanding
      role="creator"
      content={
        beta
          ? {
              ...content,
              badge: "인플루언서 · BETA",
              navStart: "둘러보기",
              steps: [
                ["광고주 탐색", "PPL 사례로 브랜드를 찾아요"],
                ["영상 검수", "가이드라인과 영상을 확인해요"],
                ["출시 알림", "채팅·채널 기능이 열리면 알려드려요"],
              ],
              stepsNext: "로그인 없이 시작해 보세요",
              final: { ...content.final, cta: "둘러보기" },
            }
          : content
      }
      beta={beta}
      notice={notice}
    />
  );
}
