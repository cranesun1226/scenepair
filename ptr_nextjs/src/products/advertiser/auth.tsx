import { redirect } from "next/navigation";
import { HomeAuth } from "@/components/home-auth";
import { EnrollmentLayout } from "@/components/enrollment-layout";
import { needsSignupCompletion, signupCompletionUrl } from "@/lib/signup-routing";
import { SURFACE_URLS } from "@/lib/surface";
import { productReturnTarget, type EntryParams } from "@/lib/product-routing";
import { productSession } from "./session";
import { unifiedAuthEnabled } from "@/lib/auth-config";
import { BusinessConsole } from "@/components/console-entry";

export async function AdvertiserAuth({ params }: { params: EntryParams }) {
  const me = await productSession();
  const next = productReturnTarget("advertiser", params.next);
  if (me?.user) redirect(needsSignupCompletion(me) ? signupCompletionUrl(next) : next);
  if (!unifiedAuthEnabled())
    return (
      <BusinessConsole
        initialSession={me || undefined}
        mainHomeUrl={SURFACE_URLS.advertiser}
        notice={params.notice}
      />
    );
  return (
    <main id="main" className="console-entry">
      <div className="console-entry-body">
        <EnrollmentLayout
          role="business"
          step={0}
          headline={["우리 회사의 PPL,", "조건 보고 시작해요"]}
          lead="담당자 계정으로 로그인하고 광고주 정보를 등록하세요."
        >
          <HomeAuth
            fixedRole="business"
            notice={params.notice}
            next={next}
            alternateServiceUrl={SURFACE_URLS.influencer}
          />
        </EnrollmentLayout>
      </div>
    </main>
  );
}
