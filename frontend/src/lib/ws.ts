import type { JobSegment, SessionState } from '@/lib/api';

// WebSocket 캡슐화 (call.js connectWebSocket 이식 · TRD §5.3/§5.4).
//
// - ws/wss 는 location.protocol 로 스위치.
// - 30s keepalive ping.
// - 종료 시 ~3s 후 자동 재연결.
// 메시지 종류: job_stage · job_segment · job_complete · session_state (ServerMessage).
// - 응답은 문장 조각(job_segment)으로 준비되는 대로 오고, job_complete 는 "더 올 조각 없음"이다 (LOG D30).
// - idempotent: connect() 핸들이 살아있는 동안에는 소켓/인터벌이 1개만 유지된다.
//   → React 18 StrictMode 이중 마운트나 connect 중복 호출에도 소켓/keepalive 누수 없음.

/** server.py 가 WS 로 푸시하는 작업 완료 메시지. done 이면 segments 에 전달된 조각 전부가 실린다 (LOG D30). */
export interface JobCompleteMessage {
  type: 'job_complete';
  job_id: string;
  status: 'done' | 'error' | string;
  response_text?: string;
  segments?: JobSegment[];
  error?: string;
}

/** 응답 한 조각이 준비됨 — index 0,1,2… 순서로 하나씩 (LOG D30). */
export interface JobSegmentMessage extends JobSegment {
  type: 'job_segment';
  job_id: string;
}

/** 응답 작업 단계 진입 (llm → tts → video). tts 부터 response_text 가 함께 온다 (LOG D24). 첫 조각 전까지만 온다. */
export interface JobStageMessage {
  type: 'job_stage';
  job_id: string;
  stage: 'llm' | 'tts' | 'video' | string;
  response_text?: string;
}

/** 세션 준비 상태 변화 (LOG D24). */
export interface SessionStateMessage extends SessionState {
  type: 'session_state';
}

export type ServerMessage = JobCompleteMessage | JobSegmentMessage | JobStageMessage | SessionStateMessage;

export interface WsHandle {
  /** 현재 소켓이 실제로 OPEN 상태인지 (call.js 의 readyState === WebSocket.OPEN 시맨틱). */
  isOpen: () => boolean;
  /** 소켓·keepalive·재연결 타이머를 모두 정리하고 더 이상 재연결하지 않는다. */
  close: () => void;
}

const KEEPALIVE_MS = 30_000;
const RECONNECT_MS = 3_000;
const WS_CLOSE_NOT_FOUND = 4404; // backend/server.py WS_CLOSE_NOT_FOUND

/**
 * 세션 WebSocket 에 연결한다. onMessage 는 파싱된 메시지마다 호출된다.
 * 반환된 핸들의 close() 를 호출하기 전까지 close 이벤트마다 자동 재연결한다.
 */
export function connect(
  sessionId: string,
  onMessage: (msg: ServerMessage) => void,
  onNotFound?: () => void,
): WsHandle {
  let socket: WebSocket | null = null;
  let keepaliveId: ReturnType<typeof setInterval> | null = null;
  let reconnectId: ReturnType<typeof setTimeout> | null = null;
  let closed = false; // 사용자가 close() 호출 → 재연결 금지

  const clearKeepalive = () => {
    if (keepaliveId !== null) {
      clearInterval(keepaliveId);
      keepaliveId = null;
    }
  };

  const open = () => {
    if (closed) return;
    // 이미 살아있는 소켓이 있으면 중복 연결하지 않는다 (idempotent).
    if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) {
      return;
    }

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const ws = new WebSocket(`${protocol}//${window.location.host}/ws/${sessionId}`);
    socket = ws;

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data) as ServerMessage;
        onMessage(msg);
      } catch {
        // ping/pong 등 비 JSON 프레임 무시
      }
    };

    ws.onclose = (ev) => {
      clearKeepalive();
      if (socket === ws) socket = null;
      if (closed) return;
      // 4404: 서버에 세션이 없음(만료·재시작·잘못된 주소) — 재연결해도 소용없다. 호출부가 만료 화면으로 보낸다.
      if (ev.code === WS_CLOSE_NOT_FOUND) {
        closed = true;
        onNotFound?.();
        return;
      }
      // ~3s 후 재연결 (call.js setTimeout(connectWebSocket, 3000) 이식)
      if (reconnectId === null) {
        reconnectId = setTimeout(() => {
          reconnectId = null;
          open();
        }, RECONNECT_MS);
      }
    };

    ws.onerror = () => {
      // onclose 가 뒤따르므로 별도 처리 없음. 소켓만 닫는다.
      try {
        ws.close();
      } catch {
        // noop
      }
    };

    // 기존 keepalive 정리 후 새로 설정 (누적 방지 — call.js 패턴)
    clearKeepalive();
    keepaliveId = setInterval(() => {
      if (socket && socket.readyState === WebSocket.OPEN) {
        socket.send('ping');
      }
    }, KEEPALIVE_MS);
  };

  open();

  return {
    isOpen: () => socket !== null && socket.readyState === WebSocket.OPEN,
    close: () => {
      closed = true;
      clearKeepalive();
      if (reconnectId !== null) {
        clearTimeout(reconnectId);
        reconnectId = null;
      }
      if (socket) {
        // 재연결을 막기 위해 onclose 를 떼고 닫는다.
        socket.onclose = null;
        socket.onmessage = null;
        socket.onerror = null;
        try {
          socket.close();
        } catch {
          // noop
        }
        socket = null;
      }
    },
  };
}
