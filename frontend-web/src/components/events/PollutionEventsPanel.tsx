'use client';

/**
 * 歷史高污染事件（事件紀錄頁上半部，所有人可看）
 *
 * 資料：GET /api/pollution-events（老師提供的臭氧、PM2.5 事件列表）
 * - 篩選：污染物、年份、季節
 * - 統計：事件數、總天數、依達標測站數分布
 * - 表格：標題列固定在頂部（表格本身可捲動）
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, X } from 'lucide-react';
import {
  fetchPollutionEvents,
  fetchPollutionEventYears,
  type EventPollutant,
  type EventSeason,
  type PollutionEventsResponse,
} from '@/lib/pollutionEventsApi';
import { C as _C } from '@shared/constants/theme';

const C = {
  ..._C,
  primaryAlpha:  'rgba(72,149,236,0.10)',
  primaryBorder: 'rgba(72,149,236,0.28)',
  glass:         'rgba(255,255,255,0.90)',
  glassShadow:   '0 4px 20px rgba(30,58,95,0.12)',
};

const POLLUTANT_COLOR: Record<EventPollutant, string> = {
  'O3':    '#7B61FF',
  'PM2.5': '#E07A3F',
};

const ALL_STATIONS = ['中壢', '大園', '平鎮', '桃園', '觀音', '龍潭'];
const SEASONS: EventSeason[] = ['春季', '夏季', '秋季', '冬季'];

function PollutantLabel({ p }: { p: EventPollutant }) {
  return p === 'O3'
    ? <>O<sub style={{ fontSize: '0.72em' }}>3</sub></>
    : <>PM<sub style={{ fontSize: '0.72em' }}>2.5</sub></>;
}

function formatRange(start: string, end: string): string {
  const s = start.replaceAll('-', '/');
  if (start === end) return s;
  // 同年只顯示一次年份
  const e = start.slice(0, 4) === end.slice(0, 4) ? end.slice(5).replaceAll('-', '/') : end.replaceAll('-', '/');
  return `${s} – ${e}`;
}

export default function PollutionEventsPanel() {
  const [pollutant, setPollutant] = useState<EventPollutant | null>(null);
  const [year, setYear]           = useState<number | null>(null);
  const [season, setSeason]       = useState<EventSeason | null>(null);
  const [years, setYears]         = useState<number[]>([]);
  const [reloadKey, setReloadKey] = useState(0);
  const [showDefModal, setShowDefModal] = useState(false);
  const [defModalClosing, setDefModalClosing] = useState(false);

  const closeDefModal = () => {
    setDefModalClosing(true);
  };
  // 每次查詢的結果連同查詢條件一起存；條件跟目前不同 = 載入中
  const [result, setResult] = useState<{
    key: string; data?: PollutionEventsResponse; error?: string;
  } | null>(null);

  useEffect(() => {
    fetchPollutionEventYears().then(setYears).catch(() => setYears([]));
  }, []);

  const queryKey = `${pollutant ?? ''}|${year ?? ''}|${season ?? ''}|${reloadKey}`;

  useEffect(() => {
    let alive = true;
    fetchPollutionEvents({
      pollutant: pollutant ?? undefined,
      year: year ?? undefined,
      season: season ?? undefined,
    })
      .then((d) => { if (alive) setResult({ key: queryKey, data: d }); })
      .catch((e: Error) => { if (alive) setResult({ key: queryKey, error: e.message }); });
    return () => { alive = false; };
  }, [queryKey, pollutant, year, season]);

  const loading = result?.key !== queryKey;
  const data    = result?.data ?? null;
  const error   = !loading ? (result?.error ?? null) : null;

  const stats = useMemo(() => {
    if (!data) return null;
    const six = data.byStationCount.find((s) => s.stationCount === 6)?.events ?? 0;
    return { total: data.total, days: data.totalDays, six };
  }, [data]);

  return (
    <section style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      {/* 標題 */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        <div style={{
          width: 40, height: 40, borderRadius: 12, flexShrink: 0,
          background: C.primaryAlpha, border: `1px solid ${C.primaryBorder}`,
          display: 'flex', alignItems: 'center', justifyContent: 'center',
        }}>
          <AlertTriangle size={20} color={C.primary} strokeWidth={2} />
        </div>
        <h1 style={{ margin: 0, fontSize: 22, fontWeight: 900, color: C.primary, lineHeight: 1.2 }}>
          歷史高污染事件
        </h1>
        <button
          className="pollution-def-btn"
          onClick={() => setShowDefModal(true)}
          title="查看詳細資訊"
        >
          <span className="pollution-def-btn-label">高污染事件定義與篩選方式？</span>
          <span className="pollution-def-btn-hover-text">查看詳細資訊 →</span>
        </button>
      </div>

      {/* 篩選列 */}
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center' }}>
        <ChipGroup>
          <Chip active={pollutant === null} onClick={() => setPollutant(null)}>全部</Chip>
          {(['O3', 'PM2.5'] as EventPollutant[]).map((p) => (
            <Chip key={p} active={pollutant === p} onClick={() => setPollutant(p)} color={POLLUTANT_COLOR[p]}>
              <PollutantLabel p={p} />
            </Chip>
          ))}
        </ChipGroup>

        <ChipGroup>
          <Chip active={season === null} onClick={() => setSeason(null)}>全年</Chip>
          {SEASONS.map((s) => (
            <Chip key={s} active={season === s} onClick={() => setSeason(s)}>{s}</Chip>
          ))}
        </ChipGroup>

        <YearPicker value={year} options={years} onChange={setYear} />
      </div>

      {/* 統計 */}
      <div style={{ minHeight: 60, display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'flex-start' }}>
        {stats && <>
          <StatBox label="事件數" value={`${stats.total} 個`} />
          <StatBox label="事件總天數" value={`${stats.days} 天`} />
          <StatBox label="6 站同時達標" value={`${stats.six} 個`} />
        </>}
      </div>

      {/* 表格 */}
      <div style={{
        background: C.glass, borderRadius: 16,
        border: `1px solid ${C.glassBorder}`, boxShadow: C.glassShadow, overflow: 'hidden',
      }}>
        {error ? (
          <Message>
            資料暫時無法取得
            <button type="button" onClick={() => setReloadKey((k) => k + 1)} style={{
              marginLeft: 10, fontSize: 12, padding: '4px 12px', borderRadius: 99, cursor: 'pointer',
              border: `1px solid ${C.primaryBorder}`, background: C.primaryAlpha, color: C.primary,
            }}>重試</button>
          </Message>
        ) : !data ? (
          // 第一次載入還沒有舊資料可以保留，顯示載入中
          <Message>{loading ? '載入中…' : '沒有符合條件的事件'}</Message>
        ) : data.events.length === 0 ? (
          <Message>沒有符合條件的事件</Message>
        ) : (
          <div style={{ maxHeight: 460, overflow: 'auto', opacity: loading ? 0.45 : 1, transition: 'opacity 0.15s' }}>
            <table style={{ width: '100%', borderCollapse: 'separate', borderSpacing: 0, fontSize: 12 }}>
              <thead>
                <tr>
                  <th style={th}>污染物</th>
                  <th style={th}>期間</th>
                  <th style={{ ...th, textAlign: 'right' }}>天數</th>
                  <th style={th}>季節</th>
                  <th style={{ ...th, textAlign: 'right' }}>達標站數</th>
                  <th style={th}>達標測站</th>
                </tr>
              </thead>
              <tbody>
                {data.events.map((e) => (
                  <tr key={e.id}>
                    <td style={td}>
                      <span style={{
                        display: 'inline-block', padding: '2px 9px', borderRadius: 99, fontWeight: 800,
                        color: POLLUTANT_COLOR[e.pollutant], background: `${POLLUTANT_COLOR[e.pollutant]}18`,
                      }}>
                        <PollutantLabel p={e.pollutant} />
                      </span>
                    </td>
                    <td style={{ ...td, fontVariantNumeric: 'tabular-nums' }}>{formatRange(e.startDate, e.endDate)}</td>
                    <td style={{ ...td, textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>{e.totalDays}</td>
                    <td style={td}>{e.season}</td>
                    <td style={{ ...td, textAlign: 'right', fontWeight: 700 }}>{e.stationCount}</td>
                    <td style={td}>
                      <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                        {ALL_STATIONS.map((st) => {
                          const on = e.stations.includes(st);
                          return (
                            <span key={st} title={on ? `${st}：達標` : `${st}：未達標`} style={{
                              padding: '1px 7px', borderRadius: 6, fontSize: 11,
                              fontWeight: on ? 700 : 500,
                              color: on ? '#fff' : C.hint,
                              background: on ? C.primary : 'rgba(122,154,192,0.12)',
                            }}>{st}</span>
                          );
                        })}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* ── 高污染事件定義 Modal ── */}
      {showDefModal && (
        <div
          className={`pollution-def-overlay${defModalClosing ? ' closing' : ''}`}
          onClick={closeDefModal}
          onAnimationEnd={() => {
            if (defModalClosing) {
              setShowDefModal(false);
              setDefModalClosing(false);
            }
          }}
        >
          <div
            className={`pollution-def-modal${defModalClosing ? ' closing' : ''}`}
            onClick={e => e.stopPropagation()}
          >
            <div className="pollution-def-modal-header">
              <h2 className="pollution-def-modal-title">高污染事件定義與篩選方式</h2>
              <button className="pollution-def-modal-close" onClick={closeDefModal} aria-label="關閉">
                <X size={18} strokeWidth={2.2} />
              </button>
            </div>
            <div className="pollution-def-modal-body">
              <p>本系統透過污染物濃度門檻、歷年濃度分布及測站空間分布三個階段，篩選並辨識區域性高污染事件。</p>

              <h3>候選污染事件</h3>
              <p>依據每日空氣污染物濃度進行初步篩選。細懸浮微粒（PM₂.₅）以每日平均濃度為判定依據，2024 年及以前的濃度門檻為 35 μg/m³，2025 年起調整為 30 μg/m³；臭氧（O₃）則以每日最大 8 小時平均濃度（MDA8）為判定依據，濃度門檻為 60 ppb。</p>
              <p>當測站每日濃度達到上述門檻，即列為候選污染日，連續達到門檻的日期則合併為同一候選污染事件。</p>

              <h3>測站高污染事件</h3>
              <p>為進一步辨識相較於歷年濃度偏高的污染事件，納入各測站的歷年濃度分布作為篩選依據。PM₂.₅ 採用各年度濃度分布的第 90 百分位數（P90），O₃ 則採用第 95 百分位數（P95），分別以三年的平均值作為高污染篩選標準。</p>
              <p>若候選污染事件期間，至少有一天的濃度超過對應的篩選標準，即認定為該測站的高污染事件。</p>

              <h3>區域性高污染事件</h3>
              <p>為辨識具有一定空間影響範圍的污染事件，若同一天至少有三個測站同時處於高污染事件期間，即定義為區域性高污染事件。若連續多日符合此條件，則合併為同一區域性高污染事件。</p>
              <p>透過上述篩選方式，兼顧污染物的絕對濃度、相對於歷年濃度的偏高程度，以及污染事件的空間影響範圍，藉此辨識具代表性的區域性高污染事件。</p>
            </div>
          </div>
        </div>
      )}

      <style>{`
        /* ── 定義按鈕 ── */
        .pollution-def-btn {
          position: relative;
          display: inline-flex;
          align-items: center;
          gap: 5px;
          padding: 4px 11px;
          border-radius: 999px;
          border: 1.5px solid ${C.primaryBorder};
          background: rgba(255,255,255,0.80);
          color: ${C.muted};
          font-size: 11px;
          font-weight: 700;
          font-family: inherit;
          cursor: pointer;
          white-space: nowrap;
          overflow: hidden;
          transition: color 0.22s, border-color 0.22s, background 0.22s, box-shadow 0.22s;
          box-shadow: 0 1px 6px rgba(72,149,236,0.10);
          flex-shrink: 0;
        }
        .pollution-def-btn-label {
          transition: opacity 0.2s, transform 0.2s;
        }
        .pollution-def-btn-hover-text {
          position: absolute;
          left: 50%; top: 50%;
          transform: translate(-50%, -50%) translateY(6px);
          opacity: 0;
          color: #fff;
          font-size: 11px;
          font-weight: 700;
          white-space: nowrap;
          pointer-events: none;
          transition: opacity 0.2s, transform 0.2s;
        }
        .pollution-def-btn:hover {
          background: ${C.primary};
          border-color: ${C.primary};
          color: #fff;
          box-shadow: 0 3px 14px rgba(72,149,236,0.35);
        }
        .pollution-def-btn:hover .pollution-def-btn-label {
          opacity: 0;
          transform: translateY(-6px);
        }
        .pollution-def-btn:hover .pollution-def-btn-hover-text {
          opacity: 1;
          transform: translate(-50%, -50%) translateY(0);
        }
        .pollution-def-btn:active { transform: scale(0.96); }

        /* ── Modal overlay ── */
        @keyframes overlayIn {
          from { opacity: 0; }
          to   { opacity: 1; }
        }
        @keyframes overlayOut {
          from { opacity: 1; }
          to   { opacity: 0; }
        }
        @keyframes modalIn {
          from { opacity: 0; transform: translateY(12px) scale(0.97); }
          to   { opacity: 1; transform: translateY(0)    scale(1);    }
        }
        @keyframes modalOut {
          from { opacity: 1; transform: translateY(0)    scale(1);    }
          to   { opacity: 0; transform: translateY(12px) scale(0.97); }
        }
        .pollution-def-overlay {
          position: fixed;
          inset: 0;
          z-index: 1000;
          background: rgba(15,29,58,0.45);
          backdrop-filter: blur(4px);
          display: flex;
          align-items: center;
          justify-content: center;
          padding: 24px;
          animation: overlayIn 0.2s ease both;
        }
        .pollution-def-overlay.closing {
          animation: overlayOut 0.18s ease both;
        }
        .pollution-def-modal {
          background: rgba(255,255,255,0.98);
          border-radius: 20px;
          box-shadow: 0 16px 48px rgba(15,29,58,0.18);
          border: 1px solid ${C.primaryBorder};
          width: 100%;
          max-width: 850px;
          max-height: 80vh;
          display: flex;
          flex-direction: column;
          overflow: hidden;
          animation: modalIn 0.22s cubic-bezier(0.34,1.1,0.64,1) both;
        }
        .pollution-def-modal.closing {
          animation: modalOut 0.18s ease both;
        }
        .pollution-def-modal-header {
          display: flex;
          align-items: center;
          justify-content: space-between;
          padding: 20px 24px 16px;
          border-bottom: 1px solid rgba(72,149,236,0.12);
          flex-shrink: 0;
        }
        .pollution-def-modal-title {
          margin: 0;
          font-size: 17px;
          font-weight: 900;
          color: ${C.primary};
          line-height: 1.2;
        }
        .pollution-def-modal-close {
          display: flex;
          align-items: center;
          justify-content: center;
          width: 32px;
          height: 32px;
          border-radius: 8px;
          border: 1px solid rgba(72,149,236,0.20);
          background: transparent;
          color: ${C.muted};
          cursor: pointer;
          transition: background 0.15s, color 0.15s;
          flex-shrink: 0;
        }
        .pollution-def-modal-close:hover {
          background: ${C.primaryAlpha};
          color: ${C.primary};
        }
        .pollution-def-modal-body {
          padding: 20px 24px 24px;
          overflow-y: auto;
          font-size: 14px;
          line-height: 1.75;
          color: #2a3f5f;
        }
        .pollution-def-modal-body p {
          margin: 0 0 12px;
        }
        .pollution-def-modal-body h3 {
          margin: 20px 0 8px;
          font-size: 14px;
          font-weight: 800;
          color: ${C.primary};
        }
        .pollution-def-modal-body h3:first-of-type {
          margin-top: 8px;
        }
      `}</style>
    </section>
  );
}

/* ── 小元件 ─────────────────────────────────────────────── */

const th: React.CSSProperties = {
  position: 'sticky', top: 0, zIndex: 2,          // 標題列固定在頂部
  padding: '10px 14px', textAlign: 'left',
  fontSize: 11, fontWeight: 800, color: C.muted,
  background: '#FFFFFF', whiteSpace: 'nowrap',
  borderBottom: '2px solid rgba(72,149,236,0.12)',
};

const td: React.CSSProperties = {
  padding: '9px 14px', color: C.text, whiteSpace: 'nowrap',
  borderBottom: '1px solid rgba(30,58,95,0.06)', background: '#FFFFFF',
};

function ChipGroup({ children }: { children: React.ReactNode }) {
  return (
    <div style={{
      display: 'flex', gap: 4, padding: 4, borderRadius: 999,
      background: 'rgba(255,255,255,0.70)', border: `1px solid ${C.primaryBorder}`,
    }}>
      {children}
    </div>
  );
}

function Chip({ active, onClick, color = C.primary, children }: {
  active: boolean; onClick: () => void; color?: string; children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      style={{
        display: 'grid', padding: '5px 14px', borderRadius: 999, border: 'none', cursor: 'pointer',
        fontSize: 12, fontFamily: 'inherit',
        color: active ? '#fff' : C.muted,
        background: active ? color : 'transparent',
        transition: 'background 0.15s, color 0.15s',
        fontWeight: active ? 800 : 600,
      }}
    >
      {/*
        grid 讓兩個 span 重疊在同一個 cell。
        隱藏層固定 fontWeight 800 撐住最大寬度；
        可見層疊在上面顯示真實內容。
        兩層高度相同，按鈕高度正常。
      */}
      <span aria-hidden style={{
        gridArea: '1/1', fontWeight: 800, visibility: 'hidden',
        whiteSpace: 'nowrap', pointerEvents: 'none',
      }}>
        {children}
      </span>
      <span style={{ gridArea: '1/1', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        {children}
      </span>
    </button>
  );
}

function StatBox({ label, value }: { label: string; value: string }) {
  return (
    <div style={{
      padding: '10px 16px', borderRadius: 12, minWidth: 120,
      background: 'rgba(255,255,255,0.80)', border: `1px solid ${C.primaryBorder}`,
    }}>
      <div style={{ fontSize: 11, fontWeight: 700, color: C.hint }}>{label}</div>
      <div style={{ fontSize: 18, fontWeight: 900, color: C.primary, fontVariantNumeric: 'tabular-nums' }}>{value}</div>
    </div>
  );
}

function Message({ children }: { children: React.ReactNode }) {
  return (
    <div style={{ padding: '36px 20px', textAlign: 'center', fontSize: 13, fontWeight: 600, color: C.muted }}>
      {children}
    </div>
  );
}

/* ── 自訂年份選擇器 ──────────────────────────────────────── */

function YearPicker({ value, options, onChange }: {
  value: number | null;
  options: number[];
  onChange: (v: number | null) => void;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  // 點擊外部關閉
  useEffect(() => {
    if (!open) return;
    function handleClick(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener('mousedown', handleClick);
    return () => document.removeEventListener('mousedown', handleClick);
  }, [open]);

  const label = value ? `${value} 年` : '全部年份';

  return (
    <div ref={ref} style={{ position: 'relative' }}>
      {/* 觸發按鈕 */}
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="listbox"
        aria-expanded={open}
        style={{
          display: 'flex', alignItems: 'center', gap: 6,
          padding: '7px 12px 7px 14px', borderRadius: 999,
          fontSize: 12, fontWeight: 700, fontFamily: 'inherit', cursor: 'pointer',
          color: value ? C.primary : C.muted,
          background: value ? C.primaryAlpha : 'rgba(255,255,255,0.80)',
          border: `1px solid ${value ? C.primary : C.primaryBorder}`,
          transition: 'all 0.15s',
          whiteSpace: 'nowrap',
        }}
      >
        {label}
        {/* 箭頭 */}
        <svg
          width="10" height="10" viewBox="0 0 10 10" fill="none"
          style={{ transition: 'transform 0.15s', transform: open ? 'rotate(180deg)' : 'rotate(0deg)', flexShrink: 0 }}
        >
          <path d="M2 3.5L5 6.5L8 3.5" stroke={value ? C.primary : C.hint} strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>

      {/* 下拉清單 */}
      {open && (
        <div
          role="listbox"
          aria-label="年份"
          style={{
            position: 'absolute', top: 'calc(100% + 6px)', left: 0, zIndex: 50,
            minWidth: '100%', padding: '6px',
            background: 'rgba(255,255,255,0.97)', borderRadius: 14,
            border: `1px solid ${C.primaryBorder}`,
            boxShadow: '0 8px 28px rgba(30,58,95,0.14)',
            display: 'flex', flexDirection: 'column', gap: 2,
            maxHeight: 280, overflowY: 'auto',   // 2008–2026 共 19 年，清單太長時可捲動
          }}
        >
          {[null, ...options].map((y) => {
            const isActive = value === y;
            const itemLabel = y ? `${y} 年` : '全部年份';
            return (
              <button
                key={y ?? 'all'}
                type="button"
                role="option"
                aria-selected={isActive}
                onClick={() => { onChange(y); setOpen(false); }}
                style={{
                  padding: '7px 14px', borderRadius: 8, border: 'none', cursor: 'pointer',
                  fontSize: 12, fontWeight: isActive ? 800 : 600, fontFamily: 'inherit',
                  textAlign: 'left', whiteSpace: 'nowrap',
                  color: isActive ? '#fff' : C.muted,
                  background: isActive ? C.primary : 'transparent',
                  transition: 'background 0.1s, color 0.1s',
                }}
              >
                {itemLabel}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
