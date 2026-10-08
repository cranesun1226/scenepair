import { AdvertiserAuth } from "@/products/advertiser/auth";
import type { EntryParams } from "@/lib/product-routing";
export default async function Page({ searchParams }: { searchParams: Promise<EntryParams> }) {
  return <AdvertiserAuth params={await searchParams} />;
}
