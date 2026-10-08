import { redirect } from "next/navigation";
import { HomeAuth } from "@/components/home-auth";
import { EnrollmentLayout } from "@/components/enrollment-layout";
import { needsSignupCompletion, signupCompletionUrl } from "@/lib/signup-routing";
import { SURFACE_URLS } from "@/lib/surface";
import { productReturnTarget, type EntryParams } from "@/lib/product-routing";
import { productSession } from "./session";
import { unifiedAuthEnabled } from "@/lib/auth-config";
import { CreatorConsole } from "@/components/console-entry";

export async function CreatorAuth({ params }: { params: EntryParams }) {
  const me = await productSession();
  const next = productReturnTarget("creator", params.next);
  if (me?.user) redirect(needsSignupCompletion(me) ? signupCompletionUrl(next) : next);
  if (!unifiedAuthEnabled())
    return (
      <CreatorConsole
        initialSession={me || undefined}
        mainHomeUrl={SURFACE_URLS.influencer}
        notice={params.notice}
      />
    );
  return (
    <main id="main" className="console-entry">
      <div className="console-entry-body">
        <EnrollmentLayout
          role="creator"
          step={0}
          headline={["내 채널의 협업,", "포투런에서 시작해요"]}
          lead="카카오로 로그인하고 YouTube 채널을 연결하세요."
        >
          <HomeAuth
            fixedRole="creator"
            notice={params.notice}
            next={next}
            alternateServiceUrl={SURFACE_URLS.advertiser}
          />
        </EnrollmentLayout>
      </div>
    </main>
  );
}
