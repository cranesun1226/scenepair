"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import dynamic from "next/dynamic";
import { AppShell, useBfcacheReload } from "./app-shell";
import { useUrlTab } from "./use-url-tab";
import { BetaContext } from "./beta-context";
import { BetaInterest } from "./beta-interest";
import { DiscoverySummaryProvider } from "./discovery-summary-provider";
import { HomeLoading } from "./console-loading";
import { AdvertiserDiscoveryLoading } from "./advertiser-discovery-loading";
import { Modal } from "./ui";
import { scenePairPath } from "@/lib/scenepair-routes";
import type { Product } from "@/lib/product-routing";
import "@/app/beta.css";

const CreatorHome = dynamic(() => import("./creator-home").then((m) => m.CreatorHome), {
  loading: HomeLoading,
});
const CompanyList = dynamic(() => import("./company-list").then((m) => m.CompanyList), {
  loading: AdvertiserDiscoveryLoading,
});
const VideoReviewWorkspace = dynamic(() =>
  import("./video-review").then((m) => m.VideoReviewWorkspace),
);
const LABELS: Record<string, string> = {
  workspace: "채팅",
  proposal: "광고주에게 제안하기",
  channel: "채널 연결·관리",
  review: "AI 영상 검수",
  settings: "로그인·계정 기능",
  notify: "서비스 출시",
};
const SCOPE = "public-beta-v1";

function BetaFeature({ feature, onBrowse }: { feature: string; onBrowse?: () => void }) {
  return (
    <section className="beta-feature">
      <span className="beta-badge">BETA · 준비 중</span>
      <h2>
        {LABELS[feature] || "이 기능"}
        {feature === "notify" ? " 소식을 받아보세요" : " · 준비 중이에요"}
      </h2>

      <BetaInterest />
      {onBrowse ? (
        <button className="button quiet" type="button" onClick={onBrowse}>
          둘러보기 계속하기
        </button>
      ) : null}
    </section>
  );
}

export function BetaWorkspace({
  initialTab,
  initialSearch = "",
  routeProduct,
}: {
  initialTab: string;
  initialSearch?: string;
  routeProduct?: Product;
}) {
  const router = useRouter();
  const rolePath = (path: string) => (routeProduct ? scenePairPath(routeProduct, path) : path);
  const scenePairHome = routeProduct && rolePath("/");
  const [tab, setTab] = useUrlTab(
    "tab",
    ["review", "home", "market", "workspace", "channel", "settings"],
    "review",
    { product: "creator", routeProduct, initial: initialTab, pruneSelections: "creator" },
  );
  const [feature, setFeature] = useState("");
  useBfcacheReload();
  const openFeature = (value: string) => setFeature(value);
  const select = (value: string) => {
    setFeature("");
    setTab(value);
  };
  return (
    <BetaContext value={openFeature}>
      <DiscoverySummaryProvider scope={SCOPE} initialSearch={initialSearch}>
        <AppShell
          mainHomeUrl={scenePairHome ?? ""}
          scenePair={
            scenePairHome
              ? {
                  home: scenePairHome,
                  role: routeProduct === "advertiser" ? "business" : "creator",
                }
              : undefined
          }
          chrome={{
            role: "creator",
            userName: "둘러보는 중",
            busy: false,
            onLogout: () => {},
            preview: true,
            navigation: { value: tab, onChange: select },
          }}
        >
          <div className="beta-console-banner">
            <div>
              <span className="beta-badge">BETA</span>
              <span>
                공개 베타
                {routeProduct && (routeProduct === "advertiser" ? " · 광고주" : " · 인플루언서")}
              </span>
            </div>
          </div>
          {tab === "home" ? (
            <CreatorHome
              csrf={SCOPE}
              channels={[]}
              channelsReady
              chats={[]}
              onOpenThread={() => openFeature("workspace")}
              onOpenAdvertiser={(id, propose) => {
                if (propose) openFeature("proposal");
                else
                  router.push(rolePath(`/console/discover?advertiser=${encodeURIComponent(id)}`));
              }}
              onMarket={() => select("market")}
              onConfigureChannel={() => openFeature("channel")}
              onConnectChannel={() => openFeature("channel")}
            />
          ) : tab === "market" ? (
            <CompanyList
              csrf={SCOPE}
              channels={[]}
              onChanged={async () => {}}
              onOpenThread={() => openFeature("workspace")}
              onConnectChannel={() => openFeature("channel")}
              onConfigureChannel={() => openFeature("channel")}
            />
          ) : tab === "review" ? (
            <VideoReviewWorkspace side="creator" csrf="" guest />
          ) : (
            <BetaFeature key={tab} feature={tab} onBrowse={() => select("home")} />
          )}
          {feature ? (
            <Modal
              title={feature === "notify" ? "출시 알림 받기" : "베타 기능 안내"}
              onClose={() => setFeature("")}
            >
              <BetaFeature feature={feature} onBrowse={() => setFeature("")} />
            </Modal>
          ) : null}
        </AppShell>
      </DiscoverySummaryProvider>
    </BetaContext>
  );
}
