"use client";

import { useEffect, useRef, useState, type CSSProperties } from "react";
import { LandingIcon } from "./landing-parts";

export type StoryTone = "lime" | "rose" | "amber" | "green";
export type StoryRow = { initial: string; tone: StoryTone; name: string; detail: string };
export type Story = {
  /** 보조기기가 읽는 예시 화면 요약. */
  summary: string;
  list: { title: string; badge: string; action: string; rows: StoryRow[] };
  offer: { label: string; type: string; detail: string; amount: number; note: string };
  toast: { title: string; detail: string };
  chat: {
    initial: string;
    tone: StoryTone;
    name: string;
    them: string;
    mine: string;
    status: string;
  };
};

const DIGITS = ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9"];
const delay = (seconds: number) => ({ "--story-delay": `${seconds}s` }) as CSSProperties;

/** 숫자마다 0부터 목표 자리까지 굴린다. 동작 감소 설정에서는 처음부터 목표값을 보인다. */
function Odometer({ value, start }: { value: number; start: number }) {
  const chars = [...value.toLocaleString("ko-KR")];
  return (
    <span className="landing-odometer" style={delay(start)}>
      {chars.map((char, index) =>
        /\d/.test(char) ? (
          <span
            key={index}
            className="landing-odometer-digit"
            style={
              {
                "--digit": char,
                "--digit-order": chars.slice(0, index).filter((c) => /\d/.test(c)).length,
              } as CSSProperties
            }
          >
            <span>
              {DIGITS.map((digit) => (
                <span key={digit}>{digit}</span>
              ))}
            </span>
          </span>
        ) : (
          <span key={index}>{char}</span>
        ),
      )}
    </span>
  );
}

/** 첫 화면 예시. 5초 안에 한 번 재생하고 다시 보기로만 반복한다. */
export function LandingStory({ story }: { story: Story }) {
  const [run, setRun] = useState(0);
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const element = root.current;
    const area = element?.closest<HTMLElement>("[data-landing-hero]");
    if (
      !element ||
      !area ||
      !window.matchMedia("(pointer: fine)").matches ||
      window.matchMedia("(prefers-reduced-motion: reduce)").matches
    )
      return;
    let frame = 0;
    const clamp = (value: number) => Math.max(-1, Math.min(1, value)).toFixed(3);
    const move = (event: PointerEvent) => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const box = element.getBoundingClientRect();
        element.style.setProperty("--story-x", clamp((event.clientX - box.left) / box.width - 0.5));
        element.style.setProperty("--story-y", clamp((event.clientY - box.top) / box.height - 0.5));
      });
    };
    area.addEventListener("pointermove", move, { passive: true });
    return () => {
      cancelAnimationFrame(frame);
      area.removeEventListener("pointermove", move);
    };
  }, []);

  return (
    <div className="landing-story" ref={root}>
      <div className="landing-story-meta">
        <button
          type="button"
          className="landing-story-replay"
          aria-label="예시 화면 다시 보기"
          onClick={() => setRun((value) => value + 1)}
        >
          <LandingIcon name="replay" />
          다시 보기
        </button>
        <span className="landing-story-tag" aria-hidden="true">
          예시 화면
        </span>
      </div>
      <div key={run} className="landing-story-stage" role="img" aria-label={story.summary}>
        <div className="landing-story-layer landing-story-layer--list">
          <div className="landing-story-card landing-story-list" style={delay(0.05)}>
            <p className="landing-story-list-head">
              <b>{story.list.title}</b>
              <span>{story.list.badge}</span>
            </p>
            {story.list.rows.map((row) => (
              <div key={row.name} className="landing-story-row">
                <span className="landing-story-avatar" data-tone={row.tone}>
                  {row.initial}
                </span>
                <span className="landing-story-row-text">
                  <b>{row.name}</b>
                  <small>{row.detail}</small>
                </span>
                <span className="landing-story-pill">{story.list.action}</span>
              </div>
            ))}
          </div>
        </div>
        <div className="landing-story-layer landing-story-layer--offer">
          <div className="landing-story-card landing-story-offer" style={delay(0.45)}>
            <p className="landing-story-offer-head">
              <b>{story.offer.label}</b>
              <span>{story.offer.type}</span>
            </p>
            <p className="landing-story-offer-detail">{story.offer.detail}</p>
            <p className="landing-story-amount">
              <Odometer value={story.offer.amount} start={0.75} />
              <small>원</small>
            </p>
            <p className="landing-story-note">{story.offer.note}</p>
          </div>
        </div>
        <div className="landing-story-layer landing-story-layer--chat">
          <div className="landing-story-card landing-story-chat" style={delay(2.1)}>
            <p className="landing-story-who">
              <span className="landing-story-avatar" data-tone={story.chat.tone}>
                {story.chat.initial}
              </span>
              {story.chat.name}
            </p>
            <p className="landing-story-bubble" style={delay(2.5)}>
              {story.chat.them}
            </p>
            <p className="landing-story-bubble landing-story-bubble--mine" style={delay(3.1)}>
              {story.chat.mine}
            </p>
            <p className="landing-story-status" style={delay(3.6)}>
              {story.chat.status}
            </p>
          </div>
        </div>
        <div className="landing-story-layer landing-story-layer--toast">
          <div className="landing-story-toast" style={delay(1.5)}>
            <span className="landing-story-bell">
              <LandingIcon name="bell" />
            </span>
            <span>
              <b>{story.toast.title}</b>
              <small>{story.toast.detail}</small>
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}
