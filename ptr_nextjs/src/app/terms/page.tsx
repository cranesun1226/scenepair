import { LegalDocument } from "@/components/legal-document";
import { publicPageMetadata } from "@/lib/site";
export const metadata = publicPageMetadata("이용약관 | 포투런", "포투런 이용약관", "/terms");
export default function Page() {
  return <LegalDocument document="terms" />;
}
