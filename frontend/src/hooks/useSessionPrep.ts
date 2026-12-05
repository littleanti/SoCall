// 세션 준비 상태 — GET /api/session/{sid} + WS session_state + 준비 중 2초 폴링 (LOG D24).
//
// phase: loading(첫 조회 전) → preparing → ready | error, 세션이 없으면(404) missing.
// GET 으로 읽은 뒤 WS 가 붙기 전에 준비가 끝나면 session_state 를 놓칠 수 있어 준비 중에는 폴링을 함께 돈다.

import { useCallback, useEffect, useRef, useState } from 'react';
import * as api from '@/lib/api';
import type { ServerMessage } from '@/lib/ws';

export type PrepPhase = 'loading' | 'preparing' | 'ready' | 'error' | 'missing';

const PREP_POLL_MS = 2000;

export interface SessionPrep {
  phase: PrepPhase;
  info: api.SessionState | null;
  /** 서버가 세션을 모른다고 했을 때(만료) — 호출부가 다른 404 에서도 쓴다. */
  markMissing: () => void;
  handleMessage: (msg: ServerMessage) => void;
}

export function useSessionPrep(sessionId: string | undefined): SessionPrep {
  const [info, setInfo] = useState<api.SessionState | null>(null);
  const [phase, setPhase] = useState<PrepPhase>('loading');
  const phaseRef = useRef<PrepPhase>('loading');

  const apply = useCallback((next: api.SessionState) => {
    // ready·error·missing 은 끝 상태 — 늦게 온 이전 메시지로 되돌리지 않는다.
    if (phaseRef.current === 'ready' || phaseRef.current === 'error' || phaseRef.current === 'missing') return;
    setInfo(next);
    const p: PrepPhase = next.state === 'ready' ? 'ready' : next.state === 'error' ? 'error' : 'preparing';
    phaseRef.current = p;
    setPhase(p);
  }, []);

  const markMissing = useCallback(() => {
    phaseRef.current = 'missing';
    setPhase('missing');
  }, []);

  useEffect(() => {
    if (!sessionId) {
      markMissing();
      return;
    }
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const tick = async () => {
      try {
        const s = await api.getSession(sessionId);
        if (cancelled) return;
        apply(s);
      } catch (err) {
        if (cancelled) return;
        if (err instanceof api.ApiError && err.status === 404) {
          markMissing();
          return;
        }
        // 네트워크 오류 → 다음 주기에 재시도
      }
      if (!cancelled && (phaseRef.current === 'loading' || phaseRef.current === 'preparing')) {
        timer = setTimeout(() => void tick(), PREP_POLL_MS);
      }
    };
    void tick();
    return () => {
      cancelled = true;
      if (timer !== null) clearTimeout(timer);
    };
  }, [sessionId, apply, markMissing]);

  const handleMessage = useCallback(
    (msg: ServerMessage) => {
      if (msg.type !== 'session_state') return;
      const { type: _type, ...state } = msg;
      apply(state);
    },
    [apply],
  );

  return { phase, info, markMissing, handleMessage };
}
