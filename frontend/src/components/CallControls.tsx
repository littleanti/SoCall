// 통화 하단 버튼 줄 — 영상통화 앱처럼 영상 위에 겹친 동그란 버튼 + 글자 라벨 (LOG D28, WIREFRAMES §4.6).
// 음성 · 글자 · 대화 기록 · 종료(빨강, 2단계). 음성 인식이 안 되는 브라우저는 음성·글자 버튼을 숨긴다(글자 고정).
// 음성 버튼(LOG D29): 글자 모드에선 "음성으로 말하기", 음성 모드에선 음소거 토글 — 음소거면 빗금 마이크 + 라벨 "음소거".
// 낮은 화면(높이 500px 이하 — 가로 휴대폰·키보드)은 동그라미를 48px 로 줄이고 글자 라벨을 숨긴다(이름은 aria-label 로 남음).

import type { ReactNode } from 'react';
import type { InputMode } from '@/hooks/useVoiceInput';
import { ChatIcon, KeyboardIcon, MicIcon, MicOffIcon, PhoneIcon } from '@/components/icons';

const IDLE = 'bg-white/20 text-white backdrop-blur-sm hover:bg-white/30';
const ACTIVE = 'bg-white text-slate-900';

function RoundButton({
  label,
  ariaLabel,
  onClick,
  pressed,
  hasDialog,
  expanded,
  circleClass,
  children,
}: {
  label: string;
  ariaLabel?: string;
  onClick: () => void;
  pressed?: boolean;
  hasDialog?: boolean;
  expanded?: boolean;
  circleClass: string;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={pressed}
      aria-haspopup={hasDialog ? 'dialog' : undefined}
      aria-expanded={hasDialog ? expanded : undefined}
      aria-label={ariaLabel ?? label}
      className="flex flex-1 min-w-0 max-w-[6rem] flex-col items-center gap-1.5 text-white"
    >
      <span
        className={`relative flex items-center justify-center w-16 h-16 [@media(max-height:500px)]:w-12 [@media(max-height:500px)]:h-12 rounded-full transition-colors ${circleClass}`}
      >
        {children}
      </span>
      <span className="text-base font-semibold leading-tight text-center [text-shadow:0_1px_3px_rgb(0_0_0/0.8)] [@media(max-height:500px)]:sr-only">
        {label}
      </span>
    </button>
  );
}

export default function CallControls({
  speechSupported,
  mode,
  listening,
  muted,
  confirmEnd,
  historyOpen,
  onVoice,
  onText,
  onHistory,
  onEnd,
}: {
  speechSupported: boolean;
  mode: InputMode;
  listening: boolean;
  /** 음성 모드에서 마이크를 끈 상태 */
  muted: boolean;
  confirmEnd: boolean;
  historyOpen: boolean;
  onVoice: () => void;
  onText: () => void;
  onHistory: () => void;
  onEnd: () => void;
}) {
  return (
    <div className="flex items-start justify-around gap-1 px-2">
      {speechSupported && (
        <>
          {/* 라벨이 상태마다 바뀌는 버튼이라 aria-pressed 대신 행동 이름을 쓴다 */}
          <RoundButton
            label={mode === 'voice' && muted ? '음소거' : '음성'}
            ariaLabel={mode !== 'voice' ? '음성으로 말하기' : muted ? '음소거 풀기' : '음성 끄기(음소거)'}
            onClick={onVoice}
            circleClass={mode !== 'voice' ? IDLE : muted ? 'bg-white text-red-600' : ACTIVE}
          >
            {/* 듣는 중에만 퍼지는 링 */}
            {listening && <span className="absolute inset-0 rounded-full bg-indigo-400/60 animate-ping" />}
            {mode === 'voice' && muted ? <MicOffIcon /> : <MicIcon className="relative w-7 h-7" />}
          </RoundButton>
          <RoundButton
            label="글자"
            ariaLabel="글자로 쓰기"
            onClick={onText}
            pressed={mode === 'text'}
            circleClass={mode === 'text' ? ACTIVE : IDLE}
          >
            <KeyboardIcon />
          </RoundButton>
        </>
      )}
      <RoundButton label="대화 기록" onClick={onHistory} hasDialog expanded={historyOpen} circleClass={IDLE}>
        <ChatIcon />
      </RoundButton>
      <RoundButton
        label={confirmEnd ? '한 번 더' : '종료'}
        ariaLabel={confirmEnd ? '한 번 더 누르면 통화가 끝나요' : '통화 종료'}
        onClick={onEnd}
        circleClass={confirmEnd ? 'bg-red-700 text-white animate-pulse' : 'bg-red-500 text-white hover:bg-red-600'}
      >
        <PhoneIcon className="w-7 h-7 rotate-[135deg]" />
      </RoundButton>
    </div>
  );
}

/** 비보안 컨텍스트(http://<LAN IP> 등)는 브라우저가 마이크를 원천 차단 — 이유를 안내 (B3). */
export function InsecureContextNotice() {
  return (
    <p className="px-4 text-center text-sm text-white/85 [text-shadow:0_1px_3px_rgb(0_0_0/0.8)]">
      🎤 음성 모드는 HTTPS 또는 localhost 접속에서만 사용할 수 있어요
    </p>
  );
}
