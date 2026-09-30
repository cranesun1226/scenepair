import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync, existsSync } from "node:fs";
import { registerHooks, createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { proposalDeliveryConsent } from "../src/lib/proposal-routing.ts";
const swc = createRequire(import.meta.url)("next/dist/build/swc");
const hook = registerHooks({
  resolve(specifier, context, next) {
    if (specifier.startsWith("@/")) {
      const base = new URL("../src/" + specifier.slice(2), import.meta.url).href;
      return next(base + (existsSync(fileURLToPath(base + ".tsx")) ? ".tsx" : ".ts"), context);
    }
    if (specifier.startsWith(".") && context.parentURL?.includes("/src/")) {
      for (const extension of [".tsx", ".ts"]) {
        const url = new URL(specifier + extension, context.parentURL);
        if (existsSync(fileURLToPath(url))) return next(url.href, context);
      }
    }
    return next(specifier, context);
  },
  load(url, context, next) {
    if (url.endsWith("/legal-content.json")) return { format: "module", shortCircuit: true, source: "export default " + readFileSync(new URL(url), "utf8") };
    if (url.endsWith(".tsx") && url.includes("/src/")) return { format: "module", shortCircuit: true,
      source: swc.transformSync(readFileSync(new URL(url), "utf8"), { jsc: { parser: { syntax: "typescript", tsx: true }, transform: { react: { runtime: "automatic" } }, target: "es2022" }, module: { type: "es6" } }).code };
    return next(url, context);
  },
});
const { createElement } = await import("react");
const { renderToStaticMarkup } = await import("react-dom/server");
const { UnlinkedCompanyNotice, UnlinkedCompanyBadge, AdvertiserDirectoryNotice } = await import("../src/components/unlinked-company-notice.tsx");
const { ProposalForm } = await import("../src/components/proposal-form.tsx");
const { LegalSignup } = await import("../src/components/legal-signup.tsx");
const { RequiredLegalForm, RequiredLegalNotice } = await import("../src/components/legal-required.tsx");
const { missingSignupDocuments, signupAcceptances } = await import("../src/lib/legal.ts");

test("미연결 기업의 조사 출처와 Porturun 접수·연결 흐름을 렌더링한다", () => {
  const markup = renderToStaticMarkup(createElement(UnlinkedCompanyNotice, { accountLinked: false }));
  assert.match(markup, /가입 계정 미연결 · 운영팀 조사/);
  assert.match(markup, /현재 협업 의사는 확인되지/);
  assert.match(markup, /Porturun이 접수·검토하고 기업 연결/);
  const proposal = renderToStaticMarkup(createElement(UnlinkedCompanyNotice, { accountLinked: false, proposal: true }));
  assert.match(proposal, /접수는 기업 전달을 뜻하지 않으며/);
  assert.match(proposal, /현재 협업 의사는 확인되지/);
  assert.match(proposal, /가입·회신·협업을 보장하지/);
  for (const accountLinked of [true, undefined]) assert.equal(renderToStaticMarkup(createElement(UnlinkedCompanyNotice, { accountLinked })), "");
});

test("실제 역제안 폼은 운영 접수 동의와 버튼을 표시하고 가입 회사 동작을 보존한다", () => {
  const base = { side: "creator", csrf: "synthetic", channelId: "synthetic", onChanged: async () => {}, onOpenThread: () => {} };
  const external = renderToStaticMarkup(createElement(ProposalForm, { ...base, accountLinked: false }));
  assert.match(external, /가입 계정 미연결/);
  assert.match(external, /Porturun이 제안 내용과 공개 채널 정보를 검토/);
  assert.match(external, /역제안 보내기/);
  assert.match(external, /type="checkbox"/);
  const member = renderToStaticMarkup(createElement(ProposalForm, { ...base, accountLinked: true }));
  assert.doesNotMatch(member, /가입 계정 미연결/);
  assert.match(member, /제안 내용과 공개 채널 정보를 이 기업에 전달하는 데 동의합니다/);
  assert.match(member, /역제안 보내기/);
  const business = renderToStaticMarkup(createElement(ProposalForm, { ...base, side: "business", accountLinked: false }));
  assert.doesNotMatch(business, /가입 계정 미연결/);
  assert.match(business, /제안 보내기/);
  assert.equal(proposalDeliveryConsent(undefined), proposalDeliveryConsent(true));
});
test.after(() => hook.deregister());

// 목록에 고지를 반복하지 않아도 미연결 상태와 제안 직전의 안내는 유지된다.
test("카드는 짧은 운영 표지를 쓰고 공통 설명에 접수와 연결 의미를 남긴다", () => {
  const badge = renderToStaticMarkup(createElement(UnlinkedCompanyBadge, { accountLinked: false }));
  assert.match(badge, /운영팀 등록/);
  assert.match(badge, /계정 미연결/);
  assert.doesNotMatch(badge, /협업 의사|접수·검토/);
  const notice = renderToStaticMarkup(createElement(AdvertiserDirectoryNotice));
  assert.match(notice, /현재 협업 의사는 확인되지/);
  assert.match(notice, /Porturun이 접수·검토하고 기업 연결/);
  for (const accountLinked of [true, undefined]) assert.equal(renderToStaticMarkup(createElement(UnlinkedCompanyBadge, { accountLinked })), "");
});

test("약관만 갱신된 기존 계정은 연령·선택 동의를 다시 수락하지 않는다", () => {
  const state = { required: ["terms"], analytics_consent: false, analytics_allowed: false };
  const documents = missingSignupDocuments(state.required);
  assert.deepEqual(documents, ["terms"]);
  assert.deepEqual(Object.keys(signupAcceptances(documents)), ["terms"]);
  const markup = renderToStaticMarkup(createElement(RequiredLegalForm, { csrf: "synthetic", state, onChanged() {} }));
  assert.match(markup, /terms_accepted/);
  assert.doesNotMatch(markup, /age_confirmed|name="analytics"/);
  assert.doesNotMatch(markup, /checked=""/);
  const signup = renderToStaticMarkup(createElement(LegalSignup));
  assert.match(signup, /age_confirmed/);
  assert.match(signup, /terms_accepted/);
  assert.doesNotMatch(signup, /checked=""/);
  const complete = renderToStaticMarkup(createElement(RequiredLegalNotice, { csrf: "synthetic", state: { ...state, required: [] }, onChanged() {} }));
  assert.equal(complete, "");
});
