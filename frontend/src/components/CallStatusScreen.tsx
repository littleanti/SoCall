// 통화 준비·오류·만료 화면 (LOG D24·D26) — 발신 화면처럼 "○○에게 전화 거는 중..." 과 지금 하는 일을 보여 주고,
// 기다리는 동안에도 언제든 끊고 홈으로 돌아갈 수 있다(준비는 연락처에 남아 다음 통화 때 이어 쓴다).

import { useEffect, useState } from 'react';
import type { SessionState } from '@/lib/api';
import type { PrepPhase } from '@/hooks/useSessionPrep';
import { CloseIcon } from '@/components/icons';

interface Props {
  phase: Exclude<PrepPhase, 'ready'>;
  sessionId: string;
  info: SessionState | null;
  onHome: () => void;
}

function stageText(info: SessionState | null): string {
  if (!info) return '연결하고 있어요';
  if (!info.persona_done) return '말투를 익히고 있어요';
  if (info.idle_done < info.idle_total) return `얼굴을 준비하고 있어요 (${info.idle_done + 1}/${info.idle_total})`;
  return '곧 연결돼요';
}

export default function CallStatusScreen({ phase, sessionId, info, onHome }: Props) {
  const [elapsed, setElapsed] = useState(0);
  const [photoOk, setPhotoOk] = useState(true);
  const waiting = phase === 'loading' || phase === 'preparing';
  const name = info?.contact_name;

  useEffect(() => {
    if (!waiting) return;
    const started = Date.now();
    const id = setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => clearInterval(id);
  }, [waiting]);

  const title =
    phase === 'missing'
      ? '통화가 끝났어요'
      : phase === 'error'
        ? '통화를 준비하지 못했어요'
        : name
          ? `${name}에게 전화 거는 중...`
          : '전화 거는 중...';
  const detail =
    phase === 'missing'
      ? '통화 정보가 없어요. 홈에서 다시 걸어 주세요.'
      : phase === 'error'
        ? info?.error || '홈에서 다시 걸어 주세요.'
        : stageText(info);

  return (
    <section className="flex flex-col items-center justify-center gap-6 h-dvh max-w-lg mx-auto w-full px-6 bg-slate-900 text-white text-center">
      <div className="relative flex items-center justify-center w-40 h-40">
        {waiting && <span className="absolute inset-0 rounded-full bg-indigo-400/40 animate-ping" />}
        <div className="relative w-36 h-36 rounded-full overflow-hidden ring-4 ring-white/20 bg-slate-700 flex items-center justify-center text-5xl">
          {/* 세션 존재가 확인된 뒤(preparing·error)에만 사진을 요청한다 — 없는 세션에 404 를 남기지 않게 */}
          {(phase === 'preparing' || phase === 'error') && photoOk ? (
            <img
              src={`/media/${sessionId}/source.jpg`}
              alt=""
              className="w-full h-full object-cover"
              onError={() => setPhotoOk(false)}
            />
          ) : (
            <span aria-hidden>📞</span>
          )}
        </div>
      </div>
      <div className="space-y-2" aria-live="polite">
        <h1 className="text-2xl font-bold break-all">{title}</h1>
        <p className={`text-lg ${phase === 'error' ? 'text-amber-300' : 'text-white/80'}`}>{detail}</p>
        {waiting && <p className="text-base text-white/50">{elapsed}초 · 처음 한 번만 1분쯤 걸려요</p>}
      </div>
      {waiting ? (
        <button
          type="button"
          onClick={onHome}
          aria-label="전화 끊기"
          className="flex flex-col items-center gap-2 mt-4 text-lg font-semibold text-white/90"
        >
          <span className="flex items-center justify-center w-[4.5rem] h-[4.5rem] rounded-full bg-red-500 hover:bg-red-600 active:scale-95 transition">
            <CloseIcon className="w-8 h-8" />
          </span>
          끊기
        </button>
      ) : (
        <button
          type="button"
          onClick={onHome}
          className="min-h-14 px-10 rounded-full bg-white text-slate-900 text-lg font-semibold"
        >
          홈으로
        </button>
      )}
    </section>
  );
}
