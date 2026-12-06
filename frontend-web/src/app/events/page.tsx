'use client';

import { Suspense, useState } from 'react';
import IOPView from '@/components/IOP/IOPView';
import PollutionEventsPanel from '@/components/events/PollutionEventsPanel';
import { AuthGuard } from '@/components/auth/AuthGuard';

/**
 * 事件紀錄
 * - 上半部：歷史高污染事件（所有人可看）
 * - 下半部：IOP 密集觀測（之後改為僅進階使用者可看，權限功能完成後在這裡加判斷）
 * 進入某個 IOP 的詳細頁時，隱藏上半部，讓 IOP 資料直接顯示在頂部。
 */
export default function EventsPage() {
  const [iopDetailOpen, setIopDetailOpen] = useState(false);

  return (
    <AuthGuard>
      <div style={{ minHeight: '100vh', background: 'var(--app-bg-gradient)', paddingBottom: 80 }}>
        <div className="events-pad" style={{ padding: '40px 40px 0', display: 'flex', flexDirection: 'column', gap: 48 }}>
          {!iopDetailOpen && <PollutionEventsPanel />}

          <Suspense fallback={null}>
            <IOPView onDetailChange={setIopDetailOpen} />
          </Suspense>
        </div>

        <style>{`
          @media (max-width: 780px) {
            .events-pad {
              padding-left: 16px !important;
              padding-right: 16px !important;
            }
          }
        `}</style>
      </div>
    </AuthGuard>
  );
}
