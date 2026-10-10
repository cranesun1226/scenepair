/** Context windows keep latest messages visible and explicitly expose the unloaded gap. */
export function mergeMessageWindow<T extends { id: number }>(
  current: T[],
  context: T[],
  previousGap: number | null,
) {
  const last = context.at(-1)?.id || 0;
  const nextLoaded = current.find((item) => item.id > (previousGap ?? last));
  const gapAfter = nextLoaded && last < nextLoaded.id ? Math.max(last, previousGap ?? 0) : null;
  const messages = [
    ...new Map([...current, ...context].map((item) => [item.id, item])).values(),
  ].sort((a, b) => a.id - b.id);
  return { messages, gapAfter };
}
