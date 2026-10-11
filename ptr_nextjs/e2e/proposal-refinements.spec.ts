import { expect, test, type Page } from "@playwright/test";
import type { InquiryContext } from "../src/lib/matching-api";
import { businessLogin, businessUrl } from "./qa";

async function openBusinessProposal(page: Page) {
  await businessLogin(page);
  const context: InquiryContext = {
    channel_id: "aaaaaaaa-aaaa-4aaa-aaaa-aaaaaaaaaaaa",
    advertiser_id: "bbbbbbbb-bbbb-4bbb-bbbb-bbbbbbbbbbbb",
    company_name: "합성 광고주",
    company_website: "",
    channel_title: "금액 검증 합성 채널",
    channel_youtube_id: "",
    ppl_type: "SIMPLE",
    ppl_type_label: "단순 노출",
    reference_price: 500000,
  };
  await page.route("**/api/business/inquiries/resolve/?*", (route) =>
    route.fulfill({ json: { context, thread: null } }),
  );
  await page.route(`**/api/business/creators/${context.channel_id}/`, (route) =>
    route.fulfill({ json: { creator: { prices: [{ ppl_type: "SIMPLE", price: 500000 }] } } }),
  );
  const sent: Record<string, unknown>[] = [];
  await page.route("**/api/business/offers/propose/", (route) => {
    sent.push(route.request().postDataJSON());
    // Observe the submitted contract without creating an offer or a financial record.
    return route.fulfill({
      status: 400,
      json: { error: "VALIDATION_ERROR", detail: "합성 전송값 확인 완료" },
    });
  });
  const url = new URL(businessUrl);
  url.searchParams.set("tab", "workspace");
  url.searchParams.set(
    "thread",
    `draft:${encodeURIComponent(JSON.stringify({ channel_id: context.channel_id, ppl_type: "SIMPLE" }))}`,
  );
  await page.goto(url.href);
  const form = page.locator(".inquiry-chat .proposal-form");
  const minimum = form.getByRole("spinbutton", { name: "제안 보수 최소", exact: true });
  const maximum = form.getByRole("spinbutton", { name: "제안 보수 최대", exact: true });
  const send = form.getByRole("button", { name: "제안 보내기", exact: true });
  await expect(send).toBeEnabled();
  await expect(minimum).toHaveValue("500000");
  await expect(maximum).toHaveValue("500000");
  return { form, minimum, maximum, send, sent };
}

test("잘못된 제안 금액은 이전 유효 금액으로 전송되지 않고 입력 내용도 보호한다", async ({
  page,
}) => {
  const { form, minimum, maximum, send, sent } = await openBusinessProposal(page);
  // This is the only edit so navigation protection must observe the invalid local draft.
  await maximum.fill("100000");
  await page.getByRole("button", { name: "조건 미정 문의하기", exact: true }).click();
  const unsaved = page.getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true });
  await expect(unsaved).toBeVisible();
  await unsaved.getByRole("button", { name: "계속 작성", exact: true }).click();
  await expect(maximum).toHaveValue("100000");

  const message = form.getByRole("textbox", { name: "제안 메시지", exact: true });
  await expect(message).toHaveAccessibleDescription(/소개할 제품·서비스와 협업 목적/);
  await message.fill("합성 제품 체험 콘텐츠 제안입니다.");
  await send.click();
  await expect(maximum).toBeFocused();
  await expect(maximum).toHaveAttribute("aria-invalid", "true");
  await expect(maximum).toHaveAccessibleDescription("최대 금액은 최소 금액 이상이어야 합니다.");
  await expect(minimum).toHaveValue("500000");
  expect(sent).toHaveLength(0);

  // Submit while the field still has focus: the new displayed draft has not committed on blur.
  await maximum.fill("750000");
  await form.locator("form").evaluate((node: HTMLFormElement) => node.requestSubmit());
  await expect(form.getByRole("alert")).toHaveText("합성 전송값 확인 완료");
  expect(sent).toHaveLength(1);
  expect(sent[0]).toMatchObject({
    proposed_fee_min: 500000,
    proposed_fee_max: 750000,
    business_note: "합성 제품 체험 콘텐츠 제안입니다.",
  });
  await expect(maximum).toHaveAttribute("aria-invalid", "false");
  await expect(maximum).toHaveValue("750000");
});

test("제안 보수의 최소 금액은 필수이며 최대 제한 없음은 빈 값 그대로 전송한다", async ({
  page,
}) => {
  const { form, minimum, maximum, send, sent } = await openBusinessProposal(page);
  await form.getByRole("textbox", { name: "제안 메시지", exact: true }).fill("합성 협업 제안");
  await minimum.fill("");
  await send.click();
  await expect(minimum).toBeFocused();
  await expect(minimum).toHaveAttribute("aria-invalid", "true");
  await expect(minimum).toHaveAccessibleDescription("제안 보수 최소 금액을 입력해 주세요.");
  expect(sent).toHaveLength(0);

  await minimum.fill("600000");
  await maximum.fill("");
  await form.locator("form").evaluate((node: HTMLFormElement) => node.requestSubmit());
  await expect(form.getByRole("alert")).toHaveText("합성 전송값 확인 완료");
  expect(sent).toHaveLength(1);
  expect(sent[0]).toMatchObject({ proposed_fee_min: 600000, proposed_fee_max: null });
  await expect(minimum).toHaveValue("600000");
  await expect(maximum).toHaveValue("");
});
