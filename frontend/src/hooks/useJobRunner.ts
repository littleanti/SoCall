// 응답 작업 실행기 — POST /api/message → WS job_complete (+ 폴링 안전망) (TRD §5.4, PRD FR-14).
//
// - busy: 전송 시점부터 응답 재생이 끝나 finish() 가 불릴 때까지 true. 반-이중(작업·재생 중 마이크 OFF)과
//   중복 전송 방지가 이 값 하나로 판단한다. job_id 를 받기 전 구간도 busy 라 이중 전송 창이 없다.
// - WS 가 열려 있지 않으면 1.5s 폴링, 열려 있어도 5s 안전 폴링을 돌린다 — 작업 도중 소켓이 끊겼다
//   다시 붙으면 그 사이의 완료 메시지를 잃기 때문이다(LOG D23).
// - 서버는 완료 즉시 WS 로 푸시하므로(폴링 모니터 없음) 즉시 실패한 작업의 job_complete 가 POST 응답보다
//   먼저 올 수 있다 → job_id 를 받기 전에 온 완료 메시지는 잠시 보관했다가 맞춰 본다.
// - WS 연결은 lib/ws.ts 가 idempotent 하게 처리 → StrictMode 이중 마운트에도 소켓 1개.

import { useCallback, useEffect, useMemo, useRef } from 'react';
import * as api from '@/lib/api';
import { connect as wsConnect, type JobCompleteMessage, type WsHandle } from '@/lib/ws';

const POLL_MS = 1500;
const SAFETY_POLL_MS = 5000;

export interface JobResult {
  videoUrl: string;
  audioUrl: string;
  responseText: string;
}

interface Options {
  sessionId: string | undefined;
  onDone: (result: JobResult) => void;
  onError: (message?: string) => void;
}

export interface JobRunner {
  /** 메시지를 보내 작업을 시작한다. 이미 작업·재생 중이면 false(무시). */
  submit: (text: string) => boolean;
  /** 작업 진행 중이거나 응답 재생 중인지. */
  isBusy: () => boolean;
  /** 응답 재생이 끝났을 때 — 다음 메시지를 받을 수 있게 된다. */
  finish: () => void;
  /** WS·폴링을 닫는다(통화 종료). */
  close: () => void;
}

export function useJobRunner({ sessionId, onDone, onError }: Options): JobRunner {
  const busyRef = useRef(false);
  const jobIdRef = useRef<string | null>(null);
  const earlyRef = useRef(new Map<string, JobCompleteMessage>());
  const wsRef = useRef<WsHandle | null>(null);
  const pollRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // 최신 콜백을 ref 로 — WS 재연결 없이 항상 최신 핸들러를 부른다.
  const cbRef = useRef({ onDone, onError });
  cbRef.current = { onDone, onError };

  const stopPolling = useCallback(() => {
    if (pollRef.current !== null) {
      clearTimeout(pollRef.current);
      pollRef.current = null;
    }
  }, []);

  const fail = useCallback(
    (message?: string) => {
      busyRef.current = false;
      jobIdRef.current = null;
      stopPolling();
      cbRef.current.onError(message);
    },
    [stopPolling],
  );

  // 완료 결과 적용 (WS·폴링 공통). 응답은 재생이 끝날 때까지 busy 를 유지한다.
  const settle = useCallback(
    (status: string, data: { video_url?: string; audio_url?: string; response_text?: string; error?: string }) => {
      if (status === 'done') {
        jobIdRef.current = null;
        stopPolling();
        cbRef.current.onDone({
          videoUrl: data.video_url ?? '',
          audioUrl: data.audio_url ?? '',
          responseText: data.response_text ?? '',
        });
      } else {
        fail(data.error);
      }
    },
    [fail, stopPolling],
  );

  const poll = useCallback(
    (jobId: string) => {
      const schedule = () => {
        const fast = !wsRef.current || !wsRef.current.isOpen();
        pollRef.current = setTimeout(() => void tick(), fast ? POLL_MS : SAFETY_POLL_MS);
      };
      const tick = async () => {
        pollRef.current = null;
        if (jobIdRef.current !== jobId) return; // 끝났거나 교체됨
        try {
          const data = await api.getStatus(sessionId ?? '', jobId);
          if (jobIdRef.current !== jobId) return;
          if (data.status === 'done' || data.status === 'error') {
            settle(data.status, data);
            return;
          }
        } catch {
          // 네트워크 오류 → 다음 주기에 재시도
        }
        if (jobIdRef.current === jobId) schedule();
      };
      stopPolling();
      schedule();
    },
    [sessionId, settle, stopPolling],
  );

  const onWsMessage = useCallback(
    (msg: JobCompleteMessage) => {
      if (msg.type !== 'job_complete') return;
      if (msg.job_id === jobIdRef.current) {
        settle(msg.status, msg);
      } else if (busyRef.current && jobIdRef.current === null) {
        earlyRef.current.set(msg.job_id, msg); // POST 응답보다 먼저 온 완료
      }
    },
    [settle],
  );
  const onWsMessageRef = useRef(onWsMessage);
  onWsMessageRef.current = onWsMessage;

  useEffect(() => {
    if (!sessionId) return;
    wsRef.current = wsConnect(sessionId, (msg) => onWsMessageRef.current(msg));
    return () => {
      stopPolling();
      wsRef.current?.close();
      wsRef.current = null;
      busyRef.current = false;
      jobIdRef.current = null;
      earlyRef.current.clear();
    };
  }, [sessionId, stopPolling]);

  const submit = useCallback(
    (text: string) => {
      if (busyRef.current) return false;
      busyRef.current = true;
      earlyRef.current.clear();
      void (async () => {
        try {
          const { job_id } = await api.sendMessage(sessionId ?? '', text);
          if (!busyRef.current) return; // 그사이 통화 종료
          jobIdRef.current = job_id;
          const early = earlyRef.current.get(job_id);
          earlyRef.current.clear();
          if (early) {
            settle(early.status, early);
            return;
          }
          poll(job_id);
        } catch (err) {
          fail(err instanceof Error ? err.message : undefined);
        }
      })();
      return true;
    },
    [sessionId, poll, settle, fail],
  );

  const isBusy = useCallback(() => busyRef.current, []);

  const finish = useCallback(() => {
    busyRef.current = false;
    jobIdRef.current = null;
    stopPolling();
  }, [stopPolling]);

  const close = useCallback(() => {
    finish();
    wsRef.current?.close();
    wsRef.current = null;
  }, [finish]);

  return useMemo(() => ({ submit, isBusy, finish, close }), [submit, isBusy, finish, close]);
}
