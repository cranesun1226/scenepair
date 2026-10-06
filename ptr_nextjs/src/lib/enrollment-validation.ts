import type { InvalidEvent } from "react";

/** Keep native validity checks while rendering enrollment errors in the product UI. */
export function enrollmentValidation(event: InvalidEvent<HTMLFormElement>): string | null {
  if (event.defaultPrevented || !(event.target instanceof HTMLInputElement)) return null;
  event.preventDefault();
  const input = event.target;
  const first = event.currentTarget.querySelector<HTMLInputElement>("input:invalid");
  if (first?.type !== "file") first?.focus();
  if (input.type === "email") return "올바른 이메일 주소를 입력해 주세요.";
  if (input.type === "url") return "https://로 시작하는 사이트 주소를 입력해 주세요.";
  if (input.name === "password")
    return input.validity.tooShort
      ? `비밀번호를 ${input.minLength}자 이상 입력해 주세요.`
      : "비밀번호를 입력해 주세요.";
  if (input.name === "email_code") return "6자리 이메일 인증번호를 입력해 주세요.";
  return "필수 항목을 입력해 주세요.";
}
