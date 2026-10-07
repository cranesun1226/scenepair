"use client";

import { useEffect, useId, useRef, useState, type CSSProperties } from "react";
import { PPL_TYPES } from "@/lib/matching-options";
import { LandingIcon, revealOrder } from "./landing-parts";
import type { StoryTone } from "./landing-story";

const PPL_HINTS: Record<string, string> = {
  BRANDED: "영상 전체가 브랜드 이야기",
  PLANNED: "1~3분 광고 구간",
  SIMPLE: "30초~1분 노출",
  SHORTS: "쇼츠 한 편",
};
const AMOUNTS = [
  100000, 200000, 300000, 500000, 700000, 1000000, 1500000, 2000000, 3000000, 5000000, 7000000,
  10000000,
];
// 열 배가 되는 구간마다 같은 폭을 배정한다.
const PRICE_AMOUNTS = [
  ...[100000, 1000000, 10000000].flatMap((unit) =>
    Array.from({ length: 9 }, (_, index) => unit * (index + 1)),
  ),
  100000000,
];
// 광고주 데모의 가상 채널. 실제 채널·단가가 아니며 화면에도 예시로 표시한다.
const EXAMPLE_CHANNELS: {
  name: string;
  initial: string;
  tone: StoryTone;
  prices: Record<string, number>;
}[] = [
  {
    name: "캠핑 브이로그 채널",
    initial: "캠",
    tone: "green",
    prices: { BRANDED: 1800000, PLANNED: 600000, SIMPLE: 300000, SHORTS: 250000 },
  },
  {
    name: "자취 요리 채널",
    initial: "자",
    tone: "amber",
    prices: { BRANDED: 2500000, PLANNED: 800000, SIMPLE: 400000, SHORTS: 300000 },
  },
  {
    name: "뷰티 루틴 채널",
    initial: "뷰",
    tone: "rose",
    prices: { BRANDED: 3500000, PLANNED: 1200000, SIMPLE: 600000, SHORTS: 450000 },
  },
  {
    name: "테크 리뷰 채널",
    initial: "테",
    tone: "lime",
    prices: { BRANDED: 5000000, PLANNED: 1500000, SIMPLE: 700000, SHORTS: 500000 },
  },
];

const won = (value: number) => value.toLocaleString("ko-KR");
const shortWon = (value: number) =>
  value === 100000000
    ? "1억원"
    : value % 10000 === 0
      ? `${won(value / 10000)}만원`
      : `${won(value)}원`;
const typeLabel = (type: string) => PPL_TYPES.find((item) => item.value === type)?.label || "";

/** 바뀐 금액까지 짧게 올라간다. 표시는 직접 갱신해 React가 중간값을 다시 그리지 않는다. */
function AmountCounter({ value }: { value: number }) {
  const element = useRef<HTMLSpanElement>(null);
  const shown = useRef(value);
  const [initial] = useState(() => won(value));
  useEffect(() => {
    const target = element.current;
    if (!target) return;
    const from = shown.current;
    if (from === value || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      shown.current = value;
      target.textContent = won(value);
      return;
    }
    const begin = performance.now();
    let frame = 0;
    const tick = (now: number) => {
      const progress = Math.min(1, (now - begin) / 380);
      shown.current = Math.round(from + (value - from) * (1 - (1 - progress) ** 3));
      target.textContent = won(shown.current);
      if (progress < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [value]);
  return <span ref={element}>{initial}</span>;
}

function PplTypePicker({ value, onChange }: { value: string; onChange: (type: string) => void }) {
  const name = useId();
  return (
    <fieldset className="landing-demo-types">
      <legend>PPL 형식</legend>
      {PPL_TYPES.map((type) => (
        <label key={type.value} className="landing-demo-type">
          <input
            type="radio"
            name={name}
            value={type.value}
            checked={value === type.value}
            onChange={() => onChange(type.value)}
          />
          <span>
            <b>{type.label}</b>
            <small>{PPL_HINTS[type.value]}</small>
          </span>
        </label>
      ))}
    </fieldset>
  );
}

function AmountRange({
  label,
  index,
  onChange,
  amounts = AMOUNTS,
}: {
  amounts?: number[];
  label: string;
  index: number;
  onChange: (index: number) => void;
}) {
  const id = useId();
  return (
    <div className="landing-demo-range">
      <p className="landing-demo-range-head">
        <label htmlFor={id}>{label}</label>
        <output htmlFor={id}>{shortWon(amounts[index])}</output>
      </p>
      <input
        id={id}
        type="range"
        min={0}
        max={amounts.length - 1}
        step={1}
        value={index}
        aria-valuetext={shortWon(amounts[index])}
        style={{ "--range-fill": `${(index / (amounts.length - 1)) * 100}%` } as CSSProperties}
        onChange={(event) => onChange(Number(event.target.value))}
      />
      <p className="landing-demo-range-scale" aria-hidden="true">
        {(amounts === PRICE_AMOUNTS
          ? [100000, 1000000, 10000000, 100000000]
          : [amounts[0], amounts[amounts.length - 1]]
        ).map((amount) => (
          <span key={amount}>{shortWon(amount)}</span>
        ))}
      </p>
    </div>
  );
}

function PriceDemo() {
  const [type, setType] = useState("PLANNED");
  const [index, setIndex] = useState(4);
  return (
    <>
      <div className="landing-demo-controls">
        <p className="landing-kicker" data-reveal="">
          직접 해 보기
        </p>
        <h2
          id="landing-demo-title"
          className="landing-heading"
          data-reveal=""
          style={revealOrder(1)}
        >
          내 PPL 단가,
          <br />
          얼마로 할까요?
        </h2>
        <div data-reveal="" style={revealOrder(2)}>
          <PplTypePicker value={type} onChange={setType} />
          <AmountRange
            amounts={PRICE_AMOUNTS}
            label="희망 단가"
            index={index}
            onChange={setIndex}
          />
        </div>
      </div>
      <div className="landing-demo-preview" data-reveal="" style={revealOrder(2)}>
        <div className="landing-demo-card landing-demo-card--price">
          <p className="landing-demo-me">
            <span className="landing-demo-avatar" aria-hidden="true">
              나
            </span>
            <span>
              <b>내 YouTube 채널</b>
              <small>내가 정한 조건으로 제안</small>
            </span>
          </p>
          <p className="landing-demo-kind">
            {typeLabel(type)} · {PPL_HINTS[type]}
          </p>
          <p className="landing-demo-amount">
            <AmountCounter value={PRICE_AMOUNTS[index]} />
            <small>원</small>
          </p>
          <p className="landing-demo-chip">등록 후에도 바꿀 수 있어요</p>
          <a className="landing-cta landing-cta--ink" href="#start">
            이 단가로 시작하기
            <LandingIcon name="arrow" />
          </a>
        </div>
        <p className="landing-demo-fine">예시 화면이에요. 실제 단가는 가입 후 채널마다 등록해요.</p>
      </div>
    </>
  );
}

function BudgetDemo() {
  const [type, setType] = useState("PLANNED");
  const [index, setIndex] = useState(5);
  const budget = AMOUNTS[index];
  const channels = [...EXAMPLE_CHANNELS].sort((a, b) => a.prices[type] - b.prices[type]);
  const fitting = channels.filter((channel) => channel.prices[type] <= budget).length;
  return (
    <>
      <div className="landing-demo-controls">
        <p className="landing-kicker" data-reveal="">
          직접 해 보기
        </p>
        <h2
          id="landing-demo-title"
          className="landing-heading"
          data-reveal=""
          style={revealOrder(1)}
        >
          예산 안에서,
          <br />
          채널을 골라 보세요
        </h2>
        <div data-reveal="" style={revealOrder(2)}>
          <PplTypePicker value={type} onChange={setType} />
          <AmountRange label="PPL 예산" index={index} onChange={setIndex} />
        </div>
      </div>
      <div className="landing-demo-preview" data-reveal="" style={revealOrder(2)}>
        <div className="landing-demo-card">
          <p className="landing-demo-tag">탐색 미리보기</p>
          <p className="landing-demo-count" aria-live="polite">
            예산 안의 예시 채널 <b>{fitting}곳</b>
          </p>
          <ul className="landing-demo-channels">
            {channels.map((channel) => {
              const fits = channel.prices[type] <= budget;
              return (
                <li key={channel.name} data-fits={fits}>
                  <span
                    className="landing-story-avatar"
                    data-tone={channel.tone}
                    aria-hidden="true"
                  >
                    {channel.initial}
                  </span>
                  <span className="landing-demo-channel">
                    <b>{channel.name}</b>
                    <small>
                      {typeLabel(type)} {shortWon(channel.prices[type])}
                    </small>
                  </span>
                  <span className="landing-demo-fit">{fits ? "예산 안" : "예산 초과"}</span>
                </li>
              );
            })}
          </ul>
          <a className="landing-cta landing-cta--ink" href="#start">
            이 예산으로 시작하기
            <LandingIcon name="arrow" />
          </a>
        </div>
        <p className="landing-demo-fine">
          예시 화면이에요. 실제 채널과 단가는 광고주 확인 후 탐색에서 볼 수 있어요.
        </p>
      </div>
    </>
  );
}

/** 가입 전에 조건을 직접 움직여 보는 체험. 값은 저장하거나 전송하지 않는다. */
export function LandingDemo({ role }: { role: "creator" | "business" }) {
  return role === "creator" ? <PriceDemo /> : <BudgetDemo />;
}
