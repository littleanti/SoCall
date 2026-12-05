// 응답 작업 실행기 — POST /api/message → WS job_stage·job_complete (+ 폴링 안전망) (TRD §5.4, PRD FR-14).
//
// - busy: 전송 시점부터 응답 재생이 끝나 finish() 가 불릴 때까지 true. 반-이중(작업·재생 중 마이크 OFF)과
//   중복 전송 방지가 이 값 하나로 판단한다. job_id 를 받기 전 구간도 busy 라 이중 전송 창이 없다.
// - WS 가 열려 있지 않으면 1.5s 폴링, 열려 있어도 5s 안전 폴링을 돌린다 — 작업 도중 소켓이 끊겼다
//   다시 붙으면 그 사이의 완료 메시지를 잃기 때문이다(LOG D23).
// - 서버는 완료 즉시 WS 로 푸시하므로 즉시 실패한 작업의 job_complete 가 POST 응답보다 먼저 올 수 있다
//   → job_id 를 받기 전에 온 완료 메시지는 잠시 보관했다가 맞춰 본다.
// - 단계(llm → tts → video)는 onStage 로 알린다. tts 부터 응답 텍스트가 함께 온다(LOG D24).
// - 소켓은 useSessionSocket 이 소유하고, 메시지는 handleMessage 로 받는다.

import { useCallback, useEffect, useMemo, useRef } from 'react';
import * as api from '@/lib/api';
import type { JobCompleteMessage, ServerMessage } from '@/lib/ws';

const POLL_MS = 1500;
const SAFETY_POLL_MS = 5000;
// 단계는 앞으로만 간다 — 늦게 도착한 폴링 응답(llm)이 WS 로 먼저 받은 tts 를 되돌리지 않게.
const STAGE_ORDER = ['llm', 'tts', 'video'];

export interface JobResult {
  videoUrl: string;
  audioUrl: string;
  responseText: string;
}

interface Options {
  sessionId: string | undefined;
  isWsOpen: () => boolean;
  onStage: (stage: string, responseText?: string) => void;
  onDone: (result: JobResult) => void;
  /** status: HTTP 상태(전송 실패 시) — 404 면 세션 만료 */
  onError: (message?: string, status?: number) => void;
}

export interface JobRunner {
  /** 메시지를 보내 작업을 시작한다. 이미 작업·재생 중이면 false(무시). */
  submit: (text: string) => boolean;
  /** 작업 진행 중이거나 응답 재생 중인지. */
  isBusy: () => boolean;
  /** 응답 재생이 끝났을 때 — 다음 메시지를 받을 수 있게 된다. */
  finish: () => void;
  /** 폴링을 멈추고 진행 중 작업을 잊는다(통화 종료). */
  close: () => void;
  handleMessage: (msg: ServerMessage) => void;
}

type StatusLike = { status: string; stage?: string | null; video_url?: string; audio_url?: string; response_text?: string; error?: string };

export function useJobRunner({ sessionId, isWsOpen, onStage, onDone, onError }: Options): JobRunner {
  const busyRef = useRef(false);
  const jobIdRef = useRef<string | null>(null);
  const lastStageRef = useRef<string | null>(null);
  const earlyRef = useRef(new Map<string, JobCompleteMessage>());
  const pollRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // 최신 콜백을 ref 로 — 재연결·재생성 없이 항상 최신 핸들러를 부른다.
  const cbRef = useRef({ isWsOpen, onStage, onDone, onError });
  cbRef.current = { isWsOpen, onStage, onDone, onError };

  const stopPolling = useCallback(() => {
    if (pollRef.current !== null) {
      clearTimeout(pollRef.current);
      pollRef.current = null;
    }
  }, []);

  const fail = useCallback(
    (message?: string, status?: number) => {
      busyRef.current = false;
      jobIdRef.current = null;
      stopPolling();
      cbRef.current.onError(message, status);
    },
    [stopPolling],
  );

  // 단계 진입 (WS job_stage·폴링 공통). 같은 단계를 두 번 알리지 않는다.
  const stage = useCallback((name: string | null | undefined, text?: string) => {
    if (!name || name === lastStageRef.current) return;
    const last = lastStageRef.current;
    if (last && STAGE_ORDER.indexOf(name) <= STAGE_ORDER.indexOf(last)) return;
    lastStageRef.current = name;
    cbRef.current.onStage(name, text);
  }, []);

  // 완료 결과 적용 (WS·폴링 공통). 응답은 재생이 끝날 때까지 busy 를 유지한다.
  const settle = useCallback(
    (data: StatusLike) => {
      if (data.status === 'done') {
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
        pollRef.current = setTimeout(() => void tick(), cbRef.current.isWsOpen() ? SAFETY_POLL_MS : POLL_MS);
      };
      const tick = async () => {
        pollRef.current = null;
        if (jobIdRef.current !== jobId) return; // 끝났거나 교체됨
        try {
          const data = await api.getStatus(sessionId ?? '', jobId);
          if (jobIdRef.current !== jobId) return;
          if (data.status === 'done' || data.status === 'error') {
            settle(data);
            return;
          }
          stage(data.stage, data.response_text);
        } catch (err) {
          // 404: 서버가 세션·작업을 잊음(재시작·만료) — 재시도해도 소용없다. 그 밖은 네트워크 오류 → 다음 주기에 재시도
          if (err instanceof api.ApiError && err.status === 404 && jobIdRef.current === jobId) {
            fail(err.message, 404);
            return;
          }
        }
        if (jobIdRef.current === jobId) schedule();
      };
      stopPolling();
      schedule();
    },
    [sessionId, settle, stage, stopPolling, fail],
  );

  const handleMessage = useCallback(
    (msg: ServerMessage) => {
      if (msg.type === 'job_stage') {
        if (msg.job_id === jobIdRef.current) stage(msg.stage, msg.response_text);
        return;
      }
      if (msg.type !== 'job_complete') return;
      if (msg.job_id === jobIdRef.current) {
        settle(msg);
      } else if (busyRef.current && jobIdRef.current === null) {
        earlyRef.current.set(msg.job_id, msg); // POST 응답보다 먼저 온 완료
      }
    },
    [settle, stage],
  );

  useEffect(
    () => () => {
      stopPolling();
      busyRef.current = false;
      jobIdRef.current = null;
      earlyRef.current.clear();
    },
    [sessionId, stopPolling],
  );

  const submit = useCallback(
    (text: string) => {
      if (busyRef.current) return false;
      busyRef.current = true;
      lastStageRef.current = null;
      earlyRef.current.clear();
      void (async () => {
        try {
          const { job_id } = await api.sendMessage(sessionId ?? '', text);
          if (!busyRef.current) return; // 그사이 통화 종료
          jobIdRef.current = job_id;
          const early = earlyRef.current.get(job_id);
          earlyRef.current.clear();
          if (early) {
            settle(early);
            return;
          }
          poll(job_id);
        } catch (err) {
          if (!busyRef.current) return; // 그사이 통화 종료 — 홈 화면에 토스트를 띄우지 않는다
          fail(err instanceof Error ? err.message : undefined, err instanceof api.ApiError ? err.status : undefined);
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

  return useMemo(
    () => ({ submit, isBusy, finish, close: finish, handleMessage }),
    [submit, isBusy, finish, handleMessage],
  );
}
