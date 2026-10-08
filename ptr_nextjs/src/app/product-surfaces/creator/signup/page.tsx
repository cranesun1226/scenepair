import { CreatorAuth } from "@/products/creator/auth";
import type { EntryParams } from "@/lib/product-routing";
export default async function Page({ searchParams }: { searchParams: Promise<EntryParams> }) {
  return <CreatorAuth params={await searchParams} />;
}
