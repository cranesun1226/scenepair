import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "개인정보 수집·이용 동의" };
export default function PersonalDataPage() { return <main id="main" className="wrap legal-page"><h1 className="page-title">개인정보 수집·이용 동의</h1><p>시행일 2026년 9월 9일 · 버전 2026-09-09.v1</p><h2>수집 항목</h2><p>카카오 앱 단위 회원번호, 포투런 표시 이름, 동의 이력, 서비스 이용 기록을 수집합니다. 카카오 이메일, 닉네임, 프로필 사진, 전화번호는 수집하지 않습니다.</p><h2>이용 목적</h2><p>카카오 계정 기반 본인 식별, 광고주 계정 제공, 제품 등록과 진행 상태 관리, 보안 및 장애 대응에 이용합니다.</p><h2>보유 기간</h2><p>회원 탈퇴 처리 완료 시까지 보관합니다. 탈퇴 수락 후 기본 24시간 안에 개인정보를 정리하며, 연결 해제 및 장애 대응에 필요한 최소 정보는 안내된 제한 기간 동안 별도 보호할 수 있습니다.</p><h2>동의 거부</h2><p>동의를 거부할 수 있으나 필수 정보 수집·이용에 동의하지 않으면 광고주 계정을 만들 수 없습니다.</p><Link className="text-link" href="/signup">가입 화면으로 돌아가기</Link></main>; }
