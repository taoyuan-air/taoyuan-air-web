'use client';

import { Suspense, useState } from 'react';
import IOPView from '@/components/IOP/IOPView';
import PollutionEventsPanel from '@/components/events/PollutionEventsPanel';
import { AdminOnly } from '@/components/auth/AdminOnly';

/**
 * 事件紀錄
 * - 上半部：歷史高污染事件（所有人可看）
 * - 下半部：IOP 密集觀測（僅管理員；其他人看到提示，不會打 IOP API）
 * 進入某個 IOP 的詳細頁時，隱藏上半部，讓 IOP 資料直接顯示在頂部。
 */
export default function EventsPage() {
  const [iopDetailOpen, setIopDetailOpen] = useState(false);

  return (
      <div style={{ minHeight: '100vh', background: 'var(--app-bg-gradient)', paddingBottom: 80 }}>
        <div className="events-pad" style={{ padding: '40px 40px 0', display: 'flex', flexDirection: 'column', gap: 48 }}>
          {!iopDetailOpen && <PollutionEventsPanel />}

          <AdminOnly variant="section" title="IOP 密集觀測資料僅限管理員瀏覽">
            <Suspense fallback={null}>
              <IOPView onDetailChange={setIopDetailOpen} />
            </Suspense>
          </AdminOnly>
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
  );
}
