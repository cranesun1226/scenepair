import type { Product } from "./product-routing";

export const scenePairRoutes = process.env.NEXT_PUBLIC_SCENEPAIR_ROUTES === "true";

export function splitScenePairPath(pathname: string): {
  product: Product | null;
  pathname: string;
} {
  if (scenePairRoutes) {
    const match = /^\/(advertiser|influencer)(?=\/|$)/.exec(pathname);
    if (match) {
      return {
        product: match[1] === "advertiser" ? "advertiser" : "creator",
        pathname: pathname.slice(match[0].length) || "/",
      };
    }
  }
  return { product: null, pathname };
}

export function scenePairPath(product: Product, path = "/"): string {
  if (!scenePairRoutes) return path;
  const prefix = product === "creator" ? "/influencer" : "/advertiser";
  return path === "/" ? prefix : prefix + path;
}
