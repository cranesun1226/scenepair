import { CreatorHome } from "@/products/creator/home";
import type { EntryParams } from "@/lib/product-routing";
export default async function Page({ searchParams }: { searchParams: Promise<EntryParams> }) {
  return <CreatorHome params={await searchParams} />;
}

export { productHomeMetadata as generateMetadata } from "@/products/creator/home";
