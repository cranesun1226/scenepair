"use client";

import { createContext, useContext } from "react";

export const BetaContext = createContext<((feature: string) => void) | null>(null);
export const useBetaPreview = () => useContext(BetaContext);
