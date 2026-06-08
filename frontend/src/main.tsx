import React from 'react';
import ReactDOM from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import App from './App';
import { ToastProvider } from '@/components/Toast';
import './index.css';

// BrowserRouter 사용: Phase 4 에서 FastAPI 가 dist/ 를 SPA 폴백(catch-all)으로 서빙하므로
// HashRouter 가 아닌 BrowserRouter 로 클린 URL(/, /call/:id)을 사용한다.
ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <BrowserRouter>
      <ToastProvider>
        <App />
      </ToastProvider>
    </BrowserRouter>
  </React.StrictMode>,
);
