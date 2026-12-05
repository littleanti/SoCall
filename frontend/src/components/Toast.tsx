// 자체 완결형 토스트 (persora 패턴 이식). zustand 미사용 → React Context 로 구현.
// 사용법: <ToastProvider> 로 앱을 감싸고, 컴포넌트에서 const { pushToast } = useToast() 로 호출.

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react';

type ToastTone = 'info' | 'success' | 'error';

interface Toast {
  id: number;
  message: string;
  tone: ToastTone;
}

interface ToastContextValue {
  pushToast: (message: string, tone?: ToastTone) => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

let nextId = 1;

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);

  const dismiss = useCallback((id: number) => {
    setToasts((current) => current.filter((t) => t.id !== id));
  }, []);

  const pushToast = useCallback(
    (message: string, tone: ToastTone = 'info') => {
      const id = nextId++;
      setToasts((current) => [...current, { id, message, tone }]);
      window.setTimeout(() => dismiss(id), 4000);
    },
    [dismiss],
  );

  const value = useMemo(() => ({ pushToast }), [pushToast]);

  return (
    <ToastContext.Provider value={value}>
      {children}
      {/* 통화 화면은 --toast-bottom 으로 버튼 줄 위에 띄운다(LOG D28) */}
      <div
        className="fixed right-4 flex flex-col gap-2 z-50 max-w-[calc(100vw-2rem)]"
        style={{ bottom: 'var(--toast-bottom, 1.5rem)' }}
      >
        {toasts.map((toast) => (
          <button
            key={toast.id}
            onClick={() => dismiss(toast.id)}
            className="flex items-center gap-2.5 px-4 py-2.5 rounded-full shadow-soft-lg text-sm text-left transition-all bg-slate-800 text-white animate-fade-in"
          >
            <span
              className={`w-2 h-2 rounded-full flex-shrink-0 ${
                toast.tone === 'error'
                  ? 'bg-red-400'
                  : toast.tone === 'success'
                    ? 'bg-emerald-400'
                    : 'bg-slate-400'
              }`}
            />
            <span className="break-words">{toast.message}</span>
          </button>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

/** 토스트 푸시 훅. ToastProvider 밖에서 호출하면 no-op(안전). */
export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    return { pushToast: () => {} };
  }
  return ctx;
}
