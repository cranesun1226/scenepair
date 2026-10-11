"use server";

import { revalidatePath } from "next/cache";
import { signupReturnTarget } from "./signup-routing";

export async function enterConsole(next: string) {
  const target = signupReturnTarget(next);
  revalidatePath("/", "layout");
  return target;
}
