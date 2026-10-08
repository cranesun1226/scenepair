"use client";

import { useEffect } from "react";

/**
 * 홈 소개 화면의 스크롤 등장, 모바일 고정 시작 버튼, 시작 버튼의 초점 이동을 연결한다.
 * 스크립트가 없어도 모든 내용은 보이고 시작 링크는 #start로 이동한다.
 */
export function LandingMotion() {
  useEffect(() => {
    const shell = document.querySelector<HTMLElement>("[data-landing]");
    const start = document.getElementById("start");
    if (!shell || !start) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const auth = start.querySelector(".home-auth");
    const entryStep = () => !auth || auth.getAttribute("data-step") === "entry";

    // 가입·로그인 상태는 HomeAuth 하나가 관리한다. 카카오가 준비되지 않았거나 이메일로 시작하는
    // 홈이면 다른 시작 버튼은 그 패널로 초점을 옮긴다.
    const focusStart = () => {
      const target =
        (entryStep()
          ? start.querySelector<HTMLElement>(
              ".kakao-button:not(:disabled), input[type='email']:not(:disabled)",
            )
          : start.querySelector<HTMLElement>("#home-auth-title")) || start;
      start.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "center" });
      target.focus({ preventScroll: true });
    };
    const onClick = (event: MouseEvent) => {
      if (event.defaultPrevented || event.button !== 0) return;
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const trigger = (event.target as Element | null)?.closest<HTMLElement>(
        "a[href='#start'], [data-landing-kakao]",
      );
      if (!trigger || !shell.contains(trigger)) return;
      event.preventDefault();
      // 카카오로 시작하는 홈은 모든 시작 버튼이 같은 카카오 로그인·가입 요청을 보낸다.
      if (entryStep()) {
        const kakao = start.querySelector<HTMLButtonElement>(".kakao-button[type='submit']");
        if (kakao && !kakao.disabled) {
          kakao.click();
          return;
        }
      }
      focusStart();
    };
    shell.addEventListener("click", onClick);

    // 첫 화면 아래 요소만 등장시킨다. 이미 보이는 내용은 숨겼다가 다시 그리지 않는다.
    const revealer = reduce
      ? null
      : new IntersectionObserver(
          (entries, observer) => {
            for (const entry of entries) {
              if (!entry.isIntersecting) continue;
              entry.target.setAttribute("data-reveal", "shown");
              observer.unobserve(entry.target);
            }
          },
          { rootMargin: "0px 0px -8% 0px" },
        );
    if (revealer) {
      for (const element of shell.querySelectorAll<HTMLElement>("[data-reveal]")) {
        if (element.getBoundingClientRect().top <= window.innerHeight) continue;
        element.setAttribute("data-reveal", "pending");
        revealer.observe(element);
      }
    }

    // 고정 시작 버튼은 첫 화면의 시작 버튼·마지막 안내·푸터가 보이지 않을 때만 띄운다.
    const sticky = shell.querySelector<HTMLElement>("[data-landing-sticky]");
    const blockers = new Map<Element, boolean>();
    const syncSticky = () => {
      if (!sticky) return;
      const visible = entryStep() && ![...blockers.values()].some(Boolean);
      sticky.dataset.visible = String(visible);
      sticky.inert = !visible;
    };
    const watcher = new IntersectionObserver((entries) => {
      for (const entry of entries) blockers.set(entry.target, entry.isIntersecting);
      syncSticky();
    });
    for (const element of [
      start,
      shell.querySelector("[data-landing-final]"),
      shell.querySelector(".site-footer"),
    ]) {
      if (!element) continue;
      blockers.set(element, true);
      watcher.observe(element);
    }
    const stepWatcher = new MutationObserver(syncSticky);
    if (auth) stepWatcher.observe(auth, { attributes: true, attributeFilter: ["data-step"] });

    return () => {
      shell.removeEventListener("click", onClick);
      revealer?.disconnect();
      watcher.disconnect();
      stepWatcher.disconnect();
    };
  }, []);
  return null;
}
