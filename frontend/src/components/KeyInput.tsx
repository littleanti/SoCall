// Gemini API 키 입력 (선택 입력 — 게이트 아님).
// 마운트 시 keyStore.getApiKey() 로 prefill, 변경/blur 시 저장(비우면 삭제).
// 미입력 시 백엔드가 로컬 모델(Ollama)로 폴백한다. WIREFRAMES §2 참조.

import { useState } from 'react';
import { GEMINI_API_KEY_HELP_URL } from '@/lib/config';
import { clearApiKey, getApiKey, setApiKey } from '@/lib/keyStore';

export default function KeyInput() {
  // 함수 초기화로 마운트 시 1회만 localStorage 를 읽는다.
  const [key, setKey] = useState<string>(() => getApiKey() ?? '');

  // 저장 정책: 비어 있으면 삭제, 값이 있으면 저장.
  const persist = (value: string) => {
    const trimmed = value.trim();
    if (trimmed) setApiKey(trimmed);
    else clearApiKey();
  };

  return (
    <div className="rounded-2xl bg-white border border-slate-200 p-4 shadow-soft-sm space-y-2">
      <label htmlFor="api_key" className="block text-xs font-semibold uppercase tracking-wide text-slate-400">
        Gemini API 키 (선택)
      </label>
      <input
        id="api_key"
        type="password"
        autoComplete="off"
        spellCheck={false}
        placeholder="AIza..."
        value={key}
        onChange={(e) => {
          setKey(e.target.value);
          persist(e.target.value);
        }}
        onBlur={(e) => persist(e.target.value)}
        className="w-full bg-slate-50 border-[1.5px] border-slate-200 rounded-xl px-4 py-3 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-indigo-500 focus:bg-white transition-all"
      />
      <p className="text-xs text-slate-500">미입력 시 로컬 모델(Ollama)로 동작</p>
      <a
        href={GEMINI_API_KEY_HELP_URL}
        target="_blank"
        rel="noreferrer"
        className="inline-flex items-center gap-1.5 text-xs font-medium text-indigo-600 hover:text-indigo-500 transition-colors"
      >
        <svg
          xmlns="http://www.w3.org/2000/svg"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          className="w-3.5 h-3.5"
        >
          <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
          <polyline points="15 3 21 3 21 9" />
          <line x1="10" y1="14" x2="21" y2="3" />
        </svg>
        AI Studio에서 키 발급
      </a>
      <p className="text-xs text-amber-600">⚠ 입력 시 대화 내역이 Google로 전송됩니다 (gemini-3.1-flash-lite 사용)</p>
    </div>
  );
}
