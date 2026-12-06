// 화면 머리말 (WIREFRAMES §5) — 뒤로(글자 라벨 포함)·제목·오른쪽 슬롯, 높이 56px.

import type { ReactNode } from 'react';
import { ChevronLeftIcon } from '@/components/icons';

interface Props {
  title?: string;
  onBack?: () => void;
  /** 뒤로 버튼을 잠시 막는다(흐리게 + disabled) — 예: 녹음 중(LOG D33). */
  backDisabled?: boolean;
  left?: ReactNode;
  right?: ReactNode;
}

export default function PageHeader({ title, onBack, backDisabled = false, left, right }: Props) {
  return (
    <header className="sticky top-0 z-30 bg-white/90 backdrop-blur-md border-b border-slate-200">
      <div className="max-w-lg mx-auto h-14 px-2 grid grid-cols-[1fr_auto_1fr] items-center gap-2">
        <div className="flex items-center min-w-0">
          {onBack ? (
            <button
              type="button"
              onClick={onBack}
              disabled={backDisabled}
              className="inline-flex items-center gap-1 min-h-12 pl-1 pr-3 rounded-xl text-lg font-medium text-slate-700 hover:bg-slate-100 active:bg-slate-200 disabled:opacity-50 disabled:hover:bg-transparent disabled:active:bg-transparent"
            >
              <ChevronLeftIcon className="w-6 h-6" />
              뒤로
            </button>
          ) : (
            left
          )}
        </div>
        <h1 className="text-lg font-bold text-slate-900 truncate text-center">{title}</h1>
        <div className="flex items-center justify-end min-w-0">{right}</div>
      </div>
    </header>
  );
}
