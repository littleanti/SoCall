// 통화 중 대화 기록 — 새 메시지마다 맨 아래로 스크롤. 실패한 내 메시지에는 "다시 보내기" (LOG D24).

import { useEffect, useRef } from 'react';

export interface ChatMessage {
  id: number;
  role: 'user' | 'assistant';
  text: string;
  /** 응답을 받지 못한 내 메시지 */
  failed?: boolean;
}

interface Props {
  messages: ChatMessage[];
  onRetry: (id: number) => void;
  retryDisabled: boolean;
}

export default function ChatLog({ messages, onRetry, retryDisabled }: Props) {
  const areaRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = areaRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages]);

  return (
    <div
      ref={areaRef}
      className="flex flex-col gap-2.5 px-4 py-3 bg-slate-50 overflow-y-auto scrollbar-thin"
      style={{ maxHeight: '30vh' }}
    >
      {messages.map((m) => (
        <div key={m.id} className={`flex flex-col max-w-[85%] ${m.role === 'user' ? 'self-end items-end' : 'self-start'}`}>
          <div
            className={`px-4 py-2.5 rounded-2xl text-base leading-relaxed break-words ${
              m.role === 'user'
                ? `bg-indigo-600 text-white rounded-br-md ${m.failed ? 'opacity-60' : ''}`
                : 'bg-white text-slate-800 border border-slate-200 rounded-bl-md'
            }`}
          >
            {m.text}
          </div>
          {m.failed && (
            <button
              type="button"
              onClick={() => onRetry(m.id)}
              disabled={retryDisabled}
              className="mt-1 min-h-11 px-4 rounded-full text-base font-medium text-red-600 bg-red-50 border border-red-200 disabled:opacity-40"
            >
              ↻ 다시 보내기
            </button>
          )}
        </div>
      ))}
    </div>
  );
}
