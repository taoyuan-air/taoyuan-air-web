'use client';

import React, { useEffect, useMemo, useState } from 'react';
import { Download, Table2, LineChart as LineIcon, X } from 'lucide-react';
import {
  CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts';
import {
  fetchStationTimeseries, type TimeseriesPoint, type TimeseriesResponse,
} from '@/lib/stationTimeseriesApi';
import { C as _C } from '@shared/constants/theme';
import { useAuth } from '@/lib/auth-context';

// grid / border 是此元件的表格線色
const C = {
  ..._C,
  grid:        'rgba(30,58,95,0.08)',
  border:      'rgba(30,58,95,0.10)',
  amber:       '#D97706',
  amberAlpha:  'rgba(217,119,6,0.10)',
};

export interface TimeseriesTarget {
  source: string;
  /** 傳給 API 的站名（氣象署為行政區） */
  station: string;
  /** 標題顯示用 */
  title: string;
  /** 預設顯示的測項（例如從氣象表格點進來先看溫度） */
  preferParam?: string;
}

/** '2026-12-07T18:00' → '12/7 18:00' */
function fmtT(t: string): string {
  const [d, hm] = t.split('T');
  const [, m, day] = d.split('-');
  return `${Number(m)}/${Number(day)} ${hm}`;
}
const HOUR = 3600_000;
/** 台灣時間字串 → epoch ms */
const toMs = (t: string) => new Date(`${t}:00+08:00`).getTime();
/** epoch ms → 台灣時間 'YYYY-MM-DDTHH:mm' */
const fromMs = (ms: number) => new Date(ms + 8 * HOUR).toISOString().slice(0, 16);
/** 軸標籤：整日顯示日期，其餘顯示「18時」 */
function fmtTick(ms: number): string {
  const t = fromMs(ms);
  const h = Number(t.slice(11, 13));
  return h === 0 ? fmtT(t).split(' ')[0] : `${h}時`;
}

type Row = { x: number; t: string; past?: number | null; future?: number | null };

export default function StationTimeseriesModal({
  target, onClose,
}: { target: TimeseriesTarget; onClose: () => void }) {
  const { isAdmin } = useAuth();
  const queryKey = `${target.source}|${target.station}`;
  const [result, setResult] = useState<{ key: string; data?: TimeseriesResponse; error?: string } | null>(null);
  const [paramKey, setParamKey] = useState<string | null>(null);
  const [view, setView] = useState<'chart' | 'table'>('chart');

  useEffect(() => {
    const ctrl = new AbortController();
    fetchStationTimeseries(target.source, target.station, ctrl.signal)
      .then(data => setResult({ key: queryKey, data }))
      .catch(e => { if (e.name !== 'AbortError') setResult({ key: queryKey, error: '時序資料載入失敗。' }); });
    return () => ctrl.abort();
  }, [target.source, target.station, queryKey]);

  // Esc 關閉
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const loading = !result || result.key !== queryKey;
  const data = loading ? undefined : result?.data;
  const error = loading ? undefined : result?.error;
  const params = data?.params ?? [];
  const active = params.find(p => p.key === paramKey)
    ?? params.find(p => p.key === target.preferParam)
    ?? params.find(p => p.key === 'pm25')
    ?? params[0];

  const rows: Row[] = useMemo(() => {
    if (!data || !active) return [];
    const k = active.key;
    const val = (p: TimeseriesPoint) => (typeof p[k] === 'number' ? (p[k] as number) : null);
    const merged = new Map<string, Row>();
    data.past.forEach(p => merged.set(p.t, { x: toMs(p.t), t: p.t, past: val(p) }));
    const lastPast = data.past[data.past.length - 1];
    // 預報虛線從最後一筆觀測接出去，兩段線才會連在一起
    if (lastPast && data.future.length) merged.get(lastPast.t)!.future = val(lastPast);
    data.future.forEach(p => {
      if (lastPast && p.t <= lastPast.t) return; // 與觀測重疊的時段以觀測為準
      merged.set(p.t, { x: toMs(p.t), t: p.t, future: val(p) });
    });
    return [...merged.values()].sort((a, b) => a.x - b.x);
  }, [data, active]);

  const nowT = data?.past.length ? data.past[data.past.length - 1].t : data?.future[0]?.t;
  // 每 3 小時一個刻度（對齊台灣時間整點）
  const ticks = useMemo(() => {
    if (rows.length < 2) return undefined;
    const lo = rows[0].x, hi = rows[rows.length - 1].x;
    const out: number[] = [];
    for (let m = Math.ceil((lo + 8 * HOUR) / (3 * HOUR)) * 3 * HOUR - 8 * HOUR; m <= hi; m += 3 * HOUR) out.push(m);
    return out;
  }, [rows]);
  const hasFuture = (data?.future.length ?? 0) > 0;
  const hasPast = (data?.past.length ?? 0) > 0;

  const downloadCsv = () => {
    if (!data) return;
    const keys = data.params.map(p => p.key);
    const header = ['時間', '類型', ...data.params.map(p => (p.unit ? `${p.label}(${p.unit})` : p.label))];
    const lines = [
      ...data.past.map(p => [p.t.replace('T', ' '), '觀測', ...keys.map(k => p[k] ?? '')]),
      ...data.future.map(p => [p.t.replace('T', ' '), '預報', ...keys.map(k => p[k] ?? '')]),
    ];
    const csv = '﻿' + [header, ...lines].map(r => r.join(',')).join('\n');
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = `${target.source}_${target.title}_24h.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const chip = (on: boolean): React.CSSProperties => ({
    padding: '5px 12px', borderRadius: 99, fontSize: 12, fontWeight: 700, cursor: 'pointer',
    border: `1px solid ${on ? C.primary : C.border}`,
    backgroundColor: on ? C.primaryAlpha : '#fff',
    color: on ? C.primary : C.muted,
  });
  const iconBtn: React.CSSProperties = {
    display: 'inline-flex', alignItems: 'center', gap: 6, padding: '6px 12px', borderRadius: 10,
    border: `1px solid ${C.border}`, backgroundColor: '#fff', color: C.muted,
    fontSize: 12, fontWeight: 700, cursor: 'pointer',
  };

  return (
    <div
      role="dialog" aria-modal="true" aria-label={`${target.title} 24 小時時序`}
      onClick={onClose}
      style={{
        position: 'fixed', inset: 0, zIndex: 1000, backgroundColor: 'rgba(15,29,58,0.35)',
        display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16,
      }}
    >
      <div
        onClick={e => e.stopPropagation()}
        style={{
          width: 'min(880px, 100%)', maxHeight: '90vh', overflowY: 'auto',
          backgroundColor: '#fff', borderRadius: 20, padding: 24,
          boxShadow: '0 20px 60px rgba(15,29,58,0.25)',
        }}
      >
        {/* Header */}
        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 12, marginBottom: 16 }}>
          <div style={{ flex: 1 }}>
            <div style={{ fontSize: 18, fontWeight: 800, color: C.text }}>{target.title}</div>
            <div style={{ fontSize: 12, color: C.hint, marginTop: 4 }}>
              {target.source}・{hasFuture ? '過去 24 小時觀測與未來 24 小時預報' : '過去 24 小時觀測'}
            </div>
          </div>
          <button type="button" style={iconBtn} onClick={() => setView(v => (v === 'chart' ? 'table' : 'chart'))} disabled={!data}>
            {view === 'chart' ? <Table2 size={14} /> : <LineIcon size={14} />}
            {view === 'chart' ? '表格' : '圖表'}
          </button>
          {/* 測站資料下載僅限管理員 */}
          {isAdmin && (
            <button type="button" style={iconBtn} onClick={downloadCsv} disabled={!data || (!hasPast && !hasFuture)}>
              <Download size={14} /> CSV
            </button>
          )}
          <button type="button" aria-label="關閉" onClick={onClose}
            style={{ ...iconBtn, padding: 6 }}>
            <X size={16} />
          </button>
        </div>

        {loading && <div style={{ padding: '60px 0', textAlign: 'center', color: C.hint }}>載入中…</div>}
        {error && <div style={{ padding: '60px 0', textAlign: 'center', color: C.amber }}>{error}</div>}

        {data && (
          <>
            {/* Param chips */}
            {params.length > 0 && (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 12 }}>
                {params.map(p => (
                  <button key={p.key} type="button" style={chip(p.key === active?.key)} onClick={() => setParamKey(p.key)}>
                    {p.label}
                  </button>
                ))}
              </div>
            )}

            {!hasPast && !hasFuture && (
              <div style={{ padding: '48px 0', textAlign: 'center', color: C.hint }}>目前沒有可顯示的時序資料。</div>
            )}

            {(hasPast || hasFuture) && active && view === 'chart' && (
              <>
                <div style={{ display: 'flex', gap: 16, fontSize: 12, color: C.muted, marginBottom: 4 }}>
                  {hasPast && <Legend dashed={false} label="觀測" />}
                  {hasFuture && <Legend dashed label="預報" />}
                  <span style={{ marginLeft: 'auto', color: C.hint }}>{active.label}{active.unit ? `（${active.unit}）` : ''}</span>
                </div>
                <div style={{ width: '100%', height: 300 }}>
                  <ResponsiveContainer>
                    <LineChart data={rows} margin={{ top: 12, right: 16, bottom: 4, left: 0 }}>
                      <CartesianGrid stroke={C.grid} vertical={false} />
                      <XAxis dataKey="x" type="number" scale="time" domain={['dataMin', 'dataMax']}
                        ticks={ticks} tickFormatter={fmtTick} minTickGap={16}
                        tick={{ fontSize: 11, fill: C.hint }} axisLine={{ stroke: C.grid }} tickLine={false} />
                      <YAxis width={44} tick={{ fontSize: 11, fill: C.hint }} axisLine={false} tickLine={false} />
                      <Tooltip
                        cursor={{ stroke: C.hint, strokeWidth: 1 }}
                        labelFormatter={l => fmtT(fromMs(Number(l)))}
                        formatter={(v, name) => [
                          `${v}${active.unit ? ` ${active.unit}` : ''}`,
                          name === 'future' ? '預報' : '觀測',
                        ]}
                        contentStyle={{ borderRadius: 10, border: `1px solid ${C.border}`, fontSize: 12, color: C.text }}
                      />
                      {nowT && hasPast && hasFuture && (
                        <ReferenceLine x={toMs(nowT)} stroke={C.hint} strokeDasharray="2 4"
                          label={{ value: '現在', position: 'insideTopRight', fontSize: 11, fill: C.hint }} />
                      )}
                      <Line type="monotone" dataKey="past" stroke={C.primary} strokeWidth={2}
                        dot={false} activeDot={{ r: 4 }} connectNulls={false} isAnimationActive={false} />
                      {hasFuture && (
                        <Line type="monotone" dataKey="future" stroke={C.primary} strokeWidth={2} strokeDasharray="6 4"
                          dot={false} activeDot={{ r: 4 }} connectNulls={false} isAnimationActive={false} />
                      )}
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </>
            )}

            {(hasPast || hasFuture) && view === 'table' && (
              <div style={{ overflowX: 'auto', maxHeight: 360, border: `1px solid ${C.border}`, borderRadius: 12 }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                  <thead>
                    <tr>
                      {['時間', '類型', ...params.map(p => (p.unit ? `${p.label} (${p.unit})` : p.label))].map(h => (
                        <th key={h} style={{
                          position: 'sticky', top: 0, backgroundColor: '#F3F8FE', color: C.muted,
                          padding: '8px 10px', textAlign: 'left', whiteSpace: 'nowrap', fontWeight: 700,
                        }}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {[...data.past.map(p => ({ p, kind: '觀測' })), ...data.future.map(p => ({ p, kind: '預報' }))].map(({ p, kind }) => (
                      <tr key={`${kind}-${p.t}`}>
                        <td style={{ padding: '6px 10px', borderTop: `1px solid ${C.grid}`, whiteSpace: 'nowrap', color: C.text }}>{fmtT(p.t)}</td>
                        <td style={{ padding: '6px 10px', borderTop: `1px solid ${C.grid}`, color: C.hint }}>{kind}</td>
                        {params.map(prm => (
                          <td key={prm.key} style={{ padding: '6px 10px', borderTop: `1px solid ${C.grid}`, color: C.text }}>
                            {p[prm.key] ?? '—'}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {data.notes.length > 0 && (
              <ul style={{
                margin: '14px 0 0', padding: '10px 14px 10px 28px', borderRadius: 12,
                backgroundColor: C.amberAlpha, color: C.amber, fontSize: 12, lineHeight: 1.7,
              }}>
                {data.notes.map(n => <li key={n}>{n}</li>)}
              </ul>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function Legend({ dashed, label }: { dashed: boolean; label: string }) {
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
      <svg width="22" height="6" aria-hidden>
        <line x1="1" y1="3" x2="21" y2="3" stroke={C.primary} strokeWidth="2"
          strokeDasharray={dashed ? '5 3' : undefined} strokeLinecap="round" />
      </svg>
      {label}
    </span>
  );
}
