// Phase-2 STUB ONLY.
// 전체 영상/오디오/WebSocket 상태머신은 Phase 3 에서 구현한다(PLAN Phase 3, WIREFRAMES §3).
// 현재는 useParams() 로 sessionId 만 읽어 표시하고, 설정 화면으로 돌아가는 링크만 제공한다.

import { Link, useParams } from 'react-router-dom';

export default function CallPage() {
  const { sessionId } = useParams<{ sessionId: string }>();

  return (
    <section className="max-w-lg mx-auto px-4 py-10 space-y-6 text-center">
      <div className="rounded-2xl bg-white border border-slate-200 p-8 shadow-soft space-y-3">
        <h1 className="text-lg font-bold text-slate-900">통화 화면 (Phase 3에서 구현)</h1>
        <p className="text-sm text-slate-500">
          세션 ID: <span className="font-mono text-slate-700 break-all">{sessionId}</span>
        </p>
        <p className="text-xs text-slate-400">
          영상 상태머신(idle 순환 ⇄ 응답 재생) · 메시지 전송 · WebSocket 알림은 다음 단계에서 추가됩니다.
        </p>
      </div>

      <Link
        to="/"
        className="inline-block text-sm font-medium text-indigo-600 hover:text-indigo-500 transition-colors"
      >
        ← 설정 화면으로 돌아가기
      </Link>
    </section>
  );
}
