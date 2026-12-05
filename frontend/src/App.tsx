import type { ReactNode } from 'react';
import { Navigate, Route, Routes, useLocation, useParams } from 'react-router-dom';
import { useGuest } from '@/hooks/useGuest';
import WelcomePage from '@/routes/WelcomePage';
import HomePage from '@/routes/HomePage';
import NewContactPage from '@/routes/NewContactPage';
import ContactPage from '@/routes/ContactPage';
import SettingsPage from '@/routes/SettingsPage';
import CallPage from '@/routes/CallPage';

// 앱 셸 (WIREFRAMES §3, LOG D26): 시작 → 홈(연락처) → 만들기·프로필·설정 → 통화.
// 전역 헤더·하단 탭 없음 — 화면마다 PageHeader 를 둔다(통화 화면은 전체 화면).
// 게스트 게이트: 게스트가 없으면 /welcome, 있으면 /welcome 대신 홈으로.
export default function App() {
  const { status } = useGuest();
  const { pathname } = useLocation();
  const onWelcome = pathname === '/welcome';

  let content: ReactNode;
  if (status === 'loading') content = <Splash />;
  else if (status === 'offline') content = <Offline />;
  else if (status === 'none' && !onWelcome) content = <Navigate to="/welcome" replace />;
  else if (status === 'guest' && onWelcome) content = <Navigate to="/" replace />;
  else
    content = (
      <Routes>
        <Route path="/welcome" element={<WelcomePage />} />
        <Route path="/" element={<HomePage />} />
        <Route path="/contacts/new" element={<NewContactPage />} />
        <Route path="/contacts/:contactId" element={<ContactPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/call/:sessionId" element={<CallPageForSession />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    );

  return <div className="min-h-dvh bg-slate-50 text-slate-900">{content}</div>;
}

// 세션이 바뀌면 통화 화면을 새로 마운트한다 — 이전 세션의 idle 영상·대화·준비 상태가 섞이지 않게(LOG D24).
function CallPageForSession() {
  const { sessionId } = useParams<{ sessionId: string }>();
  return <CallPage key={sessionId} />;
}

function Splash() {
  return (
    <div className="min-h-dvh flex flex-col items-center justify-center gap-4" role="status">
      <img src="/logo.svg" alt="" className="h-16 w-16 animate-pulse" />
      <p className="text-lg text-slate-600">불러오고 있어요...</p>
    </div>
  );
}

function Offline() {
  const { refresh } = useGuest();
  return (
    <div className="min-h-dvh max-w-lg mx-auto px-6 flex flex-col items-center justify-center gap-5 text-center">
      <p className="text-2xl font-bold">서버에 연결하지 못했어요</p>
      <p className="text-lg text-slate-600">인터넷 연결을 확인하고 다시 시도해 주세요.</p>
      <button
        type="button"
        onClick={() => void refresh()}
        className="w-full min-h-14 rounded-2xl bg-socall-gradient text-white text-lg font-semibold shadow-glow"
      >
        다시 시도
      </button>
    </div>
  );
}
