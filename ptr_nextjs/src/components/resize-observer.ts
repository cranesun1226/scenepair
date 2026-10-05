/** 관찰 콜백의 레이아웃 쓰기를 다음 프레임으로 모아 크기 알림 순환을 막는다. */
export function createResizeObserver(callback: ResizeObserverCallback) {
  let frame = 0;
  let pending: ResizeObserverEntry[] = [];
  const observer = new ResizeObserver((entries, source) => {
    pending = entries;
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      callback(pending, source);
    });
  });
  return {
    observe: (target: Element, options?: ResizeObserverOptions) =>
      observer.observe(target, options),
    disconnect: () => {
      cancelAnimationFrame(frame);
      frame = 0;
      observer.disconnect();
    },
  };
}
