"use client";
import { createContext } from "react";
/** 이미 조회한 채널만 사용해 청크 대기 중의 조건부 컨트롤을 맞춘다. */
export const ConsoleLoadingContext = createContext({ proposalChannelPicker: false });
