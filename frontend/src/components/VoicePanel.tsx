// 음성 모드 UI — 모드 토글 + 마이크 패널 (TRD §11, VOICE_TROUBLESHOOTING B3~B5).

import type { InputMode } from '@/hooks/useVoiceInput';

const toggleClass = (on: boolean) =>
  `min-h-11 px-5 py-2 rounded-full text-base font-medium transition-colors ${
    on ? 'bg-indigo-600 text-white' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
  }`;

export function ModeToggle({
  mode,
  onVoice,
  onText,
}: {
  mode: InputMode;
  onVoice: () => void;
  onText: () => void;
}) {
  return (
    <div className="flex items-center justify-center gap-2 px-4 pt-3 bg-white border-t border-slate-200">
      <button type="button" onClick={onVoice} aria-pressed={mode === 'voice'} className={toggleClass(mode === 'voice')}>
        🎤 음성
      </button>
      <button type="button" onClick={onText} aria-pressed={mode === 'text'} className={toggleClass(mode === 'text')}>
        ⌨️ 텍스트
      </button>
    </div>
  );
}

/** 비보안 컨텍스트(http://<LAN IP> 등)는 브라우저가 마이크를 원천 차단 — 이유를 안내 (B3). */
export function InsecureContextNotice() {
  return (
    <p className="px-4 pt-3 bg-white border-t border-slate-200 text-center text-sm text-slate-500">
      🎤 음성 모드는 HTTPS 또는 localhost 접속에서만 사용할 수 있어요
    </p>
  );
}

export default function VoicePanel({
  listening,
  interimText,
  voiceHint,
}: {
  listening: boolean;
  interimText: string;
  voiceHint: string | null;
}) {
  return (
    <div className="flex flex-col items-center gap-3 px-4 py-5 bg-white border-t border-slate-200">
      {/* 펄스 마이크 인디케이터 — 청취 중에만 ping 애니메이션 */}
      <div className="relative flex items-center justify-center w-16 h-16">
        {listening && (
          <span className="absolute inline-flex w-full h-full rounded-full bg-indigo-400 opacity-60 animate-ping" />
        )}
        <span
          className={`relative inline-flex items-center justify-center w-14 h-14 rounded-full text-2xl ${
            listening ? 'bg-socall-gradient text-white shadow-glow animate-pulse' : 'bg-slate-200 text-slate-500'
          }`}
        >
          🎤
        </span>
      </div>
      {/* 라이브 자막 — 중간 인식 결과 */}
      <p className="min-h-[1.75rem] text-center text-lg text-slate-800 break-words">{interimText}</p>
      {/* 어르신 친화 안내 문구 — 무음/인식 실패 시 점검 힌트로 교체 (B4/B5) */}
      <p className={`text-center text-base ${voiceHint ? 'text-amber-600' : 'text-slate-400'}`}>
        {voiceHint ?? '말씀하시면 자동으로 전달돼요'}
      </p>
    </div>
  );
}
