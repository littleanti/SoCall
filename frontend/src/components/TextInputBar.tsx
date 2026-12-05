// 텍스트 입력 바 — 서버 상한(MAX_MESSAGE_CHARS=500)과 같은 maxLength 로 이유 모를 400 을 막는다.
// D28: 영상 위에 겹친다(배경 없음, 흰 입력칸). 글자 모드에서만 보이고, "글자" 버튼이 ref 로 포커스한다.

import { forwardRef, type FormEvent } from 'react';

export const MAX_MESSAGE_CHARS = 500;

interface Props {
  value: string;
  onChange: (value: string) => void;
  onSubmit: (e: FormEvent) => void;
  disabled: boolean;
}

const TextInputBar = forwardRef<HTMLInputElement, Props>(function TextInputBar(
  { value, onChange, onSubmit, disabled },
  ref,
) {
  return (
    <form onSubmit={onSubmit} className="flex items-center gap-2 px-4">
      <input
        ref={ref}
        type="text"
        aria-label="보낼 말"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="말씀을 입력하세요..."
        autoComplete="off"
        enterKeyHint="send"
        maxLength={MAX_MESSAGE_CHARS}
        className="flex-1 min-w-0 min-h-12 px-4 py-3 rounded-full bg-white text-lg text-slate-900 placeholder:text-slate-500 shadow-lg focus:outline-none focus:ring-2 focus:ring-indigo-300"
      />
      <button
        type="submit"
        disabled={disabled || !value.trim()}
        aria-label="전송"
        className="flex-shrink-0 w-12 h-12 text-lg rounded-full bg-socall-gradient text-white flex items-center justify-center shadow-glow-sm disabled:opacity-40 disabled:cursor-not-allowed transition-opacity"
      >
        ▶
      </button>
    </form>
  );
});

export default TextInputBar;
