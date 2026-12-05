import React from 'react';
import ReactDOM from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import App from './App';
import { ToastProvider } from '@/components/Toast';
import { GuestProvider } from '@/hooks/useGuest';
import { applyFontScale } from '@/lib/fontScale';
import './index.css';

// 저장된 글자 크기를 첫 그림 전에 적용한다(깜빡임 방지 — LOG D26).
applyFontScale();

// BrowserRouter 사용: FastAPI 가 dist/ 를 SPA 폴백(catch-all)으로 서빙하므로
// HashRouter 가 아닌 BrowserRouter 로 클린 URL(/, /contacts/:id, /call/:id)을 사용한다.
ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <BrowserRouter>
      <ToastProvider>
        <GuestProvider>
          <App />
        </GuestProvider>
      </ToastProvider>
    </BrowserRouter>
  </React.StrictMode>,
);
