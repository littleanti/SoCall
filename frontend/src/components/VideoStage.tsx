// 통화 영상 무대 — idle 한 클립 loop + 응답 조각 큐 (TRD §5.4, call.js 이식).
//
// - 비디오 3개(idle/resp-a/resp-b)는 명령형 ref 로 다룬다(렌더 비유발).
// - idle 은 처음·끝이 같은 정지 자세인 한 클립을 blob objectURL 로 받아 <video loop> 로 끊김 없이 돈다(LOG D31).
//   예전 2개 클립 교대는 숨은 쪽의 autoPlay 때문에 실제로는 교대하지 않고 보이는 클립이 5.9초마다 뚝 끊겼다.
//   목록이 여럿이면(이주 못 한 옛 연락처) 첫 클립만 쓴다. idle 은 늘 맨 아래에서 opacity 1 로 계속 돌고,
//   응답 영상이 그 위로 나타났다 사라진다 — 돌아올 때 다시 틀 필요가 없다. 다만 브라우저가 멈춰 뒀으면
//   (탭 전환·iOS 중단) 다시 보이는 순간·visibilitychange 에서 이어서 튼다. idle 이 오류·멈춤이어도 화면을 비우지
//   않는다(마지막 프레임, 로드 전이면 지금처럼 검은 배경).
// - 응답은 문장 조각으로 온다(LOG D30): enqueueResponse 로 쌓고, 조각 하나가 재생되는 동안 다음 조각을 숨은
//   resp 버퍼에 미리 로드한다. 앞 조각이 끝나면 다음 조각이 canplay + gate(음성 디코드) 를 마치는 대로 틀고,
//   playing 에서 즉시 교체한다(같은 얼굴·자세라 크로스페이드 없이 — 이중 노출 방지). 다음 조각이 아직 없거나
//   250ms 안에 못 틀면 idle 로 돌아가 기다리고(마지막 프레임에 멈춰 있지 않게), 틀 수 있게 되면 idle 에서
//   크로스페이드로 이어 간다. sealResponse 뒤 큐가 비면 onResponseEnded.
// - 재생이 기다리는 head 가 20초 안에 시작하지 못하면(셀룰러 끊김·숨은 영상 로드 지연으로 canplay·error 가 안 옴)
//   버리고 다음으로 간다 — 턴이 끝나지 않아 마이크가 꺼진 채 멈추지 않게(LOG D30 리뷰). 버린 조각은 소리도 안 난다.
// - idle ↔ 응답 전환은 응답 영상의 opacity 크로스페이드(300ms) — display 토글로 뚝 끊기던 화면을 부드럽게(LOG D24).
// - 영상은 항상 muted+playsInline(모바일 자동재생 보장) — 소리는 호출부가 Web Audio 로 낸다(onStart = playing).
// - 재생 불가(오류·play 거부) 조각은 건너뛴다. 한 조각도 못 틀고 턴이 끝나면 onResponseError — 무대가 멈추지 않게.
// - 부모는 forwardRef 핸들(loadIdle / enqueueResponse / sealResponse / endResponse)로만 조작한다.
// - D28: 통화 화면 전체를 덮는다(absolute inset-0). 사진 비율이 화면과 많이 달라 cover 로 40% 넘게 잘리면
//   contain 으로 바꿔 얼굴이 잘리지 않게 한다(남는 곳은 검정). 응답 대기 3-dot 은 자막 자리로 옮겼다(얼굴을 덮지 않게).

import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef } from 'react';

export interface VideoStageHandle {
  /** idle 클립을 blob 으로 받아 loop 재생한다(이전 idle 은 버림). 여럿이면 첫 것만(LOG D31).
   *  signal 이 abort 되면 조용히 멈춘다. 실패 시 throw. */
  loadIdle: (urls: string[], signal: AbortSignal) => Promise<void>;
  /** 응답 조각 하나를 큐에 넣는다. 차례가 오고 영상이 재생 가능하고 gate(음성 디코드)가 끝나면 시작한다.
   *  onStart 는 영상 playing 이벤트에서 불린다(거기서 소리를 시작). */
  enqueueResponse: (videoUrl: string, onStart: () => void, gate?: Promise<unknown>) => void;
  /** 이 턴엔 더 넣을 조각이 없다. 큐가 다 끝나면 props.onResponseEnded(). */
  sealResponse: () => void;
  /** 대기·재생 중인 조각을 모두 버리고 idle 로 돌아간다. */
  endResponse: () => void;
}

interface Props {
  onResponseEnded: () => void;
  onResponseError: () => void;
}

/** 큐에 든 응답 조각 (LOG D30). */
interface Segment {
  url: string;
  onStart: () => void;
  gateDone: boolean;
  /** 미리 로드 중인 resp 버퍼 — 차례가 가까운 head 에만 붙는다 */
  el: HTMLVideoElement | null;
  /** play() 를 불렀고 playing 을 기다리는 중 */
  starting: boolean;
}

const VIDEO_CLASS = 'absolute inset-0 w-full h-full object-cover transition-opacity duration-300';
/** 앞 조각이 끝났는데 다음 조각을 이만큼 못 틀면 idle 로 (LOG D30 리뷰). */
const IDLE_FALLBACK_MS = 250;
/** 재생이 기다리는 head 가 이만큼 시작하지 못하면 버린다 (LOG D30 리뷰). */
const HEAD_WATCHDOG_MS = 20_000; // 음성 로드 제한(useWebAudio 15초)보다 길어야 한다 — 짧으면 음성만 늦은 조각을 통째로 버린다
/** cover 로 보이는 비율이 이보다 작으면(= 40% 넘게 잘리면) contain (LOG D28). */
export const MIN_COVER_VISIBLE = 0.6;

/** 화면비·영상비(가로/세로)로 맞춤 방식을 고른다. */
export function chooseFit(containerAspect: number, videoAspect: number): 'cover' | 'contain' {
  if (!(containerAspect > 0) || !(videoAspect > 0)) return 'cover';
  const visible = Math.min(containerAspect / videoAspect, videoAspect / containerAspect);
  return visible < MIN_COVER_VISIBLE ? 'contain' : 'cover';
}

/** instant: 크로스페이드 없이 바로 — 응답 조각끼리 바꿀 때(LOG D30). transition 을 opacity 와 같이 바꿔야 적용된다. */
function show(v: HTMLVideoElement | null, on: boolean, instant = false) {
  if (!v) return;
  v.style.transition = instant ? 'none' : '';
  v.style.opacity = on ? '1' : '0';
}

const VideoStage = forwardRef<VideoStageHandle, Props>(function VideoStage({ onResponseEnded, onResponseError }, ref) {
  const rootRef = useRef<HTMLDivElement>(null);
  const idleRef = useRef<HTMLVideoElement>(null);
  const respARef = useRef<HTMLVideoElement>(null);
  const respBRef = useRef<HTMLVideoElement>(null);

  const idleUrlRef = useRef<string | null>(null); // idle 클립 objectURL

  // 응답 턴 상태 (LOG D30)
  const turnActiveRef = useRef(false); // 첫 enqueue ~ endResponse
  const turnTokenRef = useRef(0); // 턴이 바뀌면 늦게 풀린 gate·play() 콜백이 아무것도 못 하게
  const queueRef = useRef<Segment[]>([]); // 아직 화면에 안 뜬 조각들(head 는 로드·시작 중일 수 있다)
  const curElRef = useRef<HTMLVideoElement | null>(null); // 화면의 응답 영상(재생 중이거나 끝나 마지막 프레임)
  const lastElRef = useRef<HTMLVideoElement | null>(null); // 마지막으로 화면에 뜬 resp 버퍼 — 다음 조각은 반대쪽에
  const curEndedRef = useRef(false);
  const sealedRef = useRef(false);
  const playedAnyRef = useRef(false);
  const notifiedRef = useRef(false); // onResponseEnded/Error 는 턴마다 한 번
  const idleTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null); // 조각 사이 idle 복귀 예약
  const watchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null); // head 워치독
  const watchSegRef = useRef<Segment | null>(null); // 워치독이 지켜보는 head

  const cbRef = useRef({ onResponseEnded, onResponseError });
  cbRef.current = { onResponseEnded, onResponseError };

  const revokeIdle = useCallback(() => {
    if (idleUrlRef.current) URL.revokeObjectURL(idleUrlRef.current);
    idleUrlRef.current = null;
  }, []);

  // idle 이 브라우저에 의해 멈춰 있으면(탭 전환·iOS 중단) 이어서 튼다 — 처음부터가 아니라 그 자리에서(LOG D31).
  const resumeIdle = useCallback(() => {
    const idle = idleRef.current;
    if (idle && idleUrlRef.current && idle.paused) void idle.play().catch(() => {});
  }, []);

  const clearWatchdog = useCallback(() => {
    if (watchTimerRef.current !== null) clearTimeout(watchTimerRef.current);
    watchTimerRef.current = null;
    watchSegRef.current = null;
  }, []);

  const clearTimers = useCallback(() => {
    clearWatchdog();
    if (idleTimerRef.current !== null) clearTimeout(idleTimerRef.current);
    idleTimerRef.current = null;
  }, [clearWatchdog]);

  // head 를 버린다(재생 불가·멈춤). 영상은 멈추고 비워 숨은 채 재생되지 않게 — onStart(소리)는 부르지 않는다. 부른 쪽이 pump().
  const dropHead = useCallback(() => {
    const seg = queueRef.current.shift();
    clearWatchdog();
    const el = seg?.el;
    if (el && el !== curElRef.current) {
      el.pause();
      el.removeAttribute('src');
      el.load();
    }
  }, [clearWatchdog]);

  // 화면의 응답 영상을 내리고 idle 로 — 조각 사이 대기(LOG D30). 턴은 계속된다.
  const backToIdle = useCallback(() => {
    if (idleTimerRef.current !== null) clearTimeout(idleTimerRef.current);
    idleTimerRef.current = null;
    const cur = curElRef.current;
    if (!cur) return;
    show(cur, false); // 아래에서 돌고 있던 idle 이 드러난다
    curElRef.current = null;
    resumeIdle();
  }, [resumeIdle]);

  // 조각 스케줄러 (LOG D30) — enqueue·gate·canplay·playing·ended·error·seal 때마다 부른다. 상태만 보고 다음 할 일을 한다.
  const pump = useCallback(() => {
    if (!turnActiveRef.current) return;
    const queue = queueRef.current;
    const head = queue[0];
    // 1) head 를 화면에 없는 resp 버퍼에 미리 로드 — 마지막에 뜬 버퍼의 반대쪽(재생 중이거나 막 페이드아웃 중이라)
    if (head && !head.el) {
      const free = lastElRef.current === respARef.current ? respBRef.current : respARef.current;
      if (free) {
        head.el = free;
        free.muted = true; // autoplay 보장
        free.src = head.url;
        free.load();
      }
    }
    if (curElRef.current && !curEndedRef.current) return; // 앞 조각 재생 중 — ended 를 기다린다
    // 2) 앞 조각이 끝났거나 없음 → head 가 준비되면(canplay + gate) 시작. 화면 교체는 playing 에서.
    if (head) {
      const token = turnTokenRef.current;
      // 재생이 이 조각을 기다린다 — 20초 안에 시작 못 하면 버리고 다음으로(canplay·error 가 끝내 안 오는 경우)
      if (watchSegRef.current !== head) {
        clearWatchdog();
        watchSegRef.current = head;
        watchTimerRef.current = setTimeout(() => {
          watchTimerRef.current = null;
          watchSegRef.current = null;
          if (token !== turnTokenRef.current || queueRef.current[0] !== head) return;
          console.warn('[SoCall] response segment stalled, skipping:', head.url);
          dropHead();
          pump();
        }, HEAD_WATCHDOG_MS);
      }
      // 앞 조각은 끝났는데 다음 조각이 아직 — 마지막 프레임에 멈춰 있지 않게 잠깐 뒤 idle 로(playing 이 먼저 오면 취소)
      if (curElRef.current && idleTimerRef.current === null) {
        idleTimerRef.current = setTimeout(() => {
          idleTimerRef.current = null;
          if (token === turnTokenRef.current) backToIdle();
        }, IDLE_FALLBACK_MS);
      }
      const el = head.el;
      if (!el || head.starting || !head.gateDone || el.readyState < 3) return;
      head.starting = true;
      void el.play().catch((e) => {
        if (token !== turnTokenRef.current || queueRef.current[0] !== head) return; // 지난 턴·이미 처리됨
        // 자동 재생 거부(iOS 저전력 등)는 error 이벤트가 없다 — 이 조각을 건너뛴다
        console.error('[SoCall] video play failed:', e);
        dropHead();
        pump();
      });
      return;
    }
    // 3) 큐가 비었다 — 끝이면 알리고, 아니면 idle 로 돌아가 다음 조각을 기다린다
    if (sealedRef.current) {
      if (notifiedRef.current) return;
      notifiedRef.current = true;
      if (playedAnyRef.current) cbRef.current.onResponseEnded();
      else cbRef.current.onResponseError();
      return;
    }
    backToIdle();
  }, [backToIdle, clearWatchdog, dropHead]);

  useEffect(() => {
    // idle 오류 — 화면은 비우지 않는다(마지막 프레임·검은 배경 그대로). 응답 재생은 영향 없음.
    const onIdleError = (e: Event) =>
      console.warn('[SoCall] idle video error:', (e.currentTarget as HTMLVideoElement).error);
    const onVisibility = () => {
      if (document.visibilityState === 'visible') resumeIdle();
    };
    const isHeadEl = (el: EventTarget | null) => {
      const head = queueRef.current[0];
      return turnActiveRef.current && !!head && head.el === el;
    };
    const onRespCanplay = (e: Event) => {
      if (isHeadEl(e.currentTarget)) pump();
    };
    // head 의 프레임이 흐르기 시작함 → 화면 교체 + 소리 시작(입 모양과 맞춘다, LOG D25)
    const onRespPlaying = (e: Event) => {
      const el = e.currentTarget as HTMLVideoElement;
      const head = queueRef.current[0];
      if (!head || !isHeadEl(el) || !head.starting) return; // 재생 중 버퍼링 뒤 다시 오는 playing 은 무시
      clearTimers(); // 워치독·idle 복귀 예약 취소 — idle 로 이미 돌아갔으면 아래에서 크로스페이드로 들어온다
      queueRef.current.shift();
      const prev = curElRef.current;
      if (prev) {
        // 응답 → 응답: 같은 얼굴이라 즉시 교체(LOG D30)
        show(el, true, true);
        show(prev, false, true);
      } else {
        show(el, true); // idle 위로 크로스페이드 — idle 은 아래에서 계속 돈다
      }
      curElRef.current = el;
      lastElRef.current = el;
      curEndedRef.current = false;
      playedAnyRef.current = true;
      head.onStart();
      pump(); // 비워진 버퍼에 다음 조각 미리 로드
    };
    const onRespEnded = (e: Event) => {
      if (!turnActiveRef.current || e.currentTarget !== curElRef.current || curEndedRef.current) return;
      curEndedRef.current = true;
      pump();
    };
    // 재생 불가 조각은 건너뛴다(예전엔 ended 가 오지 않아 통화가 멈췄다). 재생 중 오류면 끝난 것으로 본다.
    const onRespError = (e: Event) => {
      if (!turnActiveRef.current) return;
      const el = e.currentTarget as HTMLVideoElement;
      if (el === curElRef.current) {
        if (curEndedRef.current) return;
        console.error('[SoCall] response video error:', el.error);
        curEndedRef.current = true;
        pump();
      } else if (isHeadEl(el)) {
        console.error('[SoCall] response segment failed:', el.error);
        dropHead();
        pump();
      }
    };
    const idle = idleRef.current;
    const resps = [respARef.current, respBRef.current].filter((v): v is HTMLVideoElement => !!v);
    idle?.addEventListener('error', onIdleError);
    document.addEventListener('visibilitychange', onVisibility);
    for (const v of resps) {
      v.addEventListener('canplay', onRespCanplay);
      v.addEventListener('playing', onRespPlaying);
      v.addEventListener('ended', onRespEnded);
      v.addEventListener('error', onRespError);
    }

    return () => {
      idle?.removeEventListener('error', onIdleError);
      document.removeEventListener('visibilitychange', onVisibility);
      for (const v of resps) {
        v.removeEventListener('canplay', onRespCanplay);
        v.removeEventListener('playing', onRespPlaying);
        v.removeEventListener('ended', onRespEnded);
        v.removeEventListener('error', onRespError);
      }
      turnTokenRef.current += 1; // 언마운트(통화 종료) 뒤 늦은 gate·타이머가 부모 콜백을 부르지 않게
      turnActiveRef.current = false;
      queueRef.current = [];
      clearTimers();
      revokeIdle();
    };
  }, [resumeIdle, revokeIdle, pump, clearTimers, dropHead]);

  // 맞춤 방식 — 영상 크기(loadedmetadata)나 화면 크기(회전·키보드)가 바뀌면 다시 고른다. 영상마다 자기 비율로(리뷰 D28).
  useEffect(() => {
    const root = rootRef.current;
    const videos = [idleRef.current, respARef.current, respBRef.current].filter((v): v is HTMLVideoElement => !!v);
    const fitOne = (v: HTMLVideoElement) => {
      if (!root || !(v.videoWidth > 0) || !(v.videoHeight > 0)) return;
      v.style.objectFit = chooseFit(root.clientWidth / Math.max(1, root.clientHeight), v.videoWidth / v.videoHeight);
    };
    const apply = () => videos.forEach(fitOne);
    const onMeta = (e: Event) => fitOne(e.currentTarget as HTMLVideoElement);
    for (const v of videos) v.addEventListener('loadedmetadata', onMeta);
    const ro = typeof ResizeObserver !== 'undefined' && root ? new ResizeObserver(apply) : null;
    if (ro && root) ro.observe(root);
    return () => {
      for (const v of videos) v.removeEventListener('loadedmetadata', onMeta);
      ro?.disconnect();
    };
  }, []);

  // 첫 enqueue(또는 조각 없는 seal)에서 턴을 연다
  const beginTurn = useCallback(() => {
    if (turnActiveRef.current) return;
    turnTokenRef.current += 1;
    turnActiveRef.current = true;
    queueRef.current = [];
    sealedRef.current = false;
    playedAnyRef.current = false;
    notifiedRef.current = false;
  }, []);

  useImperativeHandle(
    ref,
    () => ({
      loadIdle: async (urls, signal) => {
        const url = urls[0];
        const idle = idleRef.current;
        if (!url || !idle) return;
        // blob 으로 받아 둔다 — loop 때마다 네트워크를 타지 않게(되감기가 로컬이라 이음매가 짧다)
        const r = await fetch(url, { signal });
        if (!r.ok) throw new Error(`idle ${r.status}`); // 404 본문을 영상 blob 으로 쓰지 않는다
        const blob = await r.blob();
        if (signal.aborted) return;
        const prev = idleUrlRef.current;
        idleUrlRef.current = URL.createObjectURL(blob);
        idle.src = idleUrlRef.current;
        void idle.play().catch(() => {}); // 거부(저전력 등)돼도 다음 resumeIdle 에서 다시 시도
        if (prev) URL.revokeObjectURL(prev); // 새 src 로 바꾼 뒤에 옛 것을 회수한다
      },
      enqueueResponse: (videoUrl, onStart, gate) => {
        beginTurn();
        const seg: Segment = { url: videoUrl, onStart, gateDone: !gate, el: null, starting: false };
        queueRef.current.push(seg);
        if (gate) {
          const token = turnTokenRef.current;
          const open = () => {
            if (token !== turnTokenRef.current) return; // 그사이 턴이 끝났다
            seg.gateDone = true;
            pump();
          };
          void gate.then(open, open);
        }
        pump();
      },
      sealResponse: () => {
        beginTurn();
        sealedRef.current = true;
        pump();
      },
      endResponse: () => {
        turnTokenRef.current += 1;
        turnActiveRef.current = false;
        queueRef.current = [];
        sealedRef.current = false;
        clearTimers();
        for (const v of [respARef.current, respBRef.current]) {
          if (!v) continue;
          v.pause(); // 대기 중 play() 는 AbortError 로 끝난다 — 토큰이 바뀌어 무시된다
          show(v, false);
        }
        curElRef.current = null;
        curEndedRef.current = false;
        resumeIdle(); // idle 은 아래에서 계속 돌고 있었다 — 멈춰 있었을 때만 이어서 튼다
      },
    }),
    [resumeIdle, pump, beginTurn, clearTimers],
  );

  return (
    <div ref={rootRef} className="absolute inset-0 bg-black overflow-hidden">
      <video ref={idleRef} loop muted playsInline preload="auto" className={VIDEO_CLASS} style={{ opacity: 1 }} />
      <video ref={respARef} muted playsInline preload="auto" className={VIDEO_CLASS} style={{ opacity: 0 }} />
      <video ref={respBRef} muted playsInline preload="auto" className={VIDEO_CLASS} style={{ opacity: 0 }} />
    </div>
  );
});

export default VideoStage;
