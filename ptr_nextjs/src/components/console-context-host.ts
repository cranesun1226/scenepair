"use client";

import { createContext } from "react";

/** 앱 셸의 우측 슬롯. 반응형 전환에도 portal 대상과 폼 DOM은 유지한다. */
export const ConsoleContextHost = createContext<HTMLElement | null | undefined>(undefined);
