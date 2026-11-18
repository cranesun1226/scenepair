import type { Product } from "./product-routing";

export function splitScenePairPath(pathname: string): {
  product: Product | null;
  pathname: string;
} {
  const match = /^\/(advertiser|influencer)(?=\/|$)/.exec(pathname);
  if (match) {
    return {
      product: match[1] === "advertiser" ? "advertiser" : "creator",
      pathname: pathname.slice(match[0].length) || "/",
    };
  }
  return { product: null, pathname };
}

export function scenePairPath(product: Product, path = "/"): string {
  const prefix = product === "creator" ? "/influencer" : "/advertiser";
  return path === "/" ? prefix : prefix + path;
}
