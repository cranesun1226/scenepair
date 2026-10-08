import { legalContent } from "@/lib/legal";
import { homeStructuredData, serializeStructuredData } from "@/lib/seo";
import { SURFACE_URLS } from "@/lib/surface";

export function HomeStructuredData({ origin }: { origin: string }) {
  return (
    <script
      type="application/ld+json"
      dangerouslySetInnerHTML={{
        __html: serializeStructuredData(
          homeStructuredData(origin, SURFACE_URLS.main, legalContent.operator.name),
        ),
      }}
    />
  );
}
