"use client";

import {
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { createPortal } from "react-dom";
import { AnchoredPopover } from "./anchored-popover";
import { PanelContext } from "./panel-context";
import { useFormProtection } from "./use-unsaved-changes";
import { useDialog } from "./use-dialog";

export function Badge({
  tone = "neutral",
  className = "",
  children,
}: {
  tone?: "neutral" | "success" | "warn" | "danger" | "info";
  className?: string;
  children: ReactNode;
}) {
  return <span className={`status-badge tone-${tone} ${className}`.trim()}>{children}</span>;
}

export function SectionHeader({
  title,
  description,
  actions,
  level = 2,
}: {
  title: string;
  description?: string;
  actions?: ReactNode;
  level?: 2 | 3;
}) {
  const Heading = level === 3 ? "h3" : "h2";
  return (
    <div className="section-header">
      <div>
        <Heading>{title}</Heading>
        {description ? <p>{description}</p> : null}
      </div>
      {actions}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  actions,
  compact = false,
}: {
  title: string;
  description?: string;
  actions?: ReactNode;
  compact?: boolean;
}) {
  return (
    <div className={`empty-state${compact ? " empty-state--compact" : ""}`}>
      <h2>{title}</h2>
      {description ? <p>{description}</p> : null}
      {actions ? <div className="empty-actions">{actions}</div> : null}
    </div>
  );
}

export function LoadingBlock({ label, tall = false }: { label: string; tall?: boolean }) {
  return (
    <p className={`loading-block${tall ? " loading-block--tall" : ""}`} role="status">
      {label}
    </p>
  );
}

function tabId(label: string) {
  return `tabs-${encodeURIComponent(label)}`;
}

export function TabPanel({
  label,
  value,
  children,
  className,
}: {
  label: string;
  value: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={className}
      role="tabpanel"
      id={`${tabId(label)}-panel`}
      aria-labelledby={`${tabId(label)}-${value}`}
      tabIndex={0}
    >
      {children}
    </div>
  );
}

export function LegalNotice() {
  return (
    <p className="legal-notice small-muted">
      <a href="/privacy" target="_blank" rel="noreferrer">
        개인정보처리방침
      </a>{" "}
      ·{" "}
      <a href="/terms" target="_blank" rel="noreferrer">
        이용약관
      </a>{" "}
      ·{" "}
      <a href="/pricing" target="_blank" rel="noreferrer">
        상품·환불 안내
      </a>{" "}
      · <a href="mailto:leehaksun@porturun.com">고객지원</a>
    </p>
  );
}

export function DisclosureCaret({ className = "disclosure-caret" }: { className?: string }) {
  return (
    <svg className={className} width="12" height="8" viewBox="0 0 12 8" aria-hidden="true">
      <path
        d="M1 1.5 6 6.5 11 1.5"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function DisclosureSummary({ children }: { children: ReactNode }) {
  return (
    <summary>
      <span className="disclosure-label">{children}</span>
      <DisclosureCaret />
    </summary>
  );
}

/** Esc로 닫히는 공용 모달. 배경 클릭 닫기는 읽기 전용 화면에서 명시적으로 활성화한다. */
export function Modal({
  title,
  onClose,
  children,
  variant = "center",
  busy = false,
  dirty,
  allowNavigation = false,
  onSaveDraft,
  returnFocus,
  standalone = false,
  dismissOnBackdrop = false,
  hideCloseButton = false,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  variant?: "center" | "sheet" | "task";
  standalone?: boolean;
  dismissOnBackdrop?: boolean;
  hideCloseButton?: boolean;
  busy?: boolean;
  dirty?: boolean;
  allowNavigation?: boolean;
  onSaveDraft?: () => Promise<boolean>;
  returnFocus?: () => HTMLElement | null;
}) {
  const backdropPressed = useRef(false);
  const contextPanel = useContext(PanelContext);
  const panel = standalone || variant === "task" ? null : contextPanel;
  const focusTarget = useRef(returnFocus);
  focusTarget.current = returnFocus;
  const dialog = useDialog(!panel);
  const protection = useFormProtection(
    title,
    busy && !allowNavigation,
    allowNavigation ? false : dirty,
    onSaveDraft,
  );
  const close = () => protection.request(onClose);
  useLayoutEffect(() => {
    if (!panel?.host) return;
    const origin = document.activeElement as HTMLElement | null;
    const host = panel.host;
    const frame = requestAnimationFrame(() => {
      const subview = host.querySelector<HTMLElement>(".panel-subview");
      // Keep deliberate input focus if the user enters the form before the first paint.
      if (subview && !subview.contains(document.activeElement))
        subview.querySelector<HTMLElement>("button")?.focus({ preventScroll: true });
    });
    return () => {
      cancelAnimationFrame(frame);
      requestAnimationFrame(() => {
        const target = focusTarget.current?.() || origin;
        const restore = () => {
          if (
            target?.isConnected &&
            !target.closest("[inert]") &&
            !document.querySelector('dialog:modal[aria-label="저장하지 않은 변경사항"]')
          )
            target.focus({ preventScroll: true });
        };
        restore();
        // WebKit can finish native nested-dialog focus restoration after this frame.
        // Only correct a return to the parent itself; keep deliberate control focus.
        requestAnimationFrame(() => {
          if (
            document.activeElement === document.body ||
            document.activeElement === target?.closest("dialog")
          )
            restore();
        });
      });
    };
  }, [panel?.host]);
  // Remove inert before the next paint, so restoring focus also works in Firefox.
  useLayoutEffect(() => {
    if (!panel) return;
    panel.setEditing(true);
    return () => panel.setEditing(false);
  }, [panel?.setEditing]);
  if (panel)
    return panel.host
      ? createPortal(
          <>
            <div
              className="panel-subview"
              role="region"
              aria-label={title}
              onKeyDown={(event) => {
                if (event.key === "Escape") {
                  event.preventDefault();
                  event.stopPropagation();
                  close();
                }
              }}
            >
              <div className="chat-detail-heading">
                <button type="button" className="button quiet" disabled={busy} onClick={close}>
                  ← 뒤로
                </button>
                <h2>{title}</h2>
              </div>
              <div className="chat-tool-body ph-no-capture" ref={protection.root}>
                {children}
              </div>
            </div>
            {protection.dialog}
          </>,
          panel.host,
        )
      : null;
  return (
    <>
      <dialog
        ref={dialog}
        className={`dialog-overlay${variant === "sheet" ? " dialog-overlay--sheet" : ""}${variant === "task" ? " dialog-overlay--task" : ""}`}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onPointerDown={(event) => {
          backdropPressed.current = event.target === event.currentTarget && event.button === 0;
        }}
        onPointerCancel={() => {
          backdropPressed.current = false;
        }}
        onClick={(event) => {
          const outside = backdropPressed.current && event.target === event.currentTarget;
          backdropPressed.current = false;
          if (dismissOnBackdrop && !busy && outside) close();
        }}
        onCancel={(event) => {
          event.stopPropagation();
          event.preventDefault();
          close();
        }}
      >
        <div className="dialog-card" tabIndex={-1}>
          <div className="dialog-head">
            <h2>{title}</h2>
            {!hideCloseButton ? (
              <button
                type="button"
                className="button quiet dialog-close"
                disabled={busy}
                onClick={close}
                aria-label="닫기"
              >
                ×
              </button>
            ) : null}
          </div>
          <div ref={protection.root} className="dialog-body ph-no-capture">
            {children}
          </div>
        </div>
      </dialog>
      {protection.dialog}
    </>
  );
}

export function Tabs({
  label,
  items,
  value,
  onChange,
  className = "",
  variant = "surface",
}: {
  label: string;
  items: { key: string; label: ReactNode }[];
  value: string;
  onChange: (key: string) => void;
  className?: string;
  variant?: "surface" | "pill";
}) {
  const isPill = variant === "pill";
  return (
    <nav
      className={`tabs ${isPill ? "tabs--pill" : ""} ${className}`.trim()}
      role="tablist"
      aria-label={label}
    >
      {items.map((item, index) => (
        <button
          type="button"
          key={item.key}
          id={`${tabId(label)}-${item.key}`}
          role="tab"
          aria-selected={value === item.key}
          aria-controls={`${tabId(label)}-panel`}
          tabIndex={value === item.key ? 0 : -1}
          onClick={() => onChange(item.key)}
          onKeyDown={(event) => {
            if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
            event.preventDefault();
            const next =
              event.key === "Home"
                ? 0
                : event.key === "End"
                  ? items.length - 1
                  : (index + (event.key === "ArrowRight" ? 1 : -1) + items.length) % items.length;
            onChange(items[next].key);
            document.getElementById(`${tabId(label)}-${items[next].key}`)?.focus();
          }}
        >
          {item.label}
        </button>
      ))}
    </nav>
  );
}

export function Segmented<T extends string | number>({
  label,
  options,
  value,
  onChange,
  disabled,
}: {
  label: string;
  options: { value: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
  disabled?: boolean;
}) {
  return (
    <div className="segmented" role="radiogroup" aria-label={label}>
      <span className="segmented-label">{label}</span>
      <div className="segmented-options">
        {options.map((option, index) => (
          <button
            key={String(option.value)}
            type="button"
            role="radio"
            aria-checked={value === option.value}
            className={value === option.value ? "segmented-option active" : "segmented-option"}
            disabled={disabled}
            tabIndex={value === option.value ? 0 : -1}
            onClick={() => onChange(option.value)}
            onKeyDown={(event) => {
              if (
                !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"].includes(
                  event.key,
                )
              )
                return;
              event.preventDefault();
              const next =
                event.key === "Home"
                  ? 0
                  : event.key === "End"
                    ? options.length - 1
                    : (index +
                        (["ArrowRight", "ArrowDown"].includes(event.key) ? 1 : -1) +
                        options.length) %
                      options.length;
              onChange(options[next].value);
              event.currentTarget.parentElement
                ?.querySelectorAll<HTMLButtonElement>("button")
                [next]?.focus();
            }}
          >
            {option.label}
          </button>
        ))}
      </div>
    </div>
  );
}

type SelectOption = { value: string; label: ReactNode; hint?: string };

export function Select({
  id,
  label,
  hideLabel = false,
  inlineLabel,
  value,
  options,
  onChange,
  disabled,
  placeholder = "선택하세요",
  "aria-invalid": invalid,
  "aria-describedby": describedBy,
}: {
  id?: string;
  label?: string;
  hideLabel?: boolean;
  inlineLabel?: string;
  value: string;
  options: SelectOption[];
  onChange: (value: string) => void;
  disabled?: boolean;
  placeholder?: string;
  "aria-invalid"?: boolean;
  "aria-describedby"?: string;
}) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const root = useRef<HTMLDivElement>(null);
  const generatedId = useId();
  const controlId = id || generatedId;
  const listId = `${controlId}-list`;
  const current = options.find((option) => option.value === value);
  const valueId = `${controlId}-value`;
  const prefixId = inlineLabel ? `${controlId}-prefix` : undefined;
  const labelId = label ? `${controlId}-label` : undefined;
  const labelledBy = labelId
    ? `${labelId}${valueId ? ` ${valueId}` : ""}`
    : prefixId && valueId
      ? `${prefixId} ${valueId}`
      : undefined;

  useEffect(() => {
    if (!open || active < 0) return;
    // 팝오버 배치가 반영된 뒤 목록 안에서만 이동한다. scrollIntoView는 문서나
    // 부모 dialog까지 스크롤해 터치로 메뉴를 여는 순간 작업 위치를 바꿀 수 있다.
    const frame = requestAnimationFrame(() => {
      const option = document.getElementById(`${listId}-${active}`);
      const menu = option?.closest<HTMLElement>(".anchored-popover");
      if (!option || !menu) return;
      const item = option.getBoundingClientRect();
      const top = menu.getBoundingClientRect().top + menu.clientTop;
      const bottom = top + menu.clientHeight;
      if (item.top < top) menu.scrollTop -= top - item.top;
      else if (item.bottom > bottom) menu.scrollTop += item.bottom - bottom;
    });
    return () => cancelAnimationFrame(frame);
  }, [open, active, listId]);

  function choose(option: SelectOption) {
    onChange(option.value);
    setOpen(false);
  }

  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key === "Escape" && open) {
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
      return;
    }
    if (!options.length) return;
    if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
      event.preventDefault();
      const direction = event.key === "ArrowDown" ? 1 : event.key === "ArrowUp" ? -1 : 0;
      const next =
        event.key === "Home"
          ? 0
          : event.key === "End"
            ? options.length - 1
            : Math.min(
                options.length - 1,
                Math.max(
                  0,
                  (active < 0 ? options.findIndex((o) => o.value === value) : active) + direction,
                ),
              );
      setActive(next);
      if (!open) setOpen(true);
    } else if (["Enter", " "].includes(event.key)) {
      event.preventDefault();
      if (open && options[active]) choose(options[active]);
      else setOpen((previous) => !previous);
    } else if (event.key === "Tab") setOpen(false);
  }

  const control = (
    <div className={`select${open ? " open" : ""}`} ref={root}>
      <button
        type="button"
        id={controlId}
        className="select-trigger"
        role="combobox"
        aria-invalid={invalid}
        aria-describedby={describedBy}
        aria-controls={open ? listId : undefined}
        aria-activedescendant={open && active >= 0 ? `${listId}-${active}` : undefined}
        disabled={disabled}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-labelledby={labelledBy}
        onClick={() => {
          setActive(options.findIndex((option) => option.value === value));
          setOpen((previous) => !previous);
        }}
        onKeyDown={onKeyDown}
      >
        {inlineLabel ? (
          <span id={prefixId} className="select-prefix">
            {inlineLabel}
          </span>
        ) : null}
        <span id={valueId} className={current ? "select-value" : "select-value placeholder"}>
          {current ? current.label : placeholder}
        </span>
        <DisclosureCaret className="select-caret" />
      </button>
      {open ? (
        <AnchoredPopover anchor={root} onDismiss={() => setOpen(false)}>
          <ul
            className="select-list"
            role="listbox"
            aria-labelledby={labelledBy}
            id={listId}
            tabIndex={-1}
          >
            {options.map((option, index) => (
              <li
                key={option.value}
                id={`${listId}-${index}`}
                role="option"
                aria-selected={option.value === value}
                className={`select-option${index === active ? " active" : ""}${option.value === value ? " selected" : ""}`}
                onPointerMove={(event) => {
                  if (event.pointerType === "mouse") setActive(index);
                }}
                onClick={() => choose(option)}
              >
                <span>{option.label}</span>
                {option.hint ? <small>{option.hint}</small> : null}
              </li>
            ))}
          </ul>
        </AnchoredPopover>
      ) : null}
    </div>
  );
  return label ? (
    <div className="select-field">
      <span className={hideLabel ? "select-label sr-only" : "select-label"} id={labelId}>
        {label}
      </span>
      {control}
    </div>
  ) : (
    control
  );
}

export function InfoTip({ label = "안내", children }: { label?: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLSpanElement>(null);
  const tooltipId = useId();
  return (
    <span className="info-tip" ref={root}>
      <button
        type="button"
        className="info-button"
        aria-describedby={open ? tooltipId : undefined}
        aria-label={label}
        aria-expanded={open}
        onKeyDown={(event) => {
          if (event.key === "Escape" && open) {
            event.preventDefault();
            event.stopPropagation();
            setOpen(false);
          }
          if (event.key === "Tab") setOpen(false);
        }}
        onClick={() => setOpen((previous) => !previous)}
      >
        <svg width="15" height="15" viewBox="0 0 15 15" aria-hidden="true">
          <circle cx="7.5" cy="7.5" r="6.6" fill="none" stroke="currentColor" strokeWidth="1.4" />
          <path d="M7.5 6.6v4" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
          <circle cx="7.5" cy="4.4" r="1" fill="currentColor" />
        </svg>
      </button>
      {open ? (
        <AnchoredPopover
          anchor={root}
          width={300}
          onDismiss={() => setOpen(false)}
          className="info-bubble"
          role="tooltip"
          id={tooltipId}
        >
          {children}
        </AnchoredPopover>
      ) : null}
    </span>
  );
}

export function Chips({
  label,
  options,
  values,
  onChange,
  exclusive,
  noneLabel,
  disabled,
}: {
  label: string;
  options: { value: string; label: string; hint?: string }[];
  values: string[];
  onChange: (values: string[]) => void;
  exclusive?: string;
  noneLabel?: string;
  disabled?: boolean;
}) {
  function toggle(value: string) {
    if (value === exclusive) {
      onChange(values.includes(value) ? [] : [value]);
      return;
    }
    const next = values.filter((item) => item !== exclusive);
    onChange(next.includes(value) ? next.filter((item) => item !== value) : [...next, value]);
  }
  return (
    <div className="chip-field">
      <span className="chip-label" id={`chips-${label}`}>
        {label}
      </span>
      <div className="chip-group" role="group" aria-labelledby={`chips-${label}`}>
        {options.map((option) => {
          const pressed = values.includes(option.value);
          return (
            <button
              key={option.value}
              type="button"
              className={pressed ? "chip active" : "chip"}
              aria-pressed={pressed}
              title={option.hint}
              disabled={disabled}
              onClick={() => toggle(option.value)}
            >
              {option.label}
            </button>
          );
        })}
        {noneLabel ? (
          <button
            type="button"
            className={values.length ? "chip" : "chip active"}
            aria-pressed={!values.length}
            disabled={disabled}
            onClick={() => onChange([])}
          >
            {noneLabel}
          </button>
        ) : null}
      </div>
    </div>
  );
}

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel = "확인",
  danger,
  busy,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  description?: string;
  confirmLabel?: string;
  danger?: boolean;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const dialog = useDialog(open);
  if (!open) return null;
  return (
    <dialog
      ref={dialog}
      className="modal-overlay"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onCancel={(event) => {
        event.stopPropagation();
        event.preventDefault();
        if (!busy) onCancel();
      }}
    >
      <div tabIndex={-1} autoFocus className="modal-card">
        <h3>{title}</h3>
        {description ? <p>{description}</p> : null}
        <div className="modal-actions">
          <button type="button" className="button quiet" disabled={busy} onClick={onCancel}>
            취소
          </button>
          <button
            type="button"
            className={danger ? "button danger" : "button primary"}
            disabled={busy}
            onClick={onConfirm}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </dialog>
  );
}
