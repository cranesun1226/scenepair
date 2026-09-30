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
    if (url.endsWith(".tsx") && url.includes("/src/")) return { format: "module", shortCircuit: true,
      source: swc.transformSync(readFileSync(new URL(url), "utf8"), { jsc: { parser: { syntax: "typescript", tsx: true }, transform: { react: { runtime: "automatic" } }, target: "es2022" }, module: { type: "es6" } }).code };
    return next(url, context);
  },
});
const { createElement } = await import("react");
const { renderToStaticMarkup } = await import("react-dom/server");
const { UnlinkedCompanyNotice } = await import("../src/components/unlinked-company-notice.tsx");
const { ProposalForm } = await import("../src/components/proposal-form.tsx");

test("미연결 기업의 조사 출처와 Porturun 접수·연결 흐름을 렌더링한다", () => {
  const markup = renderToStaticMarkup(createElement(UnlinkedCompanyNotice, { accountLinked: false }));
  assert.match(markup, /가입 계정 미연결 · 운영팀 조사/);
  assert.match(markup, /현재 협업 의사는 확인되지/);
  assert.match(markup, /Porturun이 접수·검토하고 기업 연결/);
  const proposal = renderToStaticMarkup(createElement(UnlinkedCompanyNotice, { accountLinked: false, proposal: true }));
  assert.match(proposal, /기업에 아직 전달된 것은 아니며/);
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
