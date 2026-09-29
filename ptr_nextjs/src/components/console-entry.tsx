"use client";

import dynamic from "next/dynamic";
import type { BusinessSession } from "@/lib/matching-api";
import type { CreatorSession } from "@/lib/creator-api";
import { SessionLoading } from "./app-shell";

const Business = dynamic(() => import("./business-app").then(m => m.BusinessApp), { loading: () => <SessionLoading label="광고주 콘솔을 불러오고 있습니다…" /> });
const Creator = dynamic(() => import("./creator-app").then(m => m.CreatorApp), { loading: () => <SessionLoading label="인플루언서 콘솔을 불러오고 있습니다…" /> });

export function BusinessConsole(props: { initialSession?: BusinessSession; initialTab?: string; notice?: string; mainHomeUrl: string }) {
  return <Business {...props} />;
}

export function CreatorConsole(props: { initialSession?: CreatorSession; initialTab?: string; initialChannelTab?: string; notice?: string; mainHomeUrl: string; connecting?: boolean }) {
  return <Creator {...props} />;
}
