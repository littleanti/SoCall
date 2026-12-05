// 되돌릴 수 없는 일의 2단계 확인 (WIREFRAMES P5) — 첫 탭은 "한 번 더 누르면 …", 3초 안에 다시 누르면 실행.
// 브라우저 confirm() 대화상자는 쓰지 않는다(어르신에게 낯설고, 자동화·접근성 도구를 막는다).

import { useCallback, useEffect, useState } from 'react';

export function useTwoStep(action: () => void, ms = 3000): [armed: boolean, press: () => void] {
  const [armed, setArmed] = useState(false);

  useEffect(() => {
    if (!armed) return;
    const id = setTimeout(() => setArmed(false), ms);
    return () => clearTimeout(id);
  }, [armed, ms]);

  const press = useCallback(() => {
    if (!armed) {
      setArmed(true);
      return;
    }
    setArmed(false);
    action();
  }, [armed, action]);

  return [armed, press];
}
