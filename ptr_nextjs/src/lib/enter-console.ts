"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { signupReturnTarget } from "./signup-routing";

/** 같은 역할 화면을 최신 서버 세션으로 열고 이전 사전 조회도 폐기한다. */
export async function enterConsole(next: string) {
  const target = signupReturnTarget(next);
  revalidatePath("/", "layout");
  redirect(target);
}
