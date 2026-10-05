import { LegalDocument } from "@/components/legal-document";
import { publicPageMetadata } from "@/lib/site";
export const metadata = publicPageMetadata(
  "개인정보처리방침 | 포투런",
  "포투런 개인정보처리방침",
  "/privacy",
);
export default function Page() {
  return <LegalDocument document="privacy" />;
}
