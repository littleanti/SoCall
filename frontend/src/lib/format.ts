// 시간 표시 — 홈 카드 "어제 통화", 통화 시간 "03:12", 종료 토스트 "3분 12초" (LOG D26).

/** 서버 시각(초, epoch) → "방금" · "N분 전" · "N시간 전" · "어제" · "N일 전" · "M월 D일". */
export function relativeTime(epochSec: number, now = Date.now()): string {
  const diff = Math.max(0, now / 1000 - epochSec);
  if (diff < 60) return '방금';
  if (diff < 3600) return `${Math.floor(diff / 60)}분 전`;
  const then = new Date(epochSec * 1000);
  const today = new Date(now);
  const days = Math.round(
    (new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime() -
      new Date(then.getFullYear(), then.getMonth(), then.getDate()).getTime()) /
      86_400_000,
  );
  if (days === 0) return `${Math.floor(diff / 3600)}시간 전`;
  if (days === 1) return '어제';
  if (days < 7) return `${days}일 전`;
  return `${then.getMonth() + 1}월 ${then.getDate()}일`;
}

/** 초 → "03:12" (1시간 넘으면 "1:03:12"). */
export function clock(totalSec: number): string {
  const s = Math.max(0, Math.floor(totalSec));
  const h = Math.floor(s / 3600);
  const mm = String(Math.floor((s % 3600) / 60)).padStart(2, '0');
  const ss = String(s % 60).padStart(2, '0');
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

/** 초 → "3분 12초" · "45초". */
export function spokenDuration(totalSec: number): string {
  const s = Math.max(0, Math.floor(totalSec));
  const m = Math.floor(s / 60);
  return m > 0 ? `${m}분 ${s % 60}초` : `${s}초`;
}

/** epoch 초 → "2026-12-05". */
export function isoDate(epochSec: number): string {
  const d = new Date(epochSec * 1000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}
