import Link from "next/link";
export default function NotFound() { return <main id="main" className="wrap inner-page"><h1 className="page-title">이 페이지는 찾을 수 없어요.</h1><p className="page-intro">주소를 확인하거나 처음부터 다시 시작해주세요.</p><Link href="/" className="button">메인으로 돌아가기</Link></main>; }
