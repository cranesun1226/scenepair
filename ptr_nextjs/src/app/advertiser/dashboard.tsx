"use client";

import { RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { getMe, type AuthMe } from "@/lib/auth";
import { SeedPreparationList } from "./seed/seed-preparation-list";

export function AdvertiserDashboard() {
  const router = useRouter();
  const [me, setMe] = useState<AuthMe | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    setError("");
    try {
      const result = await getMe();
      if (!result.authenticated) { router.replace("/login?return_to=/advertiser"); return; }
      if (result.status !== "ACTIVE" || !result.required_consents_current) { router.replace(result.next_path ?? "/account/restricted"); return; }
      setMe(result);
    } catch { setError("내 광고를 불러오지 못했어요. 연결을 확인하고 다시 시도해주세요."); }
  }, [router]);
  useEffect(() => { void load(); }, [load]);

  if (error) return <div className="seed-load-error" role="alert"><p>{error}</p><button className="button secondary" onClick={() => void load()}><RefreshCw aria-hidden="true" /> 다시 시도</button></div>;
  if (!me) return <p role="status">내 광고를 불러오는 중…</p>;
  return <SeedPreparationList billingEnabled={Boolean(me.advertiser_account?.seed_billing_enabled)} />;
}
