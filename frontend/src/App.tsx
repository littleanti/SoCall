import { Route, Routes } from 'react-router-dom';
import SetupPage from '@/routes/SetupPage';
import CallPage from '@/routes/CallPage';

// 앱 셸: sticky 헤더 + 2화면 선형 라우팅.
// persora 와 달리: 하단 4탭 네비 미채택, API 키 OnboardingModal 게이트 미채택(키는 선택 입력).
export default function App() {
  return (
    <div className="min-h-dvh flex flex-col bg-slate-50 text-slate-900">
      <header className="px-5 py-3 flex items-center justify-between gap-4 bg-white/80 backdrop-blur-md sticky top-0 z-30 border-b border-slate-200">
        <div className="flex items-center gap-2 min-w-0">
          <span className="h-8 w-8 rounded-lg bg-socall-gradient text-white font-bold flex items-center justify-center flex-shrink-0">
            S
          </span>
          <span className="font-semibold tracking-tight text-slate-900 truncate">SoCall</span>
        </div>
        {/* LLM 모드/상태 슬롯 (Phase 3 에서 세션의 Gemini/로컬 모드 인디케이터로 채움) */}
        <div className="flex items-center gap-3 flex-shrink-0 text-xs text-slate-400" id="llm-status-slot" />
      </header>

      <main className="flex-1">
        <Routes>
          <Route path="/" element={<SetupPage />} />
          <Route path="/call/:sessionId" element={<CallPage />} />
        </Routes>
      </main>
    </div>
  );
}
