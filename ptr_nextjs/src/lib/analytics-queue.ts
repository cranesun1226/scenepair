/** SDK 준비 전 식별·리셋과 이벤트의 순서를 보존한다. */
export function createAnalyticsQueue<T>() {
  let client: T | undefined;
  const queue: { run: (client: T) => void; critical: boolean }[] = [];
  return {
    run(run: (client: T) => void, critical = true) {
      if (client) {
        run(client);
        return;
      }
      if (queue.length >= 100) {
        const discard = queue.findIndex((item) => !item.critical);
        if (discard >= 0) queue.splice(discard, 1);
        else if (!critical) return;
      }
      queue.push({ run, critical });
    },
    ready(loaded: T) {
      client = loaded;
      for (const item of queue.splice(0)) item.run(loaded);
    },
    clear() {
      queue.length = 0;
    },
  };
}
