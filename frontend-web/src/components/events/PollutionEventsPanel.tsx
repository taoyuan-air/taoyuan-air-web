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
import { AlertTriangle } from 'lucide-react';
import {
  fetchPollutionEvents,
  fetchPollutionEventYears,
  type EventPollutant,
  type EventSeason,
  type PollutionEventsResponse,
} from '@/lib/pollutionEventsApi';

const C = {
  rose:        '#4895EC',
  roseAlpha:   'rgba(72,149,236,0.10)',
  roseBorder:  'rgba(72,149,236,0.28)',
  glass:       'rgba(255,255,255,0.90)',
  glassBorder: 'rgba(255,255,255,0.72)',
  glassShadow: '0 4px 20px rgba(30,58,95,0.12)',
  text:        '#0F1D3A',
  muted:       '#4A6080',
  hint:        '#7A9AC0',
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
      {/* 標題（與 IOP 密集觀測同樣式） */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        <div style={{
          width: 40, height: 40, borderRadius: 12, flexShrink: 0,
          background: C.roseAlpha, border: `1px solid ${C.roseBorder}`,
          display: 'flex', alignItems: 'center', justifyContent: 'center',
        }}>
          <AlertTriangle size={20} color={C.rose} strokeWidth={2} />
        </div>
        <div>
          <h1 style={{ margin: 0, fontSize: 22, fontWeight: 900, color: C.rose, lineHeight: 1.2 }}>
            歷史高污染事件
          </h1>
          <p style={{ margin: '3px 0 0', fontSize: 13, color: C.hint }}>
            桃園環境部 6 測站（中壢、大園、平鎮、桃園、觀音、龍潭）的臭氧與 PM<sub style={{ fontSize: '0.72em' }}>2.5</sub> 區域高污染事件
          </p>
        </div>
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
              border: `1px solid ${C.roseBorder}`, background: C.roseAlpha, color: C.rose,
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
                              background: on ? C.rose : 'rgba(122,154,192,0.12)',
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
      background: 'rgba(255,255,255,0.70)', border: `1px solid ${C.roseBorder}`,
    }}>
      {children}
    </div>
  );
}

function Chip({ active, onClick, color = C.rose, children }: {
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
      background: 'rgba(255,255,255,0.80)', border: `1px solid ${C.roseBorder}`,
    }}>
      <div style={{ fontSize: 11, fontWeight: 700, color: C.hint }}>{label}</div>
      <div style={{ fontSize: 18, fontWeight: 900, color: C.rose, fontVariantNumeric: 'tabular-nums' }}>{value}</div>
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
          color: value ? C.rose : C.muted,
          background: value ? C.roseAlpha : 'rgba(255,255,255,0.80)',
          border: `1px solid ${value ? C.rose : C.roseBorder}`,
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
          <path d="M2 3.5L5 6.5L8 3.5" stroke={value ? C.rose : C.hint} strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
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
            border: `1px solid ${C.roseBorder}`,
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
                  background: isActive ? C.rose : 'transparent',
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
