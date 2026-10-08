import { ServiceLanding, type LandingContent } from "@/components/service-landing";
const content: LandingContent = {
  badge: "광고주",
  title: ["PPL 할 유튜버,", "단가 보고 고르세요"],
  lead: ["인플루언서가 직접 정한 PPL 단가를 비교하고,", "제안부터 협의까지 한곳에서."],
  navStart: "시작하기",
  story: {
    summary:
      "예시 화면: 인플루언서를 단가와 함께 탐색하고, 기획 PPL 1,500,000원으로 제안한 뒤 답장을 받아 채팅으로 협의하는 흐름",
    list: {
      title: "인플루언서 탐색",
      badge: "단가 공개",
      action: "제안하기",
      rows: [
        { initial: "자", tone: "amber", name: "자취 요리 채널", detail: "기획 PPL 80만원" },
        { initial: "뷰", tone: "rose", name: "뷰티 루틴 채널", detail: "기획 PPL 120만원" },
        { initial: "테", tone: "lime", name: "테크 리뷰 채널", detail: "기획 PPL 150만원" },
      ],
    },
    offer: {
      label: "보낼 제안",
      type: "기획 PPL",
      detail: "테크 리뷰 채널 · 1~3분",
      amount: 1500000,
      note: "인플루언서가 정한 단가",
    },
    toast: { title: "인플루언서가 답장했어요", detail: "테크 리뷰 채널 · 기획 PPL" },
    chat: {
      initial: "테",
      tone: "lime",
      name: "테크 리뷰 채널",
      them: "제안 감사합니다. 촬영 일정 맞춰볼까요?",
      mine: "좋아요, 제품은 이번 주에 보낼게요",
      status: "협의 중",
    },
  },
  split: {
    title: "단가 문의 메일은 그만,\n조건 보고 제안하세요.",
    usLabel: "포투런이 해요",
    us: [
      ["search", "단가가 보이는 탐색", "인플루언서가 등록한 PPL 형식별 단가를 비교해요"],
      ["chart", "채널 분석 보기", "이용권으로 허용된 채널 분석을 확인해요"],
      ["chat", "제안·협의 한곳에서", "보수·일정을 한 채팅방에서 정리해요"],
    ],
    meLabel: "브랜드는 이것만",
    me: ["예산 정하기", "채널 고르기", "제안 보내기"],
    note: "제작·보수·저작권 계약은 인플루언서와 직접 정해요.",
  },
  steps: [
    ["이메일로 가입", "인증번호로 바로 확인"],
    ["광고주 확인", "기업 정보와 로고 등록"],
    ["탐색·제안", "단가 보고 채널 선택"],
  ],
  stepsNext: "확인이 끝나면 인플루언서를 탐색하고 제안할 수 있어요",
  final: {
    title: "다음 PPL 채널,\n포투런에서 찾으세요",
    cta: "이메일로 시작하기",
  },
};
export function BusinessLanding({ notice }: { notice?: string }) {
  return <ServiceLanding role="business" content={content} notice={notice} />;
}
