// 게스트 계정 상태 (LOG D26) — 앱 시작 때 GET /api/guest 로 확인하고, App 의 게이트가 이 상태로 길을 정한다.
// status: loading(확인 중) → guest | none(쿠키 없음·만료) | offline(서버에 닿지 못함 — 다시 시도)

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import * as api from '@/lib/api';

export type GuestStatus = 'loading' | 'guest' | 'none' | 'offline';

interface GuestContextValue {
  status: GuestStatus;
  info: api.GuestInfo | null;
  /** 게스트로 시작하기 — 쿠키를 받고 guest 로. */
  start: () => Promise<void>;
  refresh: () => Promise<void>;
  /** 모든 데이터 지우기 — 서버 삭제 후 none 으로. */
  removeAll: () => Promise<void>;
  /** 다른 요청이 401 을 받았을 때 — 시작 화면으로 보낸다. */
  markGone: () => void;
}

const GuestContext = createContext<GuestContextValue | null>(null);

export function GuestProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<GuestStatus>('loading');
  const [info, setInfo] = useState<api.GuestInfo | null>(null);

  const refresh = useCallback(async () => {
    try {
      setInfo(await api.getGuest());
      setStatus('guest');
    } catch (err) {
      if (err instanceof api.ApiError && err.status === 401) {
        setInfo(null);
        setStatus('none');
      } else {
        setStatus((cur) => (cur === 'guest' ? cur : 'offline'));
      }
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const start = useCallback(async () => {
    setInfo(await api.createGuest());
    setStatus('guest');
  }, []);

  const removeAll = useCallback(async () => {
    await api.deleteGuest();
    setInfo(null);
    setStatus('none');
  }, []);

  const markGone = useCallback(() => {
    setInfo(null);
    setStatus('none');
  }, []);

  const value = useMemo(
    () => ({ status, info, start, refresh, removeAll, markGone }),
    [status, info, start, refresh, removeAll, markGone],
  );
  return <GuestContext.Provider value={value}>{children}</GuestContext.Provider>;
}

export function useGuest(): GuestContextValue {
  const ctx = useContext(GuestContext);
  if (!ctx) throw new Error('useGuest must be used inside GuestProvider');
  return ctx;
}
