"use server";

import { revalidatePath } from "next/cache";
import { signupReturnTarget } from "./signup-routing";

/** 이전 사전 조회를 폐기하고 같은 역할의 서버 검증 화면으로 이동할 주소를 돌려준다. */
export async function enterConsole(next: string) {
  const target = signupReturnTarget(next);
  revalidatePath("/", "layout");
  return target;
}
