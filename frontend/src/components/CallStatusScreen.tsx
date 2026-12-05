// 통화 준비·오류·만료 화면 (LOG D24) — "전화 거는 중..." 동안 무엇을 하는지 보여 줘 이탈을 막는다.

import { useEffect, useState } from 'react';
import type { SessionState } from '@/lib/api';
import type { PrepPhase } from '@/hooks/useSessionPrep';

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

  useEffect(() => {
    if (!waiting) return;
    const started = Date.now();
    const id = setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => clearInterval(id);
  }, [waiting]);

  const title =
    phase === 'missing' ? '통화가 끝났어요' : phase === 'error' ? '통화를 준비하지 못했어요' : '전화 거는 중...';
  const detail =
    phase === 'missing'
      ? '시간이 오래 지나 통화 정보가 지워졌어요. 처음 화면에서 다시 시작해 주세요.'
      : phase === 'error'
        ? info?.error || '잠시 후 처음부터 다시 시도해 주세요.'
        : stageText(info);

  return (
    <section className="flex flex-col items-center justify-center gap-6 h-[calc(100dvh-3.5rem)] max-w-lg mx-auto w-full px-6 bg-slate-900 text-white text-center">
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
        <h1 className="text-2xl font-bold">{title}</h1>
        <p className={`text-lg ${phase === 'error' ? 'text-amber-300' : 'text-white/80'}`}>{detail}</p>
        {waiting && (
          <p className="text-base text-white/50">
            {elapsed}초 · 처음에는 1분쯤 걸려요
          </p>
        )}
      </div>
      {!waiting && (
        <button
          type="button"
          onClick={onHome}
          className="min-h-12 px-8 py-3 rounded-full bg-white text-slate-900 text-lg font-semibold"
        >
          처음으로
        </button>
      )}
    </section>
  );
}
