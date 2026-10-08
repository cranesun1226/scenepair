import { CreatorWorkspace } from "@/products/creator/console";
import type { EntryParams } from "@/lib/product-routing";
export default async function Page({ searchParams }: { searchParams: Promise<EntryParams> }) {
  return <CreatorWorkspace params={await searchParams} tab="workspace" connecting />;
}
