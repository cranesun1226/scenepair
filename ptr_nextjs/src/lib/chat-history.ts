/** Context windows keep latest messages visible and explicitly expose the unloaded gap. */
export function mergeMessageWindow<T extends { id: number }>(
  current: T[],
  context: T[],
  previousGap: number | null,
) {
  const first = context[0]?.id || 0;
  const last = context.at(-1)?.id || 0;
  // Keep one detached context window. A different search replaces that window;
  // sequential gap loading overlaps its end and can safely extend it.
  const extending = previousGap !== null && first <= previousGap && last >= previousGap;
  const retained =
    previousGap !== null && !extending ? current.filter((item) => item.id > previousGap) : current;
  const nextLoaded = retained.find((item) => item.id > (extending ? previousGap! : last));
  const gapAfter = nextLoaded && last < nextLoaded.id ? last : null;
  const messages = [
    ...new Map([...retained, ...context].map((item) => [item.id, item])).values(),
  ].sort((a, b) => a.id - b.id);
  return { messages, gapAfter };
}
