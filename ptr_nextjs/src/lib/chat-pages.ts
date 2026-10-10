/** A fresh head invalidates cursors and membership of every previously loaded tail. */
export function refreshedPageItems<T extends { id: string }>(
  old: T[],
  incoming: T[],
  more: boolean,
): T[] {
  return [...new Map([...(more ? old : []), ...incoming].map((item) => [item.id, item])).values()];
}
