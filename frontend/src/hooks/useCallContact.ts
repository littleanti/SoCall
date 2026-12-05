// 연락처에 걸기 (홈·프로필 공용) — 누르는 동안 버튼을 잠가 통화가 둘 생기지 않게 한다 (LOG D26).

import { useCallback, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import * as api from '@/lib/api';
import { useGuest } from '@/hooks/useGuest';
import { useToast } from '@/components/Toast';

export function useCallContact(): { calling: string | null; call: (contactId: string) => Promise<void> } {
  const navigate = useNavigate();
  const { markGone } = useGuest();
  const { pushToast } = useToast();
  const [calling, setCalling] = useState<string | null>(null);

  const call = useCallback(
    async (contactId: string) => {
      if (calling) return;
      setCalling(contactId);
      try {
        const { session_id } = await api.callContact(contactId);
        navigate(`/call/${session_id}`);
      } catch (err) {
        setCalling(null);
        if (err instanceof api.ApiError && err.status === 401) {
          markGone();
          return;
        }
        pushToast(err instanceof Error && err.message ? err.message : '전화를 걸지 못했어요.', 'error');
      }
    },
    [calling, navigate, markGone, pushToast],
  );

  return { calling, call };
}
