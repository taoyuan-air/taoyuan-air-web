'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import dynamic from 'next/dynamic';
import { API_BASE } from '@/lib/apiBase';
import type { HistoryGrid } from '@/components/map/HistoricalPM25Map';
import { AuthGuard } from '@/components/auth/AuthGuard';
import styles from './history.module.css';
import { PM25_BANDS, pm25Color, pm25BandGradient } from '@/lib/pm25Palette';
import HistoryTimePicker from '@/components/map/HistoryTimePicker';
import TrainingReport from '@/components/map/TrainingReport';
import * as Popover from '@radix-ui/react-popover';
import { ArrowDownToLine, ArrowRight, ChartNoAxesCombined, Info, LoaderCircle } from 'lucide-react';

const HistoryMap = dynamic(() => import('@/components/map/HistoricalPM25Map'), { ssr: false });
type Catalog = { dates: Record<string, string[]>; run_id: string; legend: { color: string; range: string }[] };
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

async function readResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.detail === 'string' ? body.detail : `服務暫時無法使用（${response.status}）`);
  }
  return response.json() as Promise<T>;
}

export default function HistoryPage() {
  const [reportOpen, setReportOpen] = useState(false);
  const closeReport = useCallback(() => setReportOpen(false), []);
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

  const load = useCallback(async (time: string) => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    requestedTime.current = time;
    displayed.current = '';
    setBusy(true); setError(''); setData(null);
    try {
      const result = await fetch(`${API_BASE}/ml/history/grid?time=${encodeURIComponent(time)}`, { signal: controller.signal });
      const grid = await readResponse<HistoryGrid>(result);
      if (!controller.signal.aborted) {
        displayed.current = time;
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
    const timer = window.setInterval(() => setClock(taipeiClock()), 60_000);
    return () => { window.clearInterval(timer); request.current?.abort(); };
  }, []);

  useEffect(() => {
    if (mode !== 'latest') return;
    let stopped = false;
    let controller: AbortController | null = null;
    const refresh = async () => {
      if (document.visibilityState === 'hidden') return;
      controller?.abort();
      controller = new AbortController();
      const signal = controller.signal;
      const now = taipeiClock();
      setClock(now);
      try {
        const response = await fetch(`${API_BASE}/ml/history/catalog`, { signal, cache: 'no-store' });
        const value = await readResponse<Catalog>(response);
        const times = Object.entries(value.dates).flatMap(([day, entries]) => entries.map(entry => `${day}T${entry}`))
          .filter(time => timestampValue(time.slice(0, 10), time.slice(11)) <= now).sort();
        if (!times.length) throw new Error('目前沒有可用的網格資料。');
        if (stopped || signal.aborted) return;
        setCatalog(value); setRefreshError('');
        const latest = times[times.length - 1];
        setDate(latest.slice(0, 10)); setHour(latest.slice(11));
        if (displayed.current !== latest && requestedTime.current !== latest) void load(latest);
        else if (displayed.current === latest) { setError(''); setBusy(false); }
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
  const historyDates = dates.filter(day => catalog!.dates[day].some(entry => {
    const value = timestampValue(day, entry);
    return value >= clock - HISTORY_MS && value <= clock;
  }));
  const hours = (catalog?.dates[date] ?? []).filter(entry => {
    const value = timestampValue(date, entry);
    return value >= clock - HISTORY_MS && value <= clock;
  });
  const recentDates = historyDates.slice(-4);
  function selectDate(next: string) {
    const nextHours = (catalog?.dates[next] ?? []).filter(entry => timestampValue(next, entry) >= clock - HISTORY_MS && timestampValue(next, entry) <= clock);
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
      setClock(now);
      const available = dates.flatMap(day => (catalog?.dates[day] ?? []).map(entry => `${day}T${entry}`))
        .filter(time => timestampValue(time.slice(0, 10), time.slice(11)) >= now - HISTORY_MS && timestampValue(time.slice(0, 10), time.slice(11)) <= now).sort();
      const last = available[available.length - 1];
      if (last) { setDate(last.slice(0, 10)); setHour(last.slice(11)); }
      else { setDate(''); setHour(''); }
    }
  }
  function downloadGrid() {
    if (!data) return;
    const blob = new Blob([JSON.stringify(data)], { type: 'application/geo+json;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `taoyuan-pm25-${data.metadata.timestamp.slice(0, 13).replace(/[:T]/g, '-')}.geojson`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return <AuthGuard><div className={styles.page}>
    <div hidden>
    <header className={styles.header}>
      <div className={styles.identity}>
        <div><h1>桃園歷史 PM<sub>2.5</sub></h1><p>小時濃度推估 <span>·</span> 3 km × 3 km 網格</p></div>
      </div>
      <div className={styles.actions}>
        <button type="button" className={styles.reportButton} aria-expanded={reportOpen} aria-controls="training-report" onClick={() => setReportOpen(value => !value)}><ChartNoAxesCombined size={15} />訓練成果</button>
        <button type="button" onClick={downloadGrid} disabled={!data} className={styles.download} aria-label="下載目前時刻 GeoJSON"><ArrowDownToLine size={15} /><span>下載 GeoJSON</span></button>
        <Popover.Root>
          <Popover.Trigger asChild><button type="button" className={styles.infoButton} aria-label="查看地圖說明"><Info size={18} /></button></Popover.Trigger>
          <Popover.Portal><Popover.Content className={styles.detailsPanel} sideOffset={10} align="end" collisionPadding={12} aria-label="地圖說明">
            <h2>關於這張地圖</h2>
            <p>以台灣時間顯示小時 PM<sub>2.5</sub> 空間推估，每格 3 km × 3 km，邊界依桃園市界裁切。</p>
            <p>配色每 2 µg/m³ 一階（0–未滿 2、2–未滿 4，依此類推），由綠經黃、橘、紅至紫與深紫，跨日期使用固定色階。圖例各濃度區間等高顯示，切點參考日空氣品質指標文件。本圖不是日 AQI 或 24 小時平均。</p>
            <p>網格值為格內代表點推估。離測站較遠的地區，尤其南部山區，請審慎解讀。</p>
            {dates.length > 0 && <p>可用日期：{dates[0]} 至 {dates[dates.length - 1]}。</p>}
          </Popover.Content></Popover.Portal>
        </Popover.Root>
      </div>
    </header>
    </div>
    <div className={styles.queryBar}>
      <div className={styles.modeButtons} role="group" aria-label="資料模式">
        <button type="button" aria-pressed={mode === 'latest'} onClick={() => selectMode('latest')}>即時</button>
        <button type="button" aria-pressed={mode === 'history'} onClick={() => selectMode('history')}>歷史</button>
      </div>
      {mode === 'latest' ? <div className={styles.latestStatus} aria-live="polite">
        {data ? <>資料時間 <strong>{data.metadata.timestamp.slice(0, 16).replace('T', ' ')}</strong>
          {clock - timestampValue(data.metadata.timestamp.slice(0, 10), data.metadata.timestamp.slice(11, 16)) > 2 * 60 * 60 * 1000 && <span className={styles.stale}>資料尚未更新至近期</span>}
          {refreshError && <span className={styles.stale}>更新檢查失敗：{refreshError}</span>}</> : error ? '無法取得最新資料' : '正在取得最新可用資料'}
      </div> :
      <form className={styles.form} onSubmit={event => {
        event.preventDefault();
        if (hours.includes(hour)) void load(`${date}T${hour}`);
      }}>
        {recentDates.length > 0 && <div className={styles.recentGroup} role="group" aria-label="最近可用日期">
          <div className={styles.dateButtons}>
            {recentDates.map(value => <button type="button" key={value} className={styles.dateButton}
              aria-pressed={date === value} onClick={() => selectDate(value)}>
              {Number(value.slice(5, 7))}/{value.slice(8, 10)}
            </button>)}
          </div>
        </div>}
        <div className={styles.pickerGroup}>
          <HistoryTimePicker date={date} hour={hour} dates={historyDates} hours={hours} onDateChange={selectDate} onHourChange={setHour} />
        </div>
        <button disabled={busy || !hours.includes(hour)} type="submit">{busy ? <><LoaderCircle size={15} className={styles.spinner} />載入中</> : <>查看地圖<ArrowRight size={15} /></>}</button>
        {data && <span className={styles.currentTime}>地圖時間 {data.metadata.timestamp.slice(0, 16).replace('T', ' ')}</span>}
      </form>}
      <Popover.Root>
        <Popover.Trigger asChild>
          <button type="button" className={styles.mapInfoButton} aria-label="查看地圖資訊" title="地圖資訊"><Info size={17} /></button>
        </Popover.Trigger>
        <Popover.Portal>
          <Popover.Content className={styles.mapInfoPanel} side="bottom" align="end" sideOffset={10} collisionPadding={12} aria-label="地圖資訊">
            <h2>關於這張地圖</h2>
            <p>根據歷史測站資料推估桃園市各區域的小時 PM<sub>2.5</sub> 濃度，以 3 × 3 公里網格和色階呈現空間分布，方便比較不同時刻與區域的濃度變化。</p>
            <h3>如何使用</h3>
            <p>預設顯示最新可用資料；切換至「歷史」後選擇過去 72 小時內的日期與時間，再按「查看地圖」。拖曳或縮放地圖瀏覽區域，將游標移至網格上或點擊網格即可查看濃度，點擊測站標記可查看站點資訊。</p>
            <p className={styles.mapInfoCopyright}>© yenyu3、©Mminniehuang</p>
          </Popover.Content>
        </Popover.Portal>
      </Popover.Root>
    </div>
    <section className={styles.map} aria-label="歷史空間分布" aria-busy={busy}>
      <HistoryMap data={data} />
      {(busy || error || (mode === 'history' && !historyDates.length) || (mode === 'history' && !hours.length)) && <div aria-live="polite" className={styles.status}>
      {busy ? '正在載入網格，首次查詢約需 10–30 秒…' : error ? <span role="alert" className={styles.error}>{error}</span> : !historyDates.length ?
        '過去 72 小時尚無可用資料。' : '此日期沒有足夠資料，請選擇其他日期。'}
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
  {reportOpen && <TrainingReport onClose={closeReport} />}
  </div></AuthGuard>;
}
