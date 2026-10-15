import { expect, test, type Page } from "@playwright/test";
import { businessLogin, creatorLogin, businessUrl, creatorUrl } from "./qa";
import type { Offer } from "../src/lib/matching-api";

async function enter(page: Page, side: "business" | "creator", offer: Offer) {
  const root = side === "business" ? businessUrl : creatorUrl;
  await page.goto(`${root}/console${side === "creator" ? "/chat" : ""}?thread=offer:${offer.id}`);
  await expect(page.getByRole("region", { name: "채팅방", exact: true })).toBeVisible();
  await expect(page.locator(".management-context")).toHaveCount(1);
  const panel = page.getByRole("dialog", { name: "협업 관리", exact: true });
  if ((page.viewportSize()?.width || 1440) < 921 && !(await panel.isVisible()))
    await page.getByRole("button", { name: "협업 관리", exact: true }).click();
  await expect(panel.getByRole("tab", { name: "진행", exact: true })).toBeVisible();
  return panel;
}

for (const side of ["business", "creator"] as const) {
  test(`${side}: 진행·조건·일정에서 자료를 직접 열고 한 번에 돌아온다`, async ({ page }) => {
    test.setTimeout(120_000);
    await (side === "business" ? businessLogin(page) : creatorLogin(page));
    const root = side === "business" ? businessUrl : creatorUrl;
    const prefix = side === "business" ? "business" : "matching";
    const { offers } = (await (await page.request.get(`${root}/api/${prefix}/offers/`)).json()) as {
      offers: Offer[];
    };
    const source = offers.find((row) => row.channel_title === "QA 초안 수정 · 의견 반영")!;
    expect(source).toBeTruthy();
    let panel = await enter(page, side, source);
    await panel.getByRole("button", { name: /제작 가이드 · v1/ }).click();
    const guide = page.getByRole("dialog", { name: "제작 가이드", exact: true });
    await expect(guide.getByText("제품 사용 경험", { exact: true })).toBeVisible();
    await expect(guide.getByText("QA 기획안", { exact: true })).toHaveCount(0);
    await guide.getByRole("button", { name: "협업 정보로 돌아가기" }).click();
    await panel.getByRole("button", { name: /기획안 · v1/ }).click();
    const submission = page.getByRole("dialog", { name: "제작물·검수 의견", exact: true });
    await expect(submission.getByText("QA 기획안", { exact: true })).toBeVisible();
    await expect(submission.getByText("제품 사용 경험", { exact: true })).toHaveCount(0);
    await submission.getByText("구간별 검수 의견 1개", { exact: true }).click();
    await expect(
      submission.getByText("인트로를 짧게 구성해 주세요.", { exact: true }),
    ).toBeVisible();
    await submission.getByRole("button", { name: "협업 정보로 돌아가기" }).click();
    await panel.getByRole("tab", { name: "조건", exact: true }).click();
    await expect(panel.getByText("유튜브 영상 1건", { exact: true })).toBeVisible();
    await panel.getByText("계약·광고 표시 안내", { exact: true }).click();
    await expect(panel.getByText(/법정대리인 동의/)).toBeVisible();
    await panel.getByRole("tab", { name: "일정", exact: true }).click();
    await panel.getByRole("button", { name: "일정 제안", exact: true }).click();
    const schedule = page.getByRole("region", { name: "일정 제안", exact: true });
    await expect(schedule.getByRole("textbox", { name: "초안 제출", exact: true })).toBeVisible();
    await schedule.getByRole("button", { name: "← 뒤로", exact: true }).click();
    await expect(panel.getByRole("tab", { name: "일정", exact: true })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await expect(page.getByRole("button", { name: "대화 관리", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "대화 더보기", exact: true })).toHaveCount(0);
    expect(await panel.evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
    await page.screenshot({ path: test.info().outputPath(`${side}-simplified-panel.png`) });
    if ((page.viewportSize()?.width || 1440) < 921)
      await panel.getByRole("button", { name: "협업 관리 닫기", exact: true }).click();
    await page.getByRole("button", { name: "자료", exact: true }).click();
    await page.getByRole("tab", { name: "링크", exact: true }).click();
    await page.getByRole("button", { name: "제출 기록 보기", exact: true }).first().click();
    await page.getByRole("button", { name: "자료로 돌아가기", exact: true }).click();
    await expect(page.getByRole("tab", { name: "링크", exact: true })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await page.getByRole("button", { name: "자료 닫기", exact: true }).click();

    // Each lifecycle's entry action must open the matching task or terms tab, without submitting it.
    for (const offer of offers.filter((row) => row.member_ready && row.status !== "DRAFT")) {
      const resolved = await (
        await page.request.get(
          `${root}/api/${prefix}/chat-sessions/resolve/?thread=offer:${offer.id}`,
        )
      ).json();
      if (!resolved.session_id) continue;
      await test.step(offer.channel_title, async () => {
        panel = await enter(page, side, offer);
        const action = panel.locator(".workspace-next-action .button");
        if (await action.count()) {
          await action.click();
          await expect(page.locator(".chat-detail-panel[open]")).toBeVisible();
          const changeTerms = panel.getByRole("button", { name: "조건 다시 제안", exact: true });
          if (await changeTerms.isVisible()) {
            await changeTerms.click();
            const terms = page.getByRole("region", { name: "최종 조건 다시 제안", exact: true });
            await expect(
              terms.getByRole("textbox", { name: "거래 조건", exact: true }),
            ).toBeVisible();
            await terms.getByRole("button", { name: "← 뒤로", exact: true }).click();
            await expect(panel.getByRole("tab", { name: "조건", exact: true })).toHaveAttribute(
              "aria-selected",
              "true",
            );
          }

          const back = page.getByRole("button", { name: "협업 정보로 돌아가기", exact: true });
          if (await back.isVisible()) {
            // Exercise every non-mutating disclosure in the task view.
            for (const detail of await page.locator(".chat-detail-panel[open] details").all()) {
              if ((await detail.getAttribute("open")) === null)
                await detail.locator(":scope > summary").click();
            }
            await back.click();
          }
        }
      });
    }
  });
}

test("문의도 제안·관리 화면을 따로 열고 작성 중 이탈을 보호한다", async ({ page }) => {
  await creatorLogin(page);
  const session = await (await page.request.get(`${creatorUrl}/api/auth/me/`)).json();
  const { advertisers } = await (
    await page.request.get(`${creatorUrl}/api/matching/advertisers/`)
  ).json();
  const advertiser = advertisers.find((row: { name: string }) => row.name === "QA 승인 광고주");
  const { inquiries } = await (
    await page.request.get(`${creatorUrl}/api/matching/inquiries/`)
  ).json();
  let thread = inquiries.find(
    (row: { open: boolean; company_name: string }) =>
      row.open && row.company_name === advertiser.name,
  );
  if (!thread) {
    const { offers } = await (await page.request.get(`${creatorUrl}/api/matching/offers/`)).json();
    const completed = offers.find(
      (row: Offer) =>
        ["DECLINED", "WITHDRAWN", "EXPIRED"].includes(row.status) &&
        row.member_ready &&
        row.channel_youtube_id?.startsWith("qa-collaboration-"),
    );
    expect(completed).toBeTruthy();
    const { channels } = await (await page.request.get(`${creatorUrl}/api/channels/`)).json();
    const channel = channels.find(
      (row: { metadata: { title?: string } }) => row.metadata.title === completed.channel_title,
    );
    expect(channel).toBeTruthy();
    const response = await page.request.post(`${creatorUrl}/api/matching/inquiries/start/`, {
      headers: { "X-CSRFToken": session.csrf_token },
      data: {
        channel_id: channel.id,
        advertiser_id: advertiser.id,
        ppl_type: "PLANNED",
        text: "합성 계정의 패널 흐름 확인",
        client_key: crypto.randomUUID(),
      },
    });
    expect(response.ok(), await response.text()).toBe(true);
    thread = (await response.json()).thread;
    expect(thread.kind).toBe("inquiry");
  }
  await page.goto(`${creatorUrl}/console/chat?thread=inquiry:${thread.id}`);
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeVisible();
  if ((page.viewportSize()?.width || 1440) < 921)
    await page.getByRole("button", { name: "협업 관리", exact: true }).click();
  const panel = page.getByRole("dialog", { name: "협업 관리", exact: true });
  await panel.getByRole("button", { name: "협업 조건 제안", exact: true }).click();
  const proposal = page.getByRole("dialog", { name: "협업 조건 제안", exact: true });
  const idea = proposal.getByLabel("콘텐츠 아이디어", { exact: true });
  await idea.fill("작성 중인 합성 제안");
  await proposal.getByRole("button", { name: "협업 정보로 돌아가기", exact: true }).click();
  const protection = page.getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true });
  await protection.getByRole("button", { name: "계속 작성", exact: true }).click();
  await expect(idea).toHaveValue("작성 중인 합성 제안");
  await proposal.getByRole("button", { name: "협업 정보로 돌아가기", exact: true }).click();
  await protection.getByRole("button", { name: "변경 버리기", exact: true }).click();
  await expect(page.getByRole("button", { name: "대화 관리", exact: true })).toHaveCount(0);
  await panel.getByRole("button", { name: "문의 종료", exact: true }).click();
  await page.getByRole("button", { name: "계속 협의", exact: true }).click();
  await expect(page.getByRole("button", { name: "대화 더보기", exact: true })).toHaveCount(0);
});
