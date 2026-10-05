type PanelTiming = { started: number; phase: "initial" | "navigation" };
const navigations = new Map<string, PanelTiming>();

/** 고정된 패널명만 메모리에 보관하며 URL이나 선택한 데이터는 기록하지 않는다. */
export function markPanelNavigation(parameter: string, value: string) {
  const panel =
    parameter === "tab" && ["creators", "market"].includes(value)
      ? "discovery"
      : parameter === "tab" && value === "requests"
        ? "workspace"
        : value;
  navigations.set(panel, { started: performance.now(), phase: "navigation" });
  if (parameter === "tab" && value === "channel")
    navigations.set("overview", navigations.get(panel)!);
}

export function panelTiming(panel: string): PanelTiming {
  return navigations.get(panel) || { started: 0, phase: "initial" };
}
