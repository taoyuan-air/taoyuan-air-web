'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import dynamic from 'next/dynamic';
import { API_BASE } from '@/lib/apiBase';
import type { HistoryGrid } from '@/components/history/HistoricalPM25Map';
import { AuthGuard } from '@/components/auth/AuthGuard';
import styles from '@/components/history/HistoryPage.module.css';
import { PM25_BANDS, pm25Color, pm25BandGradient } from '@/lib/pm25Palette';
import HistoryTimePicker from '@/components/history/HistoryTimePicker';
import { historyRefresh, latestRefresh } from '@/lib/history/refresh';
import { loadSnapshotGrid, readHistoryResponse } from '@/lib/history/snapshotRequest';
import * as Popover from '@radix-ui/react-popover';
import { ArrowRight, Info, LoaderCircle } from 'lucide-react';

const HistoryMap = dynamic(() => import('@/components/history/HistoricalPM25Map'), { ssr: false });
type Catalog = { dates: Record<string, string[]>; server_time?: string; latest_ready?: string | null; latest_snapshot_id?: string | null;
  slots?: { time: string; status: string; snapshot_id: string | null }[] };
const SNAPSHOTS = process.env.NEXT_PUBLIC_HISTORY_SNAPSHOTS === 'true';
const HISTORY_API = `/ml/history${SNAPSHOTS ? '/snapshots' : ''}`;
const REFRESH_MS = 5 * 60 * 1000;
const HISTORY_MS = 72 * 60 * 60 * 1000;

function taipeiClock(): number {
  const parts = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Taipei', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).formatToParts(new Date());
  const value = (type: string) => Number(parts.find(part => part.type === type)?.value);
  return Date.UTC(value('year'), value('month') - 1, value('day'), value('hour'), value('minute'));
}

function timestampValue(date: string, hour: string): number {
  return Date.parse(`${date}T${hour}:00Z`);
}

export default function HistoryPage() {
  const [infoOpen, setInfoOpen] = useState(false);
  const infoCloseTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const infoPointerType = useRef('');
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [date, setDate] = useState('');
  const [hour, setHour] = useState('');
  const [data, setData] = useState<HistoryGrid | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [mode, setMode] = useState<'latest' | 'history'>('latest');
  const [clock, setClock] = useState(taipeiClock);
  const [refreshError, setRefreshError] = useState('');
  const request = useRef<AbortController | null>(null);
  const requestedTime = useRef('');
  const displayed = useRef('');
  const serverClock = useRef<{ value: number; captured: number } | null>(null);

  useEffect(() => () => { if (infoCloseTimer.current) clearTimeout(infoCloseTimer.current); }, []);
  function openInfo() {
    if (infoCloseTimer.current) clearTimeout(infoCloseTimer.current);
    setInfoOpen(true);
  }
  function closeInfoLater() {
    if (infoCloseTimer.current) clearTimeout(infoCloseTimer.current);
    infoCloseTimer.current = setTimeout(() => setInfoOpen(false), 150);
  }

  const load = useCallback(async (time: string, snapshotId?: string | null) => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    const key = `${time}|${snapshotId ?? ''}`;
    requestedTime.current = key;
    setBusy(true); setError('');
    try {
      const params = new URLSearchParams({ time });
      if (snapshotId) params.set('snapshot_id', snapshotId);
      let resolvedKey = key;
      let grid: HistoryGrid;
      if (SNAPSHOTS && snapshotId) {
        const result = await loadSnapshotGrid<HistoryGrid>(`${API_BASE}${HISTORY_API}`, time, snapshotId, controller.signal);
        grid = result.grid;
        resolvedKey = `${time}|${result.snapshotId}`;
      } else grid = await readHistoryResponse<HistoryGrid>(
        await fetch(`${API_BASE}${HISTORY_API}/grid?${params}`, { signal: controller.signal, cache: 'no-store' }));
      if (!controller.signal.aborted) {
        displayed.current = resolvedKey;
        setData({ ...grid, features: grid.features.map(feature => ({
          ...feature, properties: { ...feature.properties, color: pm25Color(feature.properties.pm25) },
        })) });
      }
    } catch (cause) {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : '無法載入歷史網格。');
    } finally {
      if (request.current === controller) {
        request.current = null;
        requestedTime.current = '';
        if (!controller.signal.aborted) setBusy(false);
      }
    }
  }, []);

  useEffect(() => {
    const timer = window.setInterval(() => {
      const anchor = serverClock.current;
      setClock(SNAPSHOTS && anchor ? anchor.value + performance.now() - anchor.captured : taipeiClock());
    }, 60_000);
    return () => { window.clearInterval(timer); request.current?.abort(); };
  }, []);

  useEffect(() => {
    if (mode !== 'latest' && !SNAPSHOTS) return;
    let stopped = false;
    let controller: AbortController | null = null;
    const refresh = async () => {
      if (document.visibilityState === 'hidden') return;
      controller?.abort();
      controller = new AbortController();
      const signal = controller.signal;
      const now = taipeiClock();
      if (!SNAPSHOTS) setClock(now);
      try {
        const value = await readHistoryResponse<Catalog>(
          await fetch(`${API_BASE}${HISTORY_API}/catalog`, { signal, cache: 'no-store' }));
        if (stopped || signal.aborted) return;
        if (SNAPSHOTS && value.server_time) {
          const serverTime = Date.parse(value.server_time);
          if (Number.isFinite(serverTime)) {
            const taipeiTime = serverTime + 8 * 60 * 60 * 1000;
            serverClock.current = { value: taipeiTime, captured: performance.now() };
            setClock(taipeiTime);
          }
        }
        setCatalog(value); setRefreshError('');
        if (mode === 'history' && SNAPSHOTS) {
          const days = [...new Set((value.slots ?? []).filter(slot => slot.status === 'ready' && slot.snapshot_id).map(slot => slot.time.slice(0, 10)))].sort();
          if (days.length) setDate(previous => days.includes(previous) ? previous : days[days.length - 1]);
          const decision = historyRefresh(value.slots ?? [], displayed.current, requestedTime.current);
          if (decision.action === 'load') void load(decision.time, decision.snapshotId);
          return;
        }
        if (mode === 'history') return;
        const times = Object.entries(value.dates).flatMap(([day, entries]) => entries.map(entry => `${day}T${entry}`))
          .filter(time => timestampValue(time.slice(0, 10), time.slice(11)) <= now).sort();
        const latest = SNAPSHOTS ? value.latest_ready?.slice(0, 16) : times[times.length - 1];
        if (!latest || (SNAPSHOTS && !value.latest_snapshot_id)) throw new Error('目前沒有可用的網格資料。');
        const snapshotId = SNAPSHOTS ? value.latest_snapshot_id : null;
        setDate(latest.slice(0, 10)); setHour(latest.slice(11));
        const decision = latestRefresh(latest, snapshotId ?? null, displayed.current, requestedTime.current);
        if (decision.action === 'load') void load(decision.time, decision.snapshotId);
        else if (decision.action === 'cancel') {
          request.current?.abort();
          request.current = null;
          requestedTime.current = '';
          setError(''); setBusy(false);
        } else if (!requestedTime.current) { setError(''); setBusy(false); }
      } catch (cause) {
        if (stopped || signal.aborted) return;
        const message = cause instanceof Error ? cause.message : '無法載入資料目錄。';
        if (displayed.current || requestedTime.current) setRefreshError(message);
        else { setError(message); setBusy(false); }
      }
    };
    void refresh();
    const timer = window.setInterval(refresh, REFRESH_MS);
    const onVisibility = () => { if (document.visibilityState === 'visible') void refresh(); };
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      stopped = true;
      controller?.abort();
      request.current?.abort();
      request.current = null;
      requestedTime.current = '';
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [mode, load]);

  const dates = catalog ? Object.keys(catalog.dates).sort() : [];
  const readySlots = (catalog?.slots ?? []).filter(slot => slot.status === 'ready' && slot.snapshot_id);
  const slotDates = [...new Set(readySlots.map(slot => slot.time.slice(0, 10)))].sort();
  const historyDates = SNAPSHOTS ? slotDates : dates.filter(day => catalog!.dates[day].some(entry => {
    const value = timestampValue(day, entry);
    return value >= clock - HISTORY_MS && value <= clock;
  }));
  const hours = SNAPSHOTS ? (catalog?.dates[date] ?? []) : (catalog?.dates[date] ?? []).filter(entry => {
    const value = timestampValue(date, entry);
    return value >= clock - HISTORY_MS && value <= clock;
  });
  const hourOptions = SNAPSHOTS ? (catalog?.slots ?? []).filter(slot => slot.time.slice(0, 10) === date).map(slot => ({
    value: slot.time.slice(11, 16), label: slot.time.slice(11, 16),
    disabled: slot.status !== 'ready' || !slot.snapshot_id,
  })) : undefined;
  function selectDate(next: string) {
    const nextHours = (catalog?.dates[next] ?? []).filter(entry => SNAPSHOTS || (timestampValue(next, entry) >= clock - HISTORY_MS && timestampValue(next, entry) <= clock));
    setDate(next);
    setHour(nextHours.includes(hour) ? hour : nextHours[0] ?? '');
  }
  function selectMode(next: 'latest' | 'history') {
    if (next === mode) return;
    setRefreshError(''); setError('');
    request.current?.abort();
    request.current = null;
    requestedTime.current = '';
    if (next === 'latest') { displayed.current = ''; setData(null); setBusy(true); }
    else setBusy(false);
    setMode(next);
    if (next === 'history') {
      const now = taipeiClock();
      if (!SNAPSHOTS) setClock(now);
      const available = dates.flatMap(day => (catalog?.dates[day] ?? []).map(entry => `${day}T${entry}`))
        .filter(time => SNAPSHOTS || (timestampValue(time.slice(0, 10), time.slice(11)) >= now - HISTORY_MS && timestampValue(time.slice(0, 10), time.slice(11)) <= now)).sort();
      const last = available[available.length - 1];
      if (last) { setDate(last.slice(0, 10)); setHour(last.slice(11)); }
      else { setDate(SNAPSHOTS ? slotDates[slotDates.length - 1] ?? '' : ''); setHour(''); }
    }
  }
  return <AuthGuard><div className={styles.page}>
    <div className={styles.queryBar}>
      <div className={styles.modeButtons} role="group" aria-label="資料模式">
        <button type="button" aria-pressed={mode === 'latest'} onClick={() => selectMode('latest')}>即時</button>
        <button type="button" aria-pressed={mode === 'history'} onClick={() => selectMode('history')}>歷史</button>
      </div>
      {mode === 'latest' ? <div className={styles.latestStatus} aria-live="polite">
        {data ? <><span className={styles.currentTime}>資料時間 <strong>{data.metadata.timestamp.slice(0, 16).replace('T', ' ')}</strong>（台灣時間）</span>
          {clock - timestampValue(data.metadata.timestamp.slice(0, 10), data.metadata.timestamp.slice(11, 16)) > 3 * 60 * 60 * 1000 && <span className={styles.stale}>資料延遲</span>}
          {refreshError && <span className={styles.stale} title={refreshError}>更新失敗</span>}</> : error ? '無法取得資料' : '載入中…'}
      </div> :
      <form className={styles.form} onSubmit={event => {
        event.preventDefault();
        if (hours.includes(hour)) {
          const time = `${date}T${hour}`;
          const snapshot = catalog?.slots?.find(slot => slot.time.slice(0, 16) === time && slot.status === 'ready');
          if (!SNAPSHOTS || snapshot?.snapshot_id) void load(time, snapshot?.snapshot_id);
        }
      }}>
        <div className={styles.pickerGroup}>
          <HistoryTimePicker date={date} hour={hour} dates={historyDates} hours={hours} hourOptions={hourOptions} onDateChange={selectDate} onHourChange={setHour} />
        </div>
        <button disabled={busy || !hours.includes(hour)} type="submit">{busy ? <><LoaderCircle size={15} className={styles.spinner} />載入中</> : <>查看地圖<ArrowRight size={15} /></>}</button>
        {data && <span className={styles.currentTime}>地圖時間 <strong>{data.metadata.timestamp.slice(0, 16).replace('T', ' ')}</strong>（台灣時間）</span>}
        {refreshError && <span className={styles.stale} title={refreshError}>更新失敗</span>}
      </form>}
      <Popover.Root open={infoOpen} onOpenChange={setInfoOpen}>
        <Popover.Trigger asChild>
          <button type="button" className={styles.mapInfoButton} aria-label="查看地圖資訊"
            onPointerEnter={event => { if (event.pointerType === 'mouse') openInfo(); }}
            onPointerLeave={event => { if (event.pointerType === 'mouse') closeInfoLater(); }}
            onPointerDown={event => { infoPointerType.current = event.pointerType; }}
            onClick={event => { if (event.detail > 0 && infoPointerType.current === 'mouse') event.preventDefault(); }}><Info size={17} /></button>
        </Popover.Trigger>
        <Popover.Portal>
          <Popover.Content className={styles.mapInfoPanel} side="bottom" align="end" sideOffset={10} collisionPadding={12} aria-label="地圖資訊"
            onOpenAutoFocus={event => event.preventDefault()}
            onPointerEnter={event => { if (event.pointerType === 'mouse') openInfo(); }}
            onPointerLeave={event => { if (event.pointerType === 'mouse') closeInfoLater(); }}>
            <h2>關於本圖</h2>
            <p>本圖呈現桃園市逐時 PM<sub>2.5</sub> 濃度之空間分布。系統整合環境部及桃園市環境保護局空氣品質測站與中央氣象署氣象觀測資料，以機器學習空間推估模型計算 3 × 3 公里網格濃度（單位 µg/m³），並逐時自動更新。</p>
            <h3>資料說明</h3>
            <p>時間以臺灣時間（UTC+8）表示。依上游資料發布時程，最新時段約於整點後 1 至 2 小時發布。測站標記以彩色表示參與該時段推估之測站，灰色表示該時段無可用觀測資料。</p>
            <h3>使用方式</h3>
            <p>預設顯示最新時段；切換至「歷史」並選擇日期與時間後，點選「查看地圖」即可查詢過去 72 小時之資料。點選網格可檢視推估濃度，點選測站標記可檢視站點資訊。</p>
            <p className={styles.mapInfoCopyright}>© yenyu3、©Mminniehuang</p>
          </Popover.Content>
        </Popover.Portal>
      </Popover.Root>
    </div>
    <section className={styles.map} aria-label="歷史空間分布" aria-busy={busy}>
      <HistoryMap data={data} />
      {(busy || error || (mode === 'history' && !historyDates.length) || (mode === 'history' && !hours.length)) && <div aria-live="polite" className={styles.status}>
      {busy ? (data ? `載入中，目前顯示 ${data.metadata.timestamp.slice(0, 16).replace('T', ' ')}` : SNAPSHOTS ? '載入中…' : '正在載入網格，首次查詢約需 10–30 秒…') : error ? <span role="alert" className={styles.error}>{error}</span> : !historyDates.length ?
        '過去 72 小時沒有資料' : '此日期沒有資料'}
      </div>}
    <aside className={styles.legend} aria-label="PM2.5 濃度色階，每 2 微克每立方公尺一階，由綠至紫，數字標示濃度切點，各區間等寬">
      <span className={styles.legendTitle}>PM<sub>2.5</sub><span>µg/m³</span></span>
      <div className={styles.legendScale}>
        <span className={styles.legendTop}>≥ {PM25_BANDS[PM25_BANDS.length - 1].upper}</span>
        {PM25_BANDS.map(item => <div key={item.lower} className={styles.legendBand} aria-label={`${item.range} µg/m³`}>
          <span className={styles.swatch} style={{ background: pm25BandGradient(item, 'to right') }} /><span className={styles.legendTick}>{item.lower}</span>
        </div>)}
      </div>
    </aside>
    </section>
  </div></AuthGuard>;
}
