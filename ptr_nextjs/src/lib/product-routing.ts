import { scenePairPath, splitScenePairPath } from "./scenepair-routes.ts";

export type Product = "creator" | "advertiser";
export type EntryParams = Record<string, string | undefined>;

export function productQuery(params: EntryParams) {
  const search = new URLSearchParams(
    Object.entries(params).filter(
      (entry): entry is [string, string] =>
        typeof entry[1] === "string" && !["next", "auth", "select", "tab"].includes(entry[0]),
    ),
  );
  return search.size ? `?${search}` : "";
}

const TABS = {
  creator: {
    review: "/console/review",
    home: "/console",
    workspace: "/console/chat",
    market: "/console/discover",
    channel: "/console/channels",
    settings: "/settings",
  },
  advertiser: {
    review: "/console/review",
    workspace: "/console",
    creators: "/console/discover",
    company: "/console/company",
    credits: "/console/credits",
    settings: "/settings",
  },
} as const;

export function productForSurface(surface: string): Product | null {
  return surface === "influencer" ? "creator" : surface === "advertiser" ? "advertiser" : null;
}

export function productTabPath(product: Product, tab: string): string {
  const paths: Record<string, string> = TABS[product];
  return Object.hasOwn(paths, tab) ? paths[tab] : "/console";
}

export function productPathTab(product: Product, path: string): string | undefined {
  return Object.entries(TABS[product]).find(([, value]) => value === path)?.[0];
}

/** 홈 이전에 발송한 인플루언서 대화 링크(`/console?thread=`, `/?thread=`)는 계속 채팅으로 연다. */
export function productLocationTab(product: Product, url: URL): string | undefined {
  const { pathname } = splitScenePairPath(url.pathname);
  if (
    product === "creator" &&
    ["/", "/console"].includes(pathname) &&
    url.searchParams.has("thread")
  )
    return "workspace";
  return productPathTab(product, pathname);
}

export function productPagePath(product: Product, path: string): string | null {
  if (["/", "/login", "/signup", "/onboarding"].includes(path) || productPathTab(product, path))
    return `/product-surfaces/${product}${path === "/" ? "" : path}`;
  if (product === "creator" && path === "/onboarding/channel")
    return `/product-surfaces/creator${path}`;
  return null;
}

export function productReturnTarget(product: Product, value?: string | null): string {
  if (
    typeof value !== "string" ||
    !value ||
    value.length > 500 ||
    /[\\\r\n]|%(?:5c|0a|0d)/i.test(value) ||
    !value.startsWith("/") ||
    value.startsWith("//")
  )
    return "/console";
  let url: URL;
  try {
    url = new URL(value, "https://porturun.invalid");
  } catch {
    return "/console";
  }
  if (url.origin !== "https://porturun.invalid") return "/console";
  if (
    !productPathTab(product, url.pathname) &&
    ![
      "/onboarding",
      ...(product === "creator" ? ["/onboarding/channel", "/connect"] : ["/payments/return"]),
    ].includes(url.pathname)
  )
    return "/console";
  if (url.pathname === "/onboarding/channel" && product !== "creator") return "/console";
  url.searchParams.delete("notice");
  url.hash = "";
  return url.pathname + url.search;
}

export function writeProductTab(url: URL, product: Product, tab: string, routeProduct?: Product) {
  const { pathname } = splitScenePairPath(url.pathname);
  if (pathname === "/" || pathname === "/connect") url.searchParams.set("tab", tab);
  else {
    const path = productTabPath(product, tab);
    url.pathname = routeProduct ? scenePairPath(routeProduct, path) : path;
    url.searchParams.delete("tab");
  }
}
