// 세션 WebSocket 소유 훅 — 연결 1개를 열어 메시지를 handler 로 넘긴다 (LOG D24).
//
// 준비 상태(session_state)와 응답 작업(job_stage·job_complete)이 같은 소켓을 쓰므로, 소켓은
// 여기서만 열고 각 훅은 메시지를 받아 처리만 한다. lib/ws.ts 가 idempotent·자동 재연결을 맡는다.

import { useCallback, useEffect, useMemo, useRef } from 'react';
import { connect as wsConnect, type ServerMessage, type WsHandle } from '@/lib/ws';

export interface SessionSocket {
  isOpen: () => boolean;
  close: () => void;
}

export function useSessionSocket(
  sessionId: string | undefined,
  handler: (msg: ServerMessage) => void,
  onNotFound?: () => void,
): SessionSocket {
  const wsRef = useRef<WsHandle | null>(null);
  const handlerRef = useRef(handler);
  handlerRef.current = handler;
  const notFoundRef = useRef(onNotFound);
  notFoundRef.current = onNotFound;

  useEffect(() => {
    if (!sessionId) return;
    wsRef.current = wsConnect(
      sessionId,
      (msg) => handlerRef.current(msg),
      () => notFoundRef.current?.(), // 서버가 세션을 모름(4404)
    );
    return () => {
      wsRef.current?.close();
      wsRef.current = null;
    };
  }, [sessionId]);

  const isOpen = useCallback(() => !!wsRef.current && wsRef.current.isOpen(), []);
  const close = useCallback(() => {
    wsRef.current?.close();
    wsRef.current = null;
  }, []);
  return useMemo(() => ({ isOpen, close }), [isOpen, close]);
}
