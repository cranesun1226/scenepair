// YouTube Analytics 분류: https://developers.google.com/youtube/analytics/dimensions
type DimensionValue = string | number;
const normalize = (value: DimensionValue) => String(value).trim().replace(/_/g, "").toLowerCase();

const CONTENT_TYPES: Record<string, string> = {
  videoondemand: "일반 영상",
  shorts: "쇼츠",
  livestream: "라이브",
  story: "스토리",
  unspecified: "유형 미확인",
};
const GENDERS: Record<string, string> = {
  female: "여성",
  male: "남성",
  userspecified: "직접 지정",
};
const DEVICES: Record<string, string> = {
  desktop: "컴퓨터",
  mobile: "휴대전화",
  tablet: "태블릿",
  tv: "텔레비전",
  gameconsole: "게임 콘솔",
  automotive: "차량용 기기",
  wearable: "웨어러블 기기",
  unknownplatform: "기기 미확인",
};
const TRAFFIC_SOURCES: Record<string, string> = {
  advertising: "광고",
  annotation: "동영상 주석",
  campaigncard: "캠페인 카드",
  endscreen: "최종 화면",
  exturl: "외부 웹사이트·앱",
  hashtags: "해시태그",
  liveredirect: "다른 라이브에서 연결",
  nolinkembedded: "외부 사이트에 삽입된 영상",
  nolinkother: "직접 유입·경로 미확인",
  notification: "알림·이메일",
  playlist: "재생목록",
  productpage: "제품 페이지",
  promoted: "YouTube 프로모션",
  relatedvideo: "추천 동영상",
  shorts: "쇼츠 피드",
  soundpage: "쇼츠 사운드 페이지",
  subscriber: "홈·구독 피드",
  ytchannel: "채널 페이지",
  ytotherpage: "기타 YouTube 페이지",
  ytsearch: "YouTube 검색",
  videoremixes: "리믹스 영상",
  watchwith: "함께 시청 라이브",
};

export function contentTypeLabel(value: DimensionValue) {
  return CONTENT_TYPES[normalize(value)] || "유형 미확인";
}
export function genderLabel(value: DimensionValue) {
  return GENDERS[normalize(value)] || "성별 미확인";
}
export function deviceLabel(value: DimensionValue) {
  return DEVICES[normalize(value)] || "기기 미확인";
}
export function trafficSourceLabel(value: DimensionValue) {
  return TRAFFIC_SOURCES[normalize(value)] || "유입 경로 미확인";
}
export function ageGroupLabel(value: DimensionValue) {
  const age = /^age(13-17|18-24|25-34|35-44|45-54|55-64|65-)$/i.exec(String(value).trim())?.[1];
  return age ? (age === "65-" ? "65세 이상" : `${age.replace("-", "~")}세`) : "연령 미확인";
}

const regions = new Intl.DisplayNames(["ko"], { type: "region", fallback: "none" });
export function countryLabel(value: DimensionValue) {
  const code = String(value).trim().toUpperCase();
  if (!/^[A-Z]{2}$/.test(code) || code === "ZZ") return "국가 미확인";
  return regions.of(code) || "국가 미확인";
}
