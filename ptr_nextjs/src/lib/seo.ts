import type { MetadataRoute } from "next";

// 공개 문서는 메인 도메인에 모으고, 광고주 홈은 별도 검색 진입점으로 둔다.
export const PUBLIC_DOCUMENT_PATHS = ["/pricing", "/terms", "/privacy"] as const;

export function publicSitemap(origin: string, mainOrigin: string): MetadataRoute.Sitemap {
  const isMain = new URL(origin).origin === new URL(mainOrigin).origin;
  return ["/", ...(isMain ? PUBLIC_DOCUMENT_PATHS : [])].map((path) => ({
    url: new URL(path, origin).toString(),
  }));
}

export function publicRobots(origin: string): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      // 로그인·가입과 공개 문서는 수집을 허용해 noindex·canonical을 읽게 한다.
      // 인증이 필요한 화면은 접근 권한과 noindex를 별도로 유지한다.
      disallow: ["/api/", "/admin/", "/console", "/settings", "/onboarding", "/product-surfaces/"],
    },
    sitemap: new URL("/sitemap.xml", origin).toString(),
  };
}

export function homeStructuredData(origin: string, mainOrigin: string, operatorName: string) {
  const organizationId = new URL("/#organization", mainOrigin).toString();
  return {
    "@context": "https://schema.org",
    "@graph": [
      {
        "@type": "Organization",
        "@id": organizationId,
        name: "포투런",
        alternateName: "Porturun",
        legalName: operatorName,
        url: new URL("/", mainOrigin).toString(),
        logo: new URL("/brand/porturun-logo.png", mainOrigin).toString(),
      },
      {
        "@type": "WebSite",
        "@id": new URL("/#website", origin).toString(),
        name: "포투런",
        alternateName: "Porturun",
        url: new URL("/", origin).toString(),
        inLanguage: "ko-KR",
        publisher: { "@id": organizationId },
      },
    ],
  };
}

export function serializeStructuredData(value: unknown): string {
  return JSON.stringify(value).replace(/</g, "\\u003c");
}

// 공개 문서의 영구 이전만 캐시한다. 인증·콘솔·쿼리가 있는 진입은 기존 임시 이동을 유지한다.
export function legacyPublicRedirectStatus(path: string): 307 | 308 {
  const url = new URL(path, "https://porturun.invalid");
  return !url.search && ["/", ...PUBLIC_DOCUMENT_PATHS].some((value) => value === url.pathname)
    ? 308
    : 307;
}
