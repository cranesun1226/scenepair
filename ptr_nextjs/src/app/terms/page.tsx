import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "서비스 이용약관" };
export default function TermsPage() { return <main id="main" className="wrap legal-page"><h1 className="page-title">서비스 이용약관</h1><p>시행일 2026년 9월 9일 · 버전 2026-09-09.v1</p><h2>서비스의 범위</h2><p>포투런은 광고주가 제품을 등록하고 운영팀의 검토 결과를 확인할 수 있는 서비스를 제공합니다. 제품 등록만으로 광고가 자동 집행되거나 비용이 청구되지 않습니다.</p><h2>이용자의 책임</h2><p>이용자는 본인이 관리 권한을 가진 제품 정보만 등록해야 하며 타인의 권리를 침해하거나 불법적인 내용을 제출해서는 안 됩니다.</p><h2>서비스 이용 제한</h2><p>운영팀은 서비스 안전과 정책 준수를 위해 제품을 검토하거나 이용을 제한할 수 있습니다. 진행 중인 외부 광고가 있다면 실제 매체의 중지 확인이 별도로 필요합니다.</p><h2>탈퇴</h2><p>탈퇴가 수락되면 계정과 소유 제품은 즉시 비공개 처리되며 개인정보는 개인정보 처리방침에 따라 정리됩니다.</p><Link className="text-link" href="/signup">가입 화면으로 돌아가기</Link></main>; }
