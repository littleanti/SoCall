// 응답 작업 실행기 — POST /api/message → WS job_stage·job_segment·job_complete (+ 폴링 안전망) (TRD §5.4, PRD FR-14).
//
// - busy: 전송 시점부터 응답 재생이 끝나 finish() 가 불릴 때까지 true. 반-이중(작업·재생 중 마이크 OFF)과
//   중복 전송 방지가 이 값 하나로 판단한다. job_id 를 받기 전 구간도 busy 라 이중 전송 창이 없다.
// - WS 가 열려 있지 않으면 1.5s 폴링, 열려 있어도 5s 안전 폴링을 돌린다 — 작업 도중 소켓이 끊겼다
//   다시 붙으면 그 사이의 메시지를 잃기 때문이다(LOG D23).
// - 서버는 즉시 WS 로 푸시하므로 job_segment·job_complete 가 POST 응답보다 먼저 올 수 있다
//   → job_id 를 받기 전에 온 메시지는 job_id 별로 잠시 보관했다가 id 를 알게 되면 순서대로 다시 처리한다.
// - 단계(llm → tts → video)는 onStage 로 알린다. tts 부터 응답 텍스트가 함께 온다(LOG D24). 첫 조각 뒤엔 무시.
// - 응답은 문장 조각으로 온다(LOG D30): WS job_segment·폴링 segments·완료 segments 어디서 오든 index 순서대로
//   한 번씩만 onSegment 로 넘긴다. WS 조각에 공백이 보이면(중간 조각 유실) 그 공백마다 한 번 바로 상태를 조회해 채운다.
//   onDone 은 "더 올 조각 없음" — 그 전에 아직 못 넘긴 조각부터 넘긴다.
//   조각 없이 done 이면 실패로 본다. 조각을 넘긴 뒤에는 error 가 와도 전달된 것까지로 끝낸다.
// - 소켓은 useSessionSocket 이 소유하고, 메시지는 handleMessage 로 받는다.

import { useCallback, useEffect, useMemo, useRef } from 'react';
import * as api from '@/lib/api';
import type { JobCompleteMessage, JobSegmentMessage, ServerMessage } from '@/lib/ws';

const POLL_MS = 1500;
const SAFETY_POLL_MS = 5000;
// 단계는 앞으로만 간다 — 늦게 도착한 폴링 응답(llm)이 WS 로 먼저 받은 tts 를 되돌리지 않게.
const STAGE_ORDER = ['llm', 'tts', 'video'];
const EMPTY_REPLY = '응답을 만들지 못했어요. 다시 말씀해 주세요.';

/** 재생할 응답 조각 하나 (LOG D30). */
export interface SegmentResult {
  index: number;
  videoUrl: string;
  audioUrl: string;
  text: string;
}

interface Options {
  sessionId: string | undefined;
  isWsOpen: () => boolean;
  onStage: (stage: string, responseText?: string) => void;
  /** 응답 조각 — index 순서대로 한 번씩 (LOG D30). */
  onSegment: (seg: SegmentResult) => void;
  /** 더 올 조각이 없다. responseText 는 실제로 전달된 응답 전체. */
  onDone: (result: { responseText: string }) => void;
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

type StatusLike = {
  status: string;
  stage?: string | null;
  response_text?: string;
  segments?: api.JobSegment[];
  error?: string;
};

export function useJobRunner({ sessionId, isWsOpen, onStage, onSegment, onDone, onError }: Options): JobRunner {
  const busyRef = useRef(false);
  const jobIdRef = useRef<string | null>(null);
  const lastStageRef = useRef<string | null>(null);
  const nextIndexRef = useRef(0); // 다음에 넘길 조각 index — 이보다 작은 건 이미 넘겼다
  const gapCheckedRef = useRef(-1); // 공백 조회를 이미 한 nextIndex — 공백마다 한 번만(폴링 폭주 방지)
  const earlyRef = useRef(new Map<string, (JobSegmentMessage | JobCompleteMessage)[]>());
  const pollRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // 최신 콜백을 ref 로 — 재연결·재생성 없이 항상 최신 핸들러를 부른다.
  const cbRef = useRef({ isWsOpen, onStage, onSegment, onDone, onError });
  cbRef.current = { isWsOpen, onStage, onSegment, onDone, onError };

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
  // 첫 조각을 넘긴 뒤엔 무시 — 늦은 폴링의 stage 가 "말하는 중" 상태 문구를 덮지 않게(LOG D30).
  const stage = useCallback((name: string | null | undefined, text?: string) => {
    if (!name || name === lastStageRef.current || nextIndexRef.current > 0) return;
    const last = lastStageRef.current;
    if (last && STAGE_ORDER.indexOf(name) <= STAGE_ORDER.indexOf(last)) return;
    lastStageRef.current = name;
    cbRef.current.onStage(name, text);
  }, []);

  // 조각 목록 전달 (폴링·완료·WS 공통, LOG D30) — 아직 안 넘긴 것(index >= next)만 index 순서대로 한 번씩.
  const deliver = useCallback((segs: api.JobSegment[] | undefined) => {
    if (!segs) return;
    for (const s of [...segs].sort((a, b) => a.index - b.index)) {
      if (s.index < nextIndexRef.current) continue;
      nextIndexRef.current = s.index + 1;
      cbRef.current.onSegment({ index: s.index, videoUrl: s.video_url, audioUrl: s.audio_url, text: s.text ?? '' });
    }
  }, []);

  // 완료 결과 적용 (WS·폴링 공통). 응답은 재생이 끝날 때까지 busy 를 유지한다.
  const settle = useCallback(
    (data: StatusLike) => {
      // 조각을 하나라도 넘겼으면 error 여도 전달된 것까지로 끝낸다 — 서버 계약상 이 경우 done 이 온다(LOG D30)
      if (data.status === 'done' || nextIndexRef.current > 0) {
        deliver(data.segments); // 못 받은 조각부터
        if (nextIndexRef.current === 0) {
          fail(EMPTY_REPLY);
          return;
        }
        jobIdRef.current = null;
        stopPolling();
        cbRef.current.onDone({ responseText: data.response_text ?? '' });
      } else {
        fail(data.error);
      }
    },
    [deliver, fail, stopPolling],
  );

  // 상태를 한 번 조회해 적용한다 (폴링 주기·조각 공백 공통). 계속 폴링해야 하면 true.
  const check = useCallback(
    async (jobId: string): Promise<boolean> => {
      try {
        const data = await api.getStatus(sessionId ?? '', jobId);
        if (jobIdRef.current !== jobId) return false; // 끝났거나 교체됨
        if (data.status === 'done' || data.status === 'error') {
          settle(data);
          return false;
        }
        stage(data.stage, data.response_text);
        deliver(data.segments); // 소켓이 놓친 조각을 채운다
      } catch (err) {
        // 404: 서버가 세션·작업을 잊음(재시작·만료) — 재시도해도 소용없다. 그 밖은 네트워크 오류 → 다음 주기에 재시도
        if (err instanceof api.ApiError && err.status === 404 && jobIdRef.current === jobId) {
          fail(err.message, 404);
          return false;
        }
      }
      return jobIdRef.current === jobId;
    },
    [sessionId, settle, stage, deliver, fail],
  );

  const poll = useCallback(
    (jobId: string) => {
      const schedule = () => {
        pollRef.current = setTimeout(() => void tick(), cbRef.current.isWsOpen() ? SAFETY_POLL_MS : POLL_MS);
      };
      const tick = async () => {
        pollRef.current = null;
        if (jobIdRef.current !== jobId) return; // 끝났거나 교체됨
        if (await check(jobId)) schedule();
      };
      stopPolling();
      schedule();
    },
    [check, stopPolling],
  );

  const handleMessage = useCallback(
    (msg: ServerMessage) => {
      if (msg.type === 'job_stage') {
        if (msg.job_id === jobIdRef.current) stage(msg.stage, msg.response_text);
        return;
      }
      if (msg.type !== 'job_segment' && msg.type !== 'job_complete') return;
      if (msg.job_id === jobIdRef.current) {
        if (msg.type === 'job_complete') {
          settle(msg);
        } else if (msg.index === nextIndexRef.current) {
          deliver([msg]);
        } else if (msg.index > nextIndexRef.current && gapCheckedRef.current !== nextIndexRef.current) {
          // 공백 — 소켓이 끊겼다 붙어 중간 조각을 잃었다. 건너뛰지 말고 바로 한 번 조회해 순서대로 채운다
          // (주기 폴링과 따로 도는 1회 조회 — 주기는 그대로, 실패하면 다음 주기·완료 목록이 채운다)
          gapCheckedRef.current = nextIndexRef.current;
          void check(msg.job_id);
        }
      } else if (busyRef.current && jobIdRef.current === null) {
        // POST 응답보다 먼저 온 조각·완료 — 도착 순서대로 보관
        const list = earlyRef.current.get(msg.job_id) ?? [];
        list.push(msg);
        earlyRef.current.set(msg.job_id, list);
      }
    },
    [settle, stage, deliver, check],
  );

  useEffect(
    () => () => {
      stopPolling();
      busyRef.current = false;
      jobIdRef.current = null;
      nextIndexRef.current = 0;
      earlyRef.current.clear();
    },
    [sessionId, stopPolling],
  );

  const submit = useCallback(
    (text: string) => {
      if (busyRef.current) return false;
      busyRef.current = true;
      lastStageRef.current = null;
      nextIndexRef.current = 0;
      gapCheckedRef.current = -1;
      earlyRef.current.clear();
      void (async () => {
        try {
          const { job_id } = await api.sendMessage(sessionId ?? '', text);
          if (!busyRef.current) return; // 그사이 통화 종료
          jobIdRef.current = job_id;
          const early = earlyRef.current.get(job_id) ?? [];
          earlyRef.current.clear();
          for (const msg of early) {
            if (jobIdRef.current !== job_id) return; // 보관했던 완료로 끝났다
            handleMessage(msg);
          }
          if (jobIdRef.current === job_id) poll(job_id);
        } catch (err) {
          if (!busyRef.current) return; // 그사이 통화 종료 — 홈 화면에 토스트를 띄우지 않는다
          fail(err instanceof Error ? err.message : undefined, err instanceof api.ApiError ? err.status : undefined);
        }
      })();
      return true;
    },
    [sessionId, poll, handleMessage, fail],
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
