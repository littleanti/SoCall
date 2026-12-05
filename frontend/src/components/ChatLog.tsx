// 통화 중 대화 기록 — 새 메시지마다 맨 아래로 스크롤.

import { useEffect, useRef } from 'react';

export interface ChatMessage {
  id: number;
  role: 'user' | 'assistant';
  text: string;
}

export default function ChatLog({ messages }: { messages: ChatMessage[] }) {
  const areaRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = areaRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages]);

  return (
    <div
      ref={areaRef}
      className="flex flex-col gap-2 px-4 py-3 bg-slate-50 overflow-y-auto scrollbar-thin"
      style={{ maxHeight: '30vh' }}
    >
      {messages.map((m) => (
        <div
          key={m.id}
          className={`max-w-[80%] px-3.5 py-2 rounded-2xl text-sm leading-relaxed break-words ${
            m.role === 'user'
              ? 'self-end bg-indigo-600 text-white rounded-br-md'
              : 'self-start bg-white text-slate-800 border border-slate-200 rounded-bl-md'
          }`}
        >
          {m.text}
        </div>
      ))}
    </div>
  );
}
