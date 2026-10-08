import { AdvertiserHome } from "@/products/advertiser/home";
import type { EntryParams } from "@/lib/product-routing";
export default async function Page({ searchParams }: { searchParams: Promise<EntryParams> }) {
  return <AdvertiserHome params={await searchParams} />;
}

export { productHomeMetadata as generateMetadata } from "@/products/advertiser/home";
