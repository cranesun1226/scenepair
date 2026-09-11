import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "개인정보 수집·이용 동의" };
export default function PersonalDataPage() { return <main id="main" className="wrap legal-page"><h1 className="page-title">개인정보 수집·이용 동의</h1><p>시행일 2026년 9월 11일 · 버전 2026-09-11.v2</p><h2>수집 항목</h2><p>카카오 앱 단위 회원번호, 포투런 표시 이름, 동의 이력, 서비스 이용 기록을 수집합니다. 카카오 이메일, 닉네임, 프로필 사진, 전화번호는 수집하지 않습니다.</p><h2>이용 목적</h2><p>카카오 계정 기반 본인 식별, 광고주 계정 제공, 제품 등록과 진행 상태 관리, 보안 및 장애 대응에 이용합니다.</p><h2>보유 기간</h2><p>회원 탈퇴 처리 완료 시까지 보관합니다. 포투런 탈퇴 수락 또는 카카오 계정 탈퇴 확인 후 기본 24시간 안에 개인정보를 정리합니다. 삭제 작업의 경합과 재실행을 막기 위한 카카오 회원번호의 일방향 확인값은 데이터 정리 완료 후 최대 24시간 동안 제한 보관할 수 있습니다.</p><h2>카카오 연결 해제</h2><p>카카오 서비스 연결만 해제한 경우 기존 계정 보호를 위해 이용을 중지하고 같은 카카오 계정의 재연결을 최대 30일 동안 기다립니다. 카카오 계정 탈퇴는 포투런 탈퇴로 처리합니다.</p><h2>동의 거부</h2><p>동의를 거부할 수 있으나 필수 정보 수집·이용에 동의하지 않으면 광고주 계정을 만들 수 없습니다.</p><Link className="text-link" href="/signup">가입 화면으로 돌아가기</Link></main>; }
