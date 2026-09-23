export function MainFooter() {
  return <footer className="site-footer">
    <span>© {new Date().getFullYear()} Porturun</span>
    <nav aria-label="서비스 안내"><a href="/privacy">개인정보 처리 안내</a><a href="/terms">이용 안내</a></nav>
  </footer>;
}
