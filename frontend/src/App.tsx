import { Route, Routes, useParams } from 'react-router-dom';
import SetupPage from '@/routes/SetupPage';
import CallPage from '@/routes/CallPage';

// 앱 셸: sticky 헤더 + 2화면 선형 라우팅.
// persora 와 달리: 하단 4탭 네비·API 키 게이트 미채택(LLM 키는 서버 .env 키 풀이 관리 — LOG D22).
export default function App() {
  return (
    <div className="min-h-dvh flex flex-col bg-slate-50 text-slate-900">
      <header className="px-5 py-3 flex items-center justify-between gap-4 bg-white/80 backdrop-blur-md sticky top-0 z-30 border-b border-slate-200">
        <div className="flex items-center gap-2 min-w-0">
          <img src="/logo.svg" alt="" className="h-8 w-8 flex-shrink-0" />
          <span className="font-semibold tracking-tight text-slate-900 truncate">SoCall</span>
        </div>
      </header>

      <main className="flex-1">
        <Routes>
          <Route path="/" element={<SetupPage />} />
          <Route path="/call/:sessionId" element={<CallPageForSession />} />
        </Routes>
      </main>
    </div>
  );
}

// 세션이 바뀌면 통화 화면을 새로 마운트한다 — 이전 세션의 idle 영상·대화·준비 상태가 섞이지 않게(LOG D24).
function CallPageForSession() {
  const { sessionId } = useParams<{ sessionId: string }>();
  return <CallPage key={sessionId} />;
}
