/** 이펙트 첫 실행(마운트)은 건너뛰고 이후 실행부터 true를 반환한다. React 없이 동작하는 순수 팩토리다. */

export function createSkipFirstRun() {
  let first = true;
  return function shouldRun() {
    if (first) {
      first = false;
      return false;
    }
    return true;
  };
}
