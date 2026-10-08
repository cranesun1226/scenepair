import { AdvertiserWorkspace } from "@/products/advertiser/console";
import type { EntryParams } from "@/lib/product-routing";
export default async function Page({ searchParams }: { searchParams: Promise<EntryParams> }) {
  return <AdvertiserWorkspace params={await searchParams} tab="settings" />;
}
