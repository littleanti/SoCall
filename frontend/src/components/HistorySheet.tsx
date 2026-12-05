// 대화 기록 시트 — 💬 "대화 기록"을 눌렀을 때만 아래에서 올라온다 (LOG D28, WIREFRAMES §4.6).
// 네이티브 <dialog>.showModal() — 뒤 화면은 inert(포커스 가두기), Esc 는 브라우저가 닫는다(close 이벤트 → onClose).
// 열리면 "닫기"에 포커스, 닫히면(언마운트) 연 버튼으로 포커스를 돌려준다. 어두운 바깥을 누르면 닫힌다(리뷰 D28).

import { useEffect, useRef } from 'react';
import ChatLog, { type ChatMessage } from '@/components/ChatLog';

export default function HistorySheet({
  messages,
  onRetry,
  retryDisabled,
  onClose,
}: {
  messages: ChatMessage[];
  onRetry: (id: number) => void;
  retryDisabled: boolean;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const onCloseRef = useRef(onClose); // 통화 시간 때문에 매초 다시 그려져도 effect 가 다시 돌지 않게
  onCloseRef.current = onClose;

  useEffect(() => {
    const dialog = dialogRef.current;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    if (dialog && !dialog.open) dialog.showModal();
    closeRef.current?.focus();
    return () => {
      if (dialog?.open) dialog.close();
      opener?.focus();
    };
  }, []);

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="history-sheet-title"
      onClose={() => onCloseRef.current()}
      onClick={(e) => {
        if (e.target === e.currentTarget) onCloseRef.current(); // ::backdrop(바깥) 클릭은 dialog 자신이 받는다
      }}
      className="fixed inset-x-0 bottom-0 top-auto m-0 mx-auto w-full max-w-lg h-[70%] max-h-none p-0 border-0 rounded-t-3xl overflow-hidden bg-slate-50 text-slate-900 backdrop:bg-black/50"
    >
      <div className="flex flex-col h-full pb-[env(safe-area-inset-bottom)]">
        <div className="flex items-center justify-between gap-3 px-5 h-16 flex-shrink-0 bg-white border-b border-slate-200">
          <h2 id="history-sheet-title" className="text-xl font-semibold">
            대화 기록
          </h2>
          <button
            ref={closeRef}
            type="button"
            onClick={() => onCloseRef.current()}
            className="min-h-12 px-5 rounded-full bg-slate-100 hover:bg-slate-200 text-lg font-medium text-slate-800"
          >
            닫기
          </button>
        </div>
        {messages.length === 0 ? (
          <p className="px-6 py-10 text-center text-lg text-slate-500">아직 나눈 대화가 없어요</p>
        ) : (
          <ChatLog messages={messages} onRetry={onRetry} retryDisabled={retryDisabled} className="flex-1 min-h-0" />
        )}
      </div>
    </dialog>
  );
}
