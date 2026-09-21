/** 클릭이 키보드(Enter/Space)에서 왔는지 판단한다. React 없이 동작하는 순수 함수다. */

export function isKeyboardActivation(detail: number) {
  return detail === 0;
}
