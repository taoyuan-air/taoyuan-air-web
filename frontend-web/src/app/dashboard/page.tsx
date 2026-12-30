'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ChevronsRight, Frown, MapPin, Meh, Smile,
  Sun, Cloud, CloudRain, CloudDrizzle, CloudLightning, Droplet, Wind,
} from 'lucide-react';
import type { MoeStationData } from '@shared/api/moe';
import {
  getWeatherIconKey,
  type CurrentWeatherData,
  type ForecastDay,
  type WeatherIconKey,
} from '@shared/api/cwa';
import {
  EPA_STATION_TO_DISTRICT,
  TYDEP_STATION_TO_DISTRICT,
  findNearestDistrict,
} from '@shared/constants/districts';
import { AQI_LEVELS, POLLUTANT_BREAKPOINTS, type Pollutant } from '@shared/constants/airHealth';
import TaoyuanSVGMap from '@/components/map/TaoyuanSVGMap';
import type { WeatherOverlay } from '@/components/map/TaoyuanSVGMap';
import { API_BASE } from '@/lib/apiBase';
import { LoadingSpinner } from '@/components/common/LoadingSpinner';
import { C as _C } from '@shared/constants/theme';

const fetchMoeStations = (): Promise<MoeStationData[]> =>
  fetch(`${API_BASE}/moe`)
    .then(r => r.json())
    .then(response => response.data);

// TYDEP 空品卡（帶推算後的 aqi）
interface TydepAirCard {
  id: string;
  station: string;
  region: string;
  source: string;
  time: string;
  aqi: number | null;
  pm25: number | null;
  pm10: number | null;
  o3: number | null;
  no2: number | null;
  so2: number | null;
  co: number | null;
}
interface TydepLatestResponse {
  airData: TydepAirCard[];
  latestAt?: string | null;
}

const fetchTydepLatest = (): Promise<TydepLatestResponse> =>
  fetch(`${API_BASE}/explorer/tydep/latest?hours=48`, { credentials: 'include' })
    .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); });

const C = {
  ..._C,
  glassShadow:  'rgba(30,58,95,0.10)',
  glassInner:   'rgba(255,255,255,0.80)',
};

// 顏色統一從 AQI_LEVELS 取，與 airHealth.ts 保持一致
const COLORS = Object.fromEntries(
  [['good', 1], ['moderate', 2], ['unhealthySensitive', 3], ['unhealthy', 4], ['veryUnhealthy', 5], ['hazardous', 6]]
    .map(([key, id]) => [key, AQI_LEVELS.find(l => l.id === id)!.hex])
) as Record<string, string>;

/**
 * 依 POLLUTANT_BREAKPOINTS 找出濃度落點的 AQI 等級索引（對應 AQI_LEVELS）。
 * `scale` 用於單位換算：O₃ 資料為 ppb，breakpoints 為 ppm，故乘 1000。
 * 回傳值同時作為條狀圖「目前實際值所在區段」的依據。
 */
const getPollutantLevelIndex = (pollutant: Pollutant, v: number, scale = 1): number => {
  const bp = POLLUTANT_BREAKPOINTS[pollutant];
  for (let i = 0; i < bp.length; i++) {
    const range = bp[i];
    if (range && v <= range[1] * scale) return i;
  }
  return bp.length - 1;
};

// PM2.5 分級：依 POLLUTANT_BREAKPOINTS['PM2.5']（114 年標準），對應 AQI_LEVELS 色碼
const getPM25Color = (v: number): string =>
  AQI_LEVELS[getPollutantLevelIndex('PM2.5', v)].hex;


const getAQIColor = (aqi: number): string => {
  const level = AQI_LEVELS.find(l => aqi >= l.min && aqi <= l.max) ?? AQI_LEVELS[AQI_LEVELS.length - 1];
  return level.hex;
};

const getAQIStatus = (aqi: number): string => {
  const level = AQI_LEVELS.find(l => aqi >= l.min && aqi <= l.max) ?? AQI_LEVELS[AQI_LEVELS.length - 1];
  return level.label;
};

// O₃ 分級（ppb）：換算回 POLLUTANT_BREAKPOINTS['O3_8h']（ppm）後對照 AQI_LEVELS 色碼
const getO3Color = (v: number): string =>
  AQI_LEVELS[getPollutantLevelIndex('O3_8h', v, 1000)].hex;

interface PollutantSegment {
  /** AQI_LEVELS 索引（亦即該區段的等級） */
  level: number;
  color: string;
  startVal: number;
  endVal: number;
}

/**
 * 把污染物的官方分級區間轉成條狀圖顏色區段。
 * 各級上界一律 clamp 在 `max`（bar 現行上限）：不為了容納污染物最大值放大刻度，
 * 避免前面低濃度區段被壓縮成密集細條。
 */
const buildPollutantSegments = (pollutant: Pollutant, max: number, scale = 1): PollutantSegment[] => {
  const bp = POLLUTANT_BREAKPOINTS[pollutant];
  const segments: PollutantSegment[] = [];
  let prev = 0;
  for (let i = 0; i < bp.length; i++) {
    const range = bp[i];
    if (!range) continue;
    const end = Math.min(range[1] * scale, max);
    if (end <= prev) continue;
    segments.push({ level: i, color: AQI_LEVELS[i].hex, startVal: prev, endVal: end });
    prev = end;
    if (prev >= max) break;
  }
  // 分級上界低於 bar 上限時（如 O₃ 第 6 級改用 1h 不列出），延伸最後一級補滿
  if (segments.length > 0 && prev < max) {
    segments[segments.length - 1].endVal = max;
  }
  return segments;
};

// 條狀圖區段（max 維持現狀：PM2.5 150 μg/m³、O₃ 200 ppb）
const PM25_HBAR_MAX = 150;
const O3_HBAR_MAX = 200;
const PM25_HBAR_SEGMENTS = buildPollutantSegments('PM2.5', PM25_HBAR_MAX);
const O3_HBAR_SEGMENTS = buildPollutantSegments('O3_8h', O3_HBAR_MAX, 1000);

const WEATHER_ICON_MAP: Record<WeatherIconKey, typeof Sun> = {
  sun: Sun,
  cloud: Cloud,
  'cloud-rain': CloudRain,
  'cloud-drizzle': CloudDrizzle,
  'cloud-lightning': CloudLightning,
};

const getActivityInfo = (aqi: number) => {
  if (aqi <= 50) {
    return { icon: Smile, color: COLORS.good, advice: '正常戶外活動，無須特別注意。' };
  }
  if (aqi <= 100) {
    return { icon: Meh, color: COLORS.moderate, advice: '正常戶外活動。' };
  }
  if (aqi <= 150) {
    return {
      icon: Frown,
      color: COLORS.unhealthySensitive,
      advice: '若感不適，考慮減少戶外活動；學生建議減少長時間劇烈運動。',
    };
  }
  if (aqi <= 200) {
    return {
      icon: Frown,
      color: COLORS.unhealthy,
      advice: '若感不適，減少體力消耗；學生避免長時間劇烈運動並增加休息。',
    };
  }
  return {
    icon: Frown,
    color: aqi <= 300 ? COLORS.veryUnhealthy : COLORS.hazardous,
    advice: '減少或避免戶外活動；學生應停止戶外活動，課程調整至室內進行。',
  };
};

function SecLabel({ title, sub }: { title: React.ReactNode; sub?: string }) {
  return (
    <div className="dash-section-label">
      <div className="dash-section-dot" />
      <span>{title}</span>
      {sub && <small>{sub}</small>}
    </div>
  );
}

const GAUGE_SIZE = 210;
const STROKE_W = 12;
const GAUGE_R = (GAUGE_SIZE - STROKE_W) / 2;
const GAUGE_CIRC = 2 * Math.PI * GAUGE_R;

function AQIGauge({ aqi, animationKey }: { aqi: number; animationKey: string }) {
  const color = getAQIColor(aqi);
  const pct = Math.min(Math.max(aqi / 200, 0), 1);
  const offset = GAUGE_CIRC * (1 - pct);
  const center = GAUGE_SIZE / 2;

  return (
    <div className="aqi-gauge">
      <svg width={GAUGE_SIZE} height={GAUGE_SIZE} aria-hidden="true">
        <defs>
          <linearGradient id="aqi-ring-gradient" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%" stopColor={`${color}99`} />
            <stop offset="100%" stopColor={color} />
          </linearGradient>
        </defs>
        <circle
          cx={center}
          cy={center}
          r={GAUGE_R}
          stroke={color}
          strokeOpacity={0.25}
          strokeWidth={STROKE_W}
          fill="none"
        />
        <circle
          key={`aqi-ring-${animationKey}-${aqi}`}
          cx={center}
          cy={center}
          r={GAUGE_R}
          stroke="url(#aqi-ring-gradient)"
          strokeWidth={STROKE_W}
          fill="none"
          strokeDasharray={GAUGE_CIRC}
          strokeDashoffset={GAUGE_CIRC}
          strokeLinecap="round"
          transform={`rotate(-90, ${center}, ${center})`}
        >
          <animate
            attributeName="stroke-dashoffset"
            from={GAUGE_CIRC}
            to={offset}
            dur="1.2s"
            fill="freeze"
            calcMode="linear"
          />
        </circle>
      </svg>
      <div className="aqi-gauge-inner">
        <span className="aqi-label">AQI</span>
        <strong style={{ color }}>{aqi}</strong>
        <span className="aqi-pill" style={{ color, backgroundColor: `${color}33`, borderColor: `${color}55` }}>
          {getAQIStatus(aqi)}
        </span>
      </div>
    </div>
  );
}

function HBar({
  activeLevel,
  max,
  markerVal,
  segments,
  animationKey,
}: {
  /** 目前實際值所在的分級（AQI_LEVELS 索引），該區段以正常透明度顯示 */
  activeLevel: number;
  max: number;
  markerVal: number;
  segments: PollutantSegment[];
  animationKey: string;
}) {
  const markerPct = Math.min(markerVal / max, 1) * 100;
  // 實際值超出 bar 上限時，退而亮起最後一個可見區段
  const activeSegment = segments.find(s => s.level === activeLevel) ?? segments[segments.length - 1];
  return (
    <div className="hbar-wrap" key={animationKey}>
      <div className="hbar-track">
        {segments.map((seg, i) => {
          const startPct = (seg.startVal / max) * 100;
          const endPct = (seg.endVal / max) * 100;
          return (
            <div
              key={i}
              className="hbar-seg"
              style={{
                left: `${startPct}%`,
                width: `${endPct - startPct}%`,
                backgroundColor: seg.color,
                opacity: seg === activeSegment ? 1 : 0.22,
                // 依位置給圓角：track 的最後一個子元素是 .hbar-marker，:last-child 套不到最後一段
                borderRadius: i === 0
                  ? (segments.length === 1 ? '999px' : '999px 0 0 999px')
                  : i === segments.length - 1 ? '0 999px 999px 0' : undefined,  
              }}
            />
          );
        })}
        <div
          className="hbar-marker"
          style={{ left: `${markerPct}%` }}
        />
      </div>
    </div>
  );
}

/* ── 舊版 TrendBars（含未來 12h 預測）── 保留備用，已改為下方僅顯示過去和現在的版本
function TrendBars_WithFuture() {
  const BAR_W = 12;
  const BAR_GAP = 8;
  const MAX_H = 74;
  const WEEK = ['日', '一', '二', '三', '四', '五', '六'];

  const slots = useMemo(() => {
    const now = new Date();
    const currentHour = now.getHours();
    const items: { hour: number; date: Date; isPrediction: boolean; isNow: boolean }[] = [];

    for (let i = 12; i >= 1; i -= 1) {
      const d = new Date(now);
      d.setHours(currentHour - i, 0, 0, 0);
      items.push({ hour: d.getHours(), date: d, isPrediction: false, isNow: false });
    }

    items.push({ hour: currentHour, date: new Date(now), isPrediction: false, isNow: true });

    for (let i = 1; i <= 12; i += 1) {
      const d = new Date(now);
      d.setHours(currentHour + i, 0, 0, 0);
      items.push({ hour: d.getHours(), date: d, isPrediction: true, isNow: false });
    }

    return items;
  }, []);

  const data = TREND_DATA.slice(0, 25);
  const totalWidth = data.length * (BAR_W + BAR_GAP) - BAR_GAP;
  const pastWidth = 12 * (BAR_W + BAR_GAP);
  const nowOffset = pastWidth + BAR_W / 2;

  const barColor = (value: number, isPrediction: boolean) => {
    if (isPrediction) {
      if (value <= 0.3) return '#D9D9D9';
      if (value <= 0.5) return '#C4C4C4';
      if (value <= 0.7) return '#999999';
      return '#7B7B7B';
    }
    if (value <= 0.3) return '#7ec480';
    if (value <= 0.5) return '#f2d44a';
    if (value <= 0.7) return '#f87171';
    return '#c07bc0';
  };

  const dateLabel = (index: number) => {
    if (index === 0) return null;
    const curr = slots[index];
    const prev = slots[index - 1];
    if (!curr || !prev || curr.date.getDate() === prev.date.getDate()) return null;
    return `${curr.date.getMonth() + 1}/${curr.date.getDate()}(${WEEK[curr.date.getDay()]})`;
  };

  return (
    <div className="trend-scroll">
      <div className="trend-inner" style={{ width: totalWidth }}>
        <div className="trend-date-row">
          {data.map((_, index) => {
            const label = dateLabel(index);
            if (!label) return null;
            return (
              <span key={index} className="trend-date-label" style={{ left: index * (BAR_W + BAR_GAP) - 10 }}>
                {label}
              </span>
            );
          })}
        </div>

        <div className="trend-bars" style={{ gap: BAR_GAP }}>
          {data.map((value, index) => {
            const slot = slots[index] ?? { isPrediction: false, isNow: false };
            const label = dateLabel(index);
            return (
              <div key={index} className="trend-bar-wrap" style={{ width: BAR_W }}>
                {label && <span className="trend-day-line" />}
                <span
                  className="trend-bar"
                  style={{
                    height: Math.max(5, value * MAX_H),
                    width: BAR_W,
                    backgroundColor: barColor(value, slot.isPrediction),
                    borderColor: slot.isNow ? '#93C5FD' : 'transparent',
                  }}
                />
              </div>
            );
          })}
        </div>

        <div className="trend-hour-row">
          {data.map((_, index) => {
            const slot = slots[index];
            if (!slot) return null;
            return (
              <span
                key={index}
                className={`trend-hour${slot.isNow ? ' now' : ''}${slot.isPrediction ? ' prediction' : ''}`}
                style={{ left: index * (BAR_W + BAR_GAP) - 5 }}
              >
                {String(slot.hour).padStart(2, '0')}
              </span>
            );
          })}
        </div>

        <div className="trend-footer">
          <span>過去 12h</span>
          <strong style={{ left: nowOffset - 14 }}>NOW</strong>
          <span>未來 12h</span>
        </div>
      </div>
    </div>
  );
}
── 舊版結束 ── */

// PM2.5 y 軸上限（μg/m³）：225.5 為「危害」等級下緣，超過此值以滿高顯示
const PM25_MAX = 225.5;

/** 把 PM2.5 μg/m³ 轉成 0–1 的比例（上限 PM25_MAX） */
const pm25Ratio = (v: number) => Math.min(Math.max(v, 0) / PM25_MAX, 1);

type TrendPoint = { t: string; pm25?: number | null };

function TrendBars({ district }: { district: string }) {
  const BAR_W = 12;
  const BAR_GAP = 8;
  const NOW_BAR_W = 16;    
  const NOW_GAP_LEFT = 10; 
  const MAX_H = 100;
  const WEEK = ['日', '一', '二', '三', '四', '五', '六'];

  const scrollRef = React.useRef<HTMLDivElement>(null);
  const [isOverflow, setIsOverflow] = React.useState(false);
  const [tooltip, setTooltip] = React.useState<{ index: number; x: number; y: number } | null>(null);

  // 判斷此行政區是否有對應的環境部測站
  const sitename = useMemo(
    () => Object.entries(EPA_STATION_TO_DISTRICT).find(([, d]) => d === district)?.[0] ?? null,
    [district],
  );

  // EPA 找不到時，查 TYDEP 測站（僅龜山區→華亞科技園區、蘆竹區→新興國小）
  const tydepStationName = useMemo(
    () => sitename ? null : (Object.entries(TYDEP_STATION_TO_DISTRICT).find(([, d]) => d === district)?.[0] ?? null),
    [district, sitename],
  );

  const [trendPoints, setTrendPoints] = React.useState<TrendPoint[]>([]);
  const [trendLoading, setTrendLoading] = React.useState(false);
  const abortRef = useRef<AbortController | null>(null);

  React.useEffect(() => {
    // EPA 測站 api
    if (sitename) {
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      setTrendLoading(true);
      fetch(`${API_BASE}/moe/history?station=${encodeURIComponent(sitename)}&hours=25`, {
        credentials: 'include',
        signal: ctrl.signal,
      })
        .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
        .then((json: { past: TrendPoint[] }) => setTrendPoints(json.past ?? []))
        .catch(err => { if (err.name !== 'AbortError') setTrendPoints([]); })
        .finally(() => setTrendLoading(false));
      return () => ctrl.abort();
    }

    // TYDEP 測站 api
    if (tydepStationName) {
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      setTrendLoading(true);
      fetch(
        `${API_BASE}/explorer/timeseries?source=${encodeURIComponent('桃園市環保局')}&station=${encodeURIComponent(tydepStationName)}`,
        { credentials: 'include', signal: ctrl.signal },
      )
        .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
        .then((json: { past: TrendPoint[] }) => setTrendPoints(json.past ?? []))
        .catch(err => { if (err.name !== 'AbortError') setTrendPoints([]); })
        .finally(() => setTrendLoading(false));
      return () => ctrl.abort();
    }

    // 兩者皆無
    setTrendPoints([]);
  }, [sitename, tydepStationName]);

  React.useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const check = () => setIsOverflow(el.scrollWidth > el.clientWidth);
    const raf = requestAnimationFrame(check);
    const ro = new ResizeObserver(check);
    ro.observe(el);
    return () => { cancelAnimationFrame(raf); ro.disconnect(); };
  }, [trendPoints]);

  // 建立過去 24h + 現在的時間槽，不含未來
  const slots = useMemo(() => {
    const now = new Date();
    const currentHour = now.getHours();
    const items: { hour: number; date: Date; isNow: boolean }[] = [];
    for (let i = 24; i >= 1; i -= 1) {
      const d = new Date(now);
      d.setHours(currentHour - i, 0, 0, 0);
      items.push({ hour: d.getHours(), date: d, isNow: false });
    }
    items.push({ hour: currentHour, date: new Date(now), isNow: true });
    return items;
  }, []);

  // 把 API 回傳的資料對齊到時間槽（key：'YYYY-MM-DDTHH'）
  const pm25ByHour = useMemo(() => {
    const map = new Map<string, number>();
    for (const pt of trendPoints) {
      const hh = pt.t.slice(11, 13);
      const dateStr = pt.t.slice(0, 10);
      if (pt.pm25 != null) map.set(`${dateStr}T${hh}`, pt.pm25);
    }
    return map;
  }, [trendPoints]);

  const totalWidth = slots.length * (BAR_W + BAR_GAP) - BAR_GAP + (NOW_BAR_W - BAR_W) + NOW_GAP_LEFT;
  const nowOffset = 24 * (BAR_W + BAR_GAP) + NOW_GAP_LEFT + NOW_BAR_W / 2;

  const dateLabel = (index: number) => {
    if (index === 0) return null;
    const curr = slots[index];
    const prev = slots[index - 1];
    if (!curr || !prev || curr.date.getDate() === prev.date.getDate()) return null;
    return `${curr.date.getMonth() + 1}/${curr.date.getDate()}(${WEEK[curr.date.getDay()]})`;
  };

  // 無測站行政區
  if (!sitename && !tydepStationName) {
    return (
      <>
        <div className="trend-heading">
          <div className="dash-section-label" style={{ marginBottom: 0 }}>
            <div className="dash-section-dot" />
            <span>PM<sub style={{ fontSize: '0.75em' }}>2.5</sub> 趨勢</span>
          </div>
        </div>
        <div style={{ padding: '24px 0 8px', color: '#7A9AC0', fontSize: 13, fontWeight: 600, textAlign: 'center' }}>
          此區無提供監測資料
        </div>
      </>
    );
  }

  const displayStationName = sitename ?? tydepStationName ?? '';

  const activeSlot = tooltip !== null ? slots[tooltip.index] : null;
  const activeDateKey = activeSlot
    ? `${activeSlot.date.getFullYear()}-${String(activeSlot.date.getMonth() + 1).padStart(2, '0')}-${String(activeSlot.date.getDate()).padStart(2, '0')}T${String(activeSlot.hour).padStart(2, '0')}`
    : null;
  const activePm25 = activeDateKey ? (pm25ByHour.get(activeDateKey) ?? null) : null;

  return (
    <>
      <div className="trend-heading">
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <div className="dash-section-label" style={{ marginBottom: 18 }}>
            <div className="dash-section-dot" />
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 9 }}>
              <span>
                PM<sub style={{ fontSize: '0.75em', lineHeight: 0 }}>2.5</sub> 趨勢
              </span>
              <span style={{ fontSize: 10, fontWeight: 600, color: '#aaa' }}>{displayStationName}站</span>
            </div>
          </div>
          
        </div>
        {isOverflow && (
          <span className="scroll-hint">
            <ChevronsRight size={13} />
            左右滑動查看
          </span>
        )}
      </div>

      {trendLoading ? (
        <div style={{ padding: '24px 0 8px', display: 'flex', justifyContent: 'center' }}>
          <LoadingSpinner size={18} label="載入趨勢資料…" />
        </div>
      ) : (
        <div className="trend-scroll" ref={scrollRef} onMouseLeave={() => setTooltip(null)}>
          <div className="trend-inner" style={{ width: totalWidth }}>
            <div className="trend-date-row">
              {slots.map((_, index) => {
                const label = dateLabel(index);
                if (!label) return null;
                return (
                  <span key={index} className="trend-date-label" style={{ left: index * (BAR_W + BAR_GAP) - 10 }}>
                    {label}
                  </span>
                );
              })}
            </div>

            <div className="trend-bars" style={{ gap: BAR_GAP }}>
              {slots.map((slot, index) => {
                const dateKey = `${slot.date.getFullYear()}-${String(slot.date.getMonth() + 1).padStart(2, '0')}-${String(slot.date.getDate()).padStart(2, '0')}T${String(slot.hour).padStart(2, '0')}`;
                const pm25 = pm25ByHour.get(dateKey) ?? null;
                const ratio = pm25 != null ? pm25Ratio(pm25) : 0;
                const color = pm25 != null ? getPM25Color(pm25) : '#D9D9D9';
                const label = dateLabel(index);
                const isActive = tooltip?.index === index;
                const barW = slot.isNow ? NOW_BAR_W : BAR_W;
                return (
                  <div
                    key={index}
                    className="trend-bar-wrap"
                    style={{
                      width: slot.isNow ? NOW_BAR_W + NOW_GAP_LEFT : BAR_W,
                      paddingLeft: slot.isNow ? NOW_GAP_LEFT : 0,
                    }}
                    onMouseEnter={e => {
                      const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
                      setTooltip({ index, x: rect.left + rect.width / 2, y: rect.top });
                    }}
                  >
                    {label && <span className="trend-day-line" />}
                    <span
                      className={`trend-bar${slot.isNow ? ' trend-bar-now' : ''}`}
                      style={{
                        height: Math.max(pm25 != null ? 4 : 2, ratio * MAX_H),
                        width: barW,
                        backgroundColor: color,
                        opacity: pm25 != null ? 1 : 0.35,
                        borderColor: slot.isNow ? '#93C5FD' : isActive ? 'rgba(255,255,255,0.7)' : 'transparent',
                        filter: isActive ? 'brightness(1.15)' : undefined,
                      }}
                    />
                  </div>
                );
              })}
            </div>

            <div className="trend-hour-row">
              {slots.map((slot, index) => {
                const left = slot.isNow
                  ? nowOffset - 10
                  : index * (BAR_W + BAR_GAP) - 5;
                return (
                  <span
                    key={index}
                    className={`trend-hour${slot.isNow ? ' now' : ''}`}
                    style={{ left }}
                  >
                    {String(slot.hour).padStart(2, '0')}
                  </span>
                );
              })}
            </div>

            <div className="trend-footer">
              <span>過去 24h</span>
              <span className="trend-now-pill" style={{ left: nowOffset }}>NOW</span>
            </div>
          </div>
        </div>
      )}

      {tooltip !== null && activeSlot !== null && (
        <div
          className="trend-tooltip"
          style={{ left: tooltip.x, top: tooltip.y }}
        >
          <span className="trend-tooltip-time">
            {`${String(activeSlot.date.getMonth() + 1).padStart(2, '0')}/${String(activeSlot.date.getDate()).padStart(2, '0')} ${String(activeSlot.hour).padStart(2, '0')}:00`}
            {activeSlot.isNow && <em> NOW</em>}
          </span>
          {activePm25 != null ? (
            <strong style={{ color: getPM25Color(activePm25) }}>
              {activePm25} <small>μg/m³</small>
            </strong>
          ) : (
            <span className="trend-tooltip-nodata">無資料</span>
          )}
        </div>
      )}
    </>
  );
}

function WeatherCard({
  district,
  current,
  forecast,
  past1hrRain,
}: {
  district: string;
  current: CurrentWeatherData;
  forecast: ForecastDay[];
  past1hrRain: string;
}) {
  const CurrentIcon = WEATHER_ICON_MAP[getWeatherIconKey(current.weather)];

  const stats = [
    { Icon: Droplet, val: current.humidity ? `${current.humidity}%` : '—', label: '濕度' },
    { Icon: Wind, val: current.windSpeed ? `${current.windSpeed}m/s` : '—', label: '風速' },
    { Icon: CloudRain, val: past1hrRain ? `${past1hrRain}mm` : '—', label: '近1時雨量' },
  ];

  return (
    
    <div className="weather-card">
      <div className="weather-current-row">
        <div>
          <div className="weather-temp-row">
            <strong className="weather-temp-big">{current.temperature ? `${current.temperature}°` : '—'}</strong>
            <span className="weather-district-badge">
              <MapPin size={10} />
              {district}
            </span>
          </div>
          <p className="weather-desc">{current.weather || '—'}</p>
          <div className="weather-hilo-row">
            <span className="weather-hi">{current.dailyHigh ? `${current.dailyHigh}°` : '—'}</span>
            <span className="weather-sep">/</span>
            <span className="weather-lo">{current.dailyLow ? `${current.dailyLow}°` : '—'}</span>
          </div>
        </div>
        <span className="weather-icon-circle">
          <CurrentIcon size={32} color="#4895EC" />
        </span>
      </div>

      <div className="weather-stats-row">
        {stats.map(({ Icon, val, label }, i) => (
          <React.Fragment key={label}>
            <div className="weather-stat-item">
              <Icon size={13} color="#4895EC" />
              <span className="weather-stat-val">{val}</span>
              <span className="weather-stat-label">{label}</span>
            </div>
            {i < stats.length - 1 && <div className="weather-stat-sep" />}
          </React.Fragment>
        ))}
      </div>

    </div>
  );
}

function DashboardStyles() {
  return (
    <style>{`
      .dashboard-page {
        width: 100%;
        max-width: 100%;
        box-sizing: border-box;
        min-height: 0;
        padding: 28px 40px 32px;
        display: grid;
        grid-template-columns: minmax(380px, 36%) minmax(760px, 1fr);
        gap: 22px;
        overflow-x: hidden;
      }

      .dashboard-map-pane {
        align-self: start;
        position: relative;
        min-width: 0;
        padding: 58px 18px 24px 0;
        display: flex;
        flex-direction: column;
        align-items: stretch;
      }

      .dashboard-map-wrap {
        width: 100%;
        max-width: 540px;
        aspect-ratio: 1182 / 1330;
        overflow: visible;
        position: relative;
      }

      .map-bottom-row {
        position: absolute;
        bottom: 0;
        left: 0;
        display: flex;
        flex-direction: column;
        align-items: flex-start;
        gap: 10px;
        padding-bottom: 0;
      }

      .map-weather-mini {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 8px 14px;
        background: rgba(255,255,255,0.90);
        border: 1px solid rgba(72,149,236,0.18);
        border-radius: 999px;
        box-shadow: 0 2px 10px rgba(72,149,236,0.08);
        flex-shrink: 0;
      }

      .map-weather-mini-icon {
        display: flex;
        align-items: center;
        justify-content: center;
        width: 28px;
        height: 28px;
        border-radius: 8px;
        background: rgba(72,149,236,0.10);
        flex-shrink: 0;
      }

      .map-weather-mini-temp {
        font-size: 22px;
        font-weight: 700;
        color: #0F1D3A;
        line-height: 1;
        letter-spacing: -0.5px;
      }

      .map-weather-mini-hilo {
        display: flex;
        align-items: baseline;
        gap: 3px;
        font-size: 12px;
        font-weight: 600;
      }

      .map-weather-mini-hi { color: #e05c2a; }
      .map-weather-mini-sep { color: #ccc; }
      .map-weather-mini-lo { color: #93C5FD; }

      .dashboard-map-action {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        border: 1px solid #4895EC;
        border-radius: 999px;
        padding: 10px 18px;
        background: #EBF3FE;
        color: #4895EC;
        font-size: 15px;
        font-weight: 800;
        white-space: nowrap;
        flex-shrink: 0;
      }

      .dashboard-panel {
        height: auto;
        min-height: 0;
        min-width: 0;
        max-width: 100%;
        overflow: hidden;
        align-self: start;    
        margin-top: 14px;
        background: rgba(255, 255, 255, 0.97);
        border: 1px solid rgba(72, 149, 236, 0.08);
        border-radius: 20px;
        box-shadow: 0 4px 32px rgba(72, 149, 236, 0.08);
        padding: 26px 36px 24px;
        display: flex;
        flex-direction: column;
      }

      .district-heading {
        display: flex;
        align-items: center;
        gap: 10px;
        color: #4895EC;
        font-size: 26px;
        font-weight: 900;
        letter-spacing: 0;
        flex: 0 0 auto;
        line-height: 1;
      }

      .district-heading h1 {
        margin: 0;
        font-size: inherit;
        line-height: 1;
      }

      .district-time {
        margin-left: auto;
        display: flex;
        align-items: center;
        font-size: 15px;
        font-weight: 700;
        color: ${C.primary};
        background: ${C.primaryAlpha};
        border: 1px solid ${C.primaryBorder};
        border-radius: 999px;
        padding: 7px 14px;
        letter-spacing: 0.3px;
        white-space: nowrap;
      }

      .dash-divider {
        height: 1px;
        background: rgba(0, 0, 0, 0.06);
        margin: 14px 0 18px;
        flex: 0 0 auto;
      }

      .weather-card {
        background: transparent;
        padding: 0;
      }
      .weather-temp-row {
        display: flex;
        flex-direction: row;
        align-items: flex-end; 
      }
      .weather-district-badge {
        display: flex;
        align-items: center;
        gap: 4px;
        font-size: 12px;
        font-weight: 600;
        color: ${C.primary};
        background: ${C.primaryAlpha};
        border: 1px solid ${C.primaryBorder};
        border-radius: 10px;
        padding: 4px 10px;
        align-self: flex-end;   
        margin-top: 6px; 
        margin-left: 12px;       
      }
      .weather-current-row {
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-bottom: 16px;
      }
      .weather-temp-big {
        font-size: 48px;
        font-weight: 700;
        color: ${C.text};
        line-height: 1.1;
      }
      .weather-desc {
        font-size: 14px;
        color: ${C.muted};
        margin: 2px 0 4px;
      }
      .weather-hilo-row {
        display: flex;
        align-items: baseline;
        gap: 6px;
        font-size: 13px;
        font-weight: 600;
      }
      .weather-hi { color: #e05c2a; }
      .weather-lo { color: #93C5FD; }
      .weather-sep { color: #bbb; font-size: 12px; }
      .weather-icon-circle {
        width: 64px;
        height: 64px;
        border-radius: 32px;
        background: ${C.primaryAlpha};
        display: flex;
        align-items: center;
        justify-content: center;
      }
      .weather-stats-row {
        display: flex;
        align-items: center;
        justify-content: space-between;
        background: rgba(0,0,0,0.025);
        border-radius: 12px;
        padding: 10px 8px;
      }
      .weather-stat-item {
        flex: 1;
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 3px;
      }
      .weather-stat-val { font-size: 12px; font-weight: 700; color: ${C.text}; }
      .weather-stat-label { font-size: 10px; color: ${C.hint}; }
      .weather-stat-sep { width: 1px; height: 28px; background: rgba(0,0,0,0.07); }

      .dashboard-first-row,
      .dashboard-lower-row {
        display: grid;
        gap: 20px;
        min-width: 0;
      }

      .dashboard-first-row {
        display: flex;
        flex-direction: column;
        gap: 0;
        min-height: 0;
        flex: 0 0 auto;
      }

      /* 桌面：兩欄並排 */
      .first-row-scroll {
        display: grid;
        grid-template-columns: minmax(220px, 1fr) minmax(430px, 2.2fr);
        gap: 45px;
        align-items: stretch;
      }

      .first-row-section {
        display: flex;
        flex-direction: column;
        min-width: 0;
      }

      .first-row-section > .dash-section-label {
        margin-bottom: 30px;
      }

      .first-row-label-right {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        margin-bottom: 10px;
      }

      .first-row-label-right .dash-section-label {
        margin-bottom: 15px;
      }

      .dashboard-lower-row {
        grid-template-columns: minmax(220px, 1fr) minmax(430px, 2.2fr);
        gap: 45px;
        align-items: start;
        margin-top: 30px;
        min-height: 0;
        flex: 0 0 auto;
      }

      .dashboard-side-stack {
        display: flex;
        flex-direction: column;
        gap: 22px;
        height: 100%;
        min-width: 0;
      }

      .dashboard-first-row > *,
      .dashboard-lower-row > * {
        min-width: 0;
      }

      .dash-section-label {
        display: flex;
        align-items: center;
        gap: 9px;
        min-height: 16px;
        margin-bottom: 16px;
        color: ${C.text};
        font-size: 16px;
        font-weight: 800;
      }

      .dash-section-dot {
        width: 3px;
        height: 14px;
        flex-shrink: 0;
        border-radius: 2px;
        background: ${C.primary};
        box-shadow: 0 0 8px ${C.primaryBorder};
      }

      .dash-section-label small {
        color: #aaa;
        font-size: 11px;
        font-weight: 600;
      }

      .aqi-card {
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        flex: 1;
      }
      .aqi-block {
        display: flex;
        flex-direction: column;
        align-items: center;
        padding-top: 0;
      }

      .aqi-gauge {
        position: relative;
        width: ${GAUGE_SIZE}px;
        height: ${GAUGE_SIZE}px;
        display: grid;
        place-items: center;
      }

      .aqi-gauge svg {
        position: absolute;
        inset: 0;
      }

      .aqi-gauge circle {
        transition: stroke 0.18s ease;
      }

      .aqi-gauge-inner {
        position: relative;
        z-index: 1;
        width: ${GAUGE_SIZE - 60}px;
        height: ${GAUGE_SIZE - 60}px;
        border-radius: 50%;
        background: ${C.glass};
        border: 1px solid ${C.glassInner};
        box-shadow: 0 3px 12px ${C.glassShadow};
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
      }

      .aqi-label {
        color: ${C.hint};
        font-family: monospace;
        font-size: 10px;
        letter-spacing: 1.5px;
      }

      .aqi-gauge-inner strong {
        font-size: 40px;
        line-height: 48px;
        font-weight: 800;
      }

      .aqi-pill {
        margin-top: 6px;
        padding: 2px 8px;
        border: 1.2px solid;
        border-radius: 999px;
        font-size: 12px;
        font-weight: 800;
      }

      .aqi-hint {
        margin-top: 10px;
        color: ${C.hint};
        font-size: 11px;
        font-weight: 600;
        text-align: center;
      }

      .aqi-data-source {
        margin-top: 6px;
        color: ${C.primary};
        font-size: 11px;
        font-weight: 700;
        text-align: center;
        background: ${C.primaryAlpha};
        border: 1px solid ${C.primaryBorder};
        border-radius: 999px;
        padding: 3px 10px;
      }

      .pollut-grid {
        display: grid;
        grid-template-columns: repeat(2, 1fr);
        gap: 14px;
        min-width: 0;
      }

      .pollut-grid + .pollut-grid {
        margin-top: 10px;
      }

      .pollut-grid-4col {
        grid-template-columns: repeat(4, 1fr);
        gap: 10px;
      }

      .pollut-cell-sm {
        padding: 10px 10px;
        gap: 6px;
      }

      .pollut-cell-name-sm {
        font-size: 15px !important;
      }

      .pollut-cell-sub-sm {
        font-size: 11px !important;
      }

      .pollut-cell-value-sm span {
        font-size: 22px !important;
      }

      .pollut-cell-value-sm small {
        font-size: 11px !important;
      }


      .pollut-cell {
        background: rgba(255, 255, 255, 0.98);
        border: 1px solid rgba(72, 149, 236, 0.12);
        border-radius: 14px;
        padding: 16px 14px;
        display: flex;
        flex-direction: column;
        gap: 10px;
        min-width: 0;
      }

      .pollut-cell-header {
        display: flex;
        align-items: baseline;
        gap: 8px;
        flex-wrap: wrap;
      }

      .pollut-cell-name {
        font-size: 20px;
        font-weight: 800;
        color: ${C.text};
        line-height: 1;
      }

      .pollut-cell-name sub {
        font-size: 13px;
      }

      .pollut-cell-sub {
        font-size: 13px;
        font-weight: 600;
        color: ${C.muted};
      }

      .pollut-cell-value {
        display: flex;
        align-items: baseline;
        gap: 6px;
        margin-top: -4px;
      }

      .pollut-cell-value span {
        font-size: 32px;
        font-weight: 400;
        line-height: 1;
      }

      .pollut-cell-value small {
        font-size: 14px;
        font-weight: 500;
        color: ${C.hint};
      }

      .pollut-cell-ref {
        font-size: 11px;
        font-weight: 600;
        color: #aaa;
        margin-top: -4px;
      }

      .hbar-wrap {
        width: 100%;
      }

      .hbar-track {
        position: relative;
        width: 100%;
        height: 6px;
        background: rgba(0, 0, 0, 0.08);
        border-radius: 999px;
        overflow: visible;
      }

      .hbar-seg {
        position: absolute;
        top: 0;
        height: 100%;
        transition: opacity 0.8s ease;
      }
        
      .hbar-marker {
        position: absolute;
        top: 50%;
        transform: translate(-50%, -50%);
        width: 2px;
        height: 14px;
        background: rgba(0, 0, 0, 0.3);
        border-radius: 1px;
      }

      .metric-divider,
      .row-divider {
        background: rgba(0, 0, 0, 0.08);
      }
      .advice-card,
      .insight-card {
        display: flex;
        align-items: center;
        gap: 14px;
        border-radius: 12px;
        padding: 16px 18px;
        min-width: 0;
      }

      .advice-icon,
      .insight-icon {
        flex: 0 0 auto;
        display: grid;
        place-items: center;
        width: 36px;
        height: 36px;
        border-radius: 10px;
      }

      .advice-icon {
        border: 1px solid;
      }

      .advice-card p,
      .insight-card p {
        margin: 0;
      }

      .advice-card p {
        color: ${C.muted};
        font-size: 14px;
        line-height: 1.5;
        font-weight: 700;
        min-width: 0;
        overflow-wrap: anywhere;
      }

      .row-divider {
        width: 1px;
        align-self: stretch;
      }

      .insight-card {
        background: ${C.primaryAlpha};
        border: 1px solid ${C.primaryBorder};
      }

      .insight-icon {
        background: rgba(72, 149, 236, 0.16);
        color: ${C.primary};
      }

      .insight-copy {
        flex: 1;
        min-width: 0;
      }

      .insight-copy strong {
        display: block;
        color: ${C.primary};
        font-size: 14px;
        font-weight: 800;
        overflow-wrap: anywhere;
      }

      .insight-copy span {
        display: block;
        margin-top: 6px;
        color: ${C.muted};
        font-size: 12px;
        font-weight: 600;
        overflow-wrap: anywhere;
      }

      .insight-chip {
        flex: 0 0 auto;
        border: 1px solid ${C.primaryBorder};
        border-radius: 999px;
        padding: 5px 11px;
        background: rgba(72, 149, 236, 0.14);
        color: ${C.primary};
        font-size: 13px;
        font-weight: 800;
      }

      .trend-section {
        display: flex;
        flex-direction: column;
        align-self: stretch;
        margin-top: 0;
        min-height: 0;
        min-width: 0;
        max-width: 100%;
      }

      .trend-heading {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 14px;
        min-height: 22px;
      }

      .scroll-hint {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        border: 1px solid ${C.primaryBorder};
        border-radius: 999px;
        padding: 4px 10px;
        background: rgba(72, 149, 236, 0.10);
        color: ${C.primary};
        font-size: 11px;
        font-weight: 800;
      }

      .trend-scroll {
        width: 100%;
        max-width: 100%;
        min-width: 0;
        flex: 0 0 auto;
        height: auto;
        min-height: max-content;
        display: flex;
        align-items: stretch;
        overflow-x: auto;
        overflow-y: visible;
        padding: 0 0 8px 0;
        overscroll-behavior-inline: contain;
        -webkit-overflow-scrolling: touch;
        scrollbar-width: thin;
        scrollbar-color: rgba(72, 149, 236, 0.28) transparent;
      }

      .trend-scroll::-webkit-scrollbar {
        height: 3px;
      }

      .trend-scroll::-webkit-scrollbar-track {
        background: transparent;
      }

      .trend-scroll::-webkit-scrollbar-thumb {
        background: rgba(72, 149, 236, 0.28);
        border-radius: 99px;
      }

      .trend-scroll::-webkit-scrollbar-thumb:hover {
        background: rgba(72, 149, 236, 0.55);
      }

      .trend-inner {
        min-width: max-content;
      }

      .trend-date-row {
        position: relative;
        height: 20px;
        margin-bottom: 0;
      }

      .trend-date-label {
        position: absolute;
        top: 0;
        color: ${C.primary};
        font-size: 11px;
        font-weight: 800;
        white-space: nowrap;
      }

      .trend-bars {
        height: 110px;
        display: flex;
        align-items: flex-end;
      }

      .trend-bar-wrap {
        position: relative;
        height: 110px;
        flex-shrink: 0;
        display: flex;
        align-items: flex-end;
        justify-content: center;
      }

      .trend-day-line {
        position: absolute;
        bottom: 0;
        left: 50%;
        width: 1.5px;
        height: 100px;
        transform: translateX(-50%);
        background: ${C.primary}80;
        z-index: 0;
      }

      .trend-bar {
        position: relative;
        z-index: 1;
        display: block;
        border: 1px solid transparent;
        border-radius: 4px;
        transition: filter 0.1s ease, border-color 0.1s ease;
        cursor: default;
      }

      .trend-tooltip {
        position: fixed;
        z-index: 999;
        transform: translate(-50%, calc(-100% - 10px));
        background: rgba(255, 255, 255, 0.97);
        border: 1px solid rgba(72, 149, 236, 0.22);
        border-radius: 8px;
        padding: 6px 10px;
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 2px;
        pointer-events: none;
        white-space: nowrap;
        box-shadow: 0 4px 16px rgba(72, 149, 236, 0.12);
      }

      .trend-tooltip-time {
        font-size: 10px;
        font-weight: 700;
        color: rgba(93, 115, 137, 0.75);
        letter-spacing: 0.3px;
      }

      .trend-tooltip-time em {
        font-style: normal;
        color: ${C.primary};
        margin-left: 4px;
      }

      .trend-tooltip strong {
        font-size: 15px;
        font-weight: 800;
        line-height: 1.2;
      }

      .trend-tooltip strong small {
        font-size: 10px;
        font-weight: 600;
        opacity: 0.6;
        margin-left: 2px;
        color: ${C.hint};
      }

      .trend-tooltip-nodata {
        font-size: 11px;
        color: ${C.hint};
        font-weight: 600;
      }

      .trend-hour-row {
        position: relative;
        height: 22px;
        margin-top: 6px;
      }

      .trend-hour {
        position: absolute;
        top: 2px;
        width: 20px;
        text-align: center;
        color: rgba(93, 115, 137, 0.6);
        font-size: 9px;
        font-weight: 700;
      }

      .trend-hour.now {
        color: ${C.primary};
        font-size: 9px;
        font-weight: 900;
      }

      .trend-hour.prediction {
        color: rgba(93, 115, 137, 0.4);
        font-style: italic;
      }

      .trend-footer {
        position: relative;
        height: 22px;
        margin-top: 10px;
        display: flex;
        justify-content: space-between;
        color: ${C.hint};
        font-size: 11px;
        font-weight: 800;
      }

      .trend-footer strong {
        position: absolute;
        top: 0;
        color: ${C.primary};
        font-size: 11px;
        font-weight: 900;
      }

      .trend-now-pill {
        position: absolute;
        top: -1px;
        transform: translateX(-50%);
        padding: 2px 7px;
        border-radius: 999px;
        background: ${C.primary};
        color: #fff;
        font-size: 10px;
        font-weight: 900;
        letter-spacing: 0.6px;
        white-space: nowrap;
      }

      @media (max-width: 1280px) {
        .dashboard-page {
          grid-template-columns: 1fr;
          height: auto;
        }

        .dashboard-map-pane {
          min-height: auto;
          height: auto;
          max-height: none;
          padding: 20px 0 16px;
          align-items: center;
        }

        .dashboard-map-wrap {
          max-width: 480px;
        }

        .map-bottom-row {
          max-width: 480px;
        }

        .dashboard-panel {
          min-height: auto;
          height: auto;
          max-height: none;
          margin-top: 0;
        }
      }

      @media (max-width: 820px) {
        .dashboard-page {
          padding: 16px 20px 28px;
          display: flex;
          flex-direction: column;
          align-items: stretch;   
          gap: 20px;
          overflow-x: hidden;
          overflow-x: clip;
        }

        .dashboard-map-pane {
          align-items: center;
          padding: 20px 0 16px;    
          width: 100%;
        }

        .dashboard-map-wrap {
          width: 100%;
          max-width: 360px;
          margin: 0 auto;          
        }

        .map-bottom-row {
          width: 100%;
          max-width: 360px;
          margin: 14px auto 0;
          align-items: flex-start;
        }
        .dashboard-panel {
          padding: 20px 18px;
          width: 100%;
          overflow: hidden;
        }

        /* 820px 以下：AQI 和污染物分兩行堆疊 */
        .dashboard-first-row {
          gap: 20px;
        }


        /* 820px 以下：AQI 和污染物分兩行堆疊 */
        .first-row-scroll {
          display: flex;
          flex-direction: column;
          gap: 24px;
        }

        .first-row-section {
          display: flex;
          flex-direction: column;
        }

        .aqi-card {
          width: 100%;
          align-items: center;
        }

        .pollut-grid {
          width: 100%;
        }

        .pollut-grid-4col {
          grid-template-columns: repeat(4, 1fr);
          gap: 6px;
        }

        .dashboard-lower-row {
          grid-template-columns: 1fr;
        }

        .dashboard-lower-row {
          align-items: start;
        }

        .trend-section {
          width: 100%;
          align-self: stretch;
        }

        .trend-scroll {
          flex: 0 0 auto;
          width: 100%;
          height: 196px;
          align-items: flex-start;
          padding: 4px 0 12px;
        }

        .insight-card {
          align-items: flex-start;
        }

        .row-divider {
          display: none;
        }

        .metric-divider {
          display: none;
        }

        .trend-date-row {
          height: 30px;
        }

        .trend-date-label {
          top: 10px;
        }
      }

      @media (max-width: 480px) {
        .dashboard-page {
          padding: 12px clamp(14px, 4vw, 16px) calc(28px + env(safe-area-inset-bottom));
        }

        .dashboard-map-wrap {
          max-width: 100%;
        }

        .map-bottom-row {
          max-width: 100%;
        }

        .dashboard-panel {
          padding: 18px 14px;
          border-radius: 16px;
        }

        .dashboard-map-action {
          width: min(100%, 300px);
          justify-content: center;
          padding: 10px 14px;
          font-size: 14px;
        }

        .dashboard-first-row {
          gap: 12px;
        }


        .mini-arc {
          width: 120px;
          height: 60px;
        }

        .insight-card {
          flex-wrap: wrap;
          margin-bottom: 10px;
        }

        .insight-chip {
          margin-left: 48px;
        }

        .aqi-block {
          padding-top: 0;
        }

        .dashboard-lower-row {
          gap: 16px;
        }

        .dashboard-side-stack {
          gap: 14px;
        }

        .trend-date-row {
          height: 30px;
        }

        .trend-date-label {
          top: 10px;
        }

        .trend-bars,
        .trend-bar-wrap {
          height: 80px;
        }

        .trend-day-line {
          height: 76px;
        .trend-heading {
          height: auto;
          min-height: 22px;
        }

        .trend-scroll {
          margin-right: -2px;
        }
      }

      @media (max-height: 760px) and (min-width: 1281px) {
        .dashboard-page {
          overflow: auto;
          padding-top: 8px;
          padding-bottom: 14px;
        }

        .dashboard-map-pane {
          padding-top: 34px;
          padding-bottom: 24px;
        }

        .dashboard-panel {
          margin-top: 12px;
          padding: 14px 24px 12px;
        }

        .dash-divider {
          margin: 9px 0 11px;
        }

        .dashboard-first-row {
          gap: 16px;
        }

        .dashboard-lower-row {
          gap: 16px;
          margin-top: 12px;
        }

        .dash-section-label {
          margin-bottom: 8px;
        }



        .advice-card,
        .insight-card {
          padding: 10px 13px;
        }

        .trend-date-row {
          height: 22px;
        }

        .trend-bars,
        .trend-bar-wrap {
          height: 85px;
        }

        .trend-day-line {
          height: 80px;
        }

        .trend-footer {
          margin-top: 5px;
        }
      }
    `}</style>
  );
}

function useCurrentTime() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 60_000);
    return () => clearInterval(timer);
  }, []);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${now.getFullYear()}/${pad(now.getMonth() + 1)}/${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}`;
}

export default function DashboardPage() {
  const [district, setDistrict] = useState('中壢區');
  const currentTime = useCurrentTime();
  const [allStations, setAllStations] = useState<MoeStationData[]>([]);
  const [moeLoading, setMoeLoading] = useState(true);
  const [tydepAirCards, setTydepAirCards] = useState<TydepAirCard[]>([]);
  const [tydepLatestAt, setTydepLatestAt] = useState<string | null>(null);
  const [currentWeather, setCurrentWeather] = useState<CurrentWeatherData | null>(null);
  const [forecast, setForecast] = useState<ForecastDay[] | null>(null);
  const [past1hrRain, setPast1hrRain] = useState<string | null>(null);
  const [weatherLoading, setWeatherLoading] = useState(true);
  const [weatherError, setWeatherError] = useState(false);

  useEffect(() => {
    if (!navigator.geolocation) return; // 不支援定位，維持預設中壢區

    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const nearest = findNearestDistrict(pos.coords.latitude, pos.coords.longitude);
        setDistrict(nearest);
      },
      () => undefined, // 定位失敗，維持預設中壢區
      { enableHighAccuracy: false, timeout: 5000, maximumAge: 300000 },
    );
  }, []); // 移除 user 依賴，不讀取用戶設定

  useEffect(() => {
    fetchMoeStations()
      .then((data) => {
        console.log('[MOE] stations 數量:', data.length, data);
        setAllStations(data);
      })
      .catch(console.error)
      .finally(() => setMoeLoading(false));
  }, []);

  useEffect(() => {
    fetchTydepLatest()
      .then((data) => {
        setTydepAirCards(data.airData ?? []);
        // 只有超過 2 小時未更新才記錄，提示用（正常時不顯示）
        const latest = data.latestAt
          ? new Date(`${data.latestAt.replace(' ', 'T')}:00+08:00`).getTime()
          : NaN;
        setTydepLatestAt(!isNaN(latest) && Date.now() - latest > 2 * 3600_000 ? data.latestAt ?? null : null);
      })
      .catch(() => setTydepAirCards([]));
  }, []);

  useEffect(() => {
    setWeatherLoading(true);
    setWeatherError(false);
    fetch(`${API_BASE}/cwa?district=${encodeURIComponent(district)}`)
      .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then(({ data: { current, forecast, past1hrRain }, isFallback }) => {
        if (isFallback) return;   // 假資料不顯示，維持 null → 顯示「此區無提供監測資料」
        setCurrentWeather(current);
        setForecast(forecast);
        setPast1hrRain(past1hrRain);
      })
      .catch(() => setWeatherError(true))
      .finally(() => setWeatherLoading(false));
  }, [district]);

  const remoteMetrics = useMemo(() => {
    // 1. 優先用環境部 EPA 測站（有官方 AQI）
    const epaSitename = Object.entries(EPA_STATION_TO_DISTRICT)
      .find(([, d]) => d === district)?.[0];
    if (epaSitename) {
      const station = allStations.find((s) => s.sitename === epaSitename);
      if (station) {
        // datacreationdate 格式：'YYYY-MM-DD HH:mm:ss' 或 'YYYY/MM/DD HH:mm:ss'
        let dataTime: string | null = null;
        if (station.datacreationdate) {
          const d = new Date(station.datacreationdate.replace(' ', 'T').replace(/\//g, '-') + '+08:00');
          if (!isNaN(d.getTime())) {
            const pad = (n: number) => String(n).padStart(2, '0');
            dataTime = `${pad(d.getMonth() + 1)}/${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
          }
        }
        return {
          district,
          source: 'epa' as const,
          dataTime,
          aqi:  station.aqi,
          pm25: station.pm25,
          pm10: station.pm10,
          o3:   station.o3,
          no2:  station.no2,
          so2:  station.so2,
          co:   station.co,
        };
      }
    }

    // 2. Fallback：TYDEP 測站（龜山區→華亞、蘆竹區→新興國小；AQI 由後端推算）
    const tydepSitename = Object.entries(TYDEP_STATION_TO_DISTRICT)
      .find(([, d]) => d === district)?.[0];
    if (tydepSitename) {
      const card = tydepAirCards.find((c) => c.station === tydepSitename);
      if (card) {
        return {
          district,
          source: 'tydep' as const,
          dataTime: card.time,
          aqi:  card.aqi,
          pm25: card.pm25,
          pm10: card.pm10,
          o3:   card.o3,
          no2:  card.no2,
          so2:  card.so2,
          co:   card.co,
        };
      }
    }

    return null;
  }, [district, allStations, tydepAirCards]);

  const live = remoteMetrics?.district === district ? remoteMetrics : null;
  const aqi  = live?.aqi  ?? null;
  const pm25 = live?.pm25 ?? null;
  const o3   = live?.o3   ?? null;
  const no2  = live?.no2  ?? null;
  const so2  = live?.so2  ?? null;
  const co   = live?.co   ?? null;
  const pm10 = live?.pm10 ?? null;
  const liveSource = live?.source ?? null;    // 'epa' | 'tydep' | null
  const liveDataTime = live?.dataTime ?? null; // 資料時間（僅 TYDEP fallback 時非 null）
  const activity = aqi !== null ? getActivityInfo(aqi) : null;
  const ActivityIcon = activity?.icon ?? null;

  const weatherOverlay: WeatherOverlay | null = currentWeather
    ? {
        temperature: currentWeather.temperature != null ? Number(currentWeather.temperature) : null,
        dailyHigh: currentWeather.dailyHigh != null ? Number(currentWeather.dailyHigh) : null,
        dailyLow: currentWeather.dailyLow != null ? Number(currentWeather.dailyLow) : null,
        weatherIcon: (() => {
          const Icon = WEATHER_ICON_MAP[getWeatherIconKey(currentWeather.weather)];
          return <Icon size={24} color="#4895EC" />;
        })(),
      }
    : null;

  return (
    <>
      <DashboardStyles />
      <main className="dashboard-page">
        <section className="dashboard-map-pane" aria-label="桃園行政區地圖">
          <div className="dashboard-map-wrap">
            <TaoyuanSVGMap selectedDistrict={district} onSelectDistrict={setDistrict} weather={weatherOverlay} />
          <div className="map-bottom-row">
            {!weatherOverlay && weatherLoading && (
              <div className="map-weather-mini">
                <LoadingSpinner size={14} label="天氣載入中" />
              </div>
            )}
            {weatherOverlay && (
              <div className="map-weather-mini">
                <div className="map-weather-mini-icon">{weatherOverlay.weatherIcon}</div>
                <span className="map-weather-mini-temp">
                  {weatherOverlay.temperature != null ? `${weatherOverlay.temperature}°` : '—'}
                </span>
                <div className="map-weather-mini-hilo">
                  <span className="map-weather-mini-hi">{weatherOverlay.dailyHigh != null ? `${weatherOverlay.dailyHigh}°` : '—'}</span>
                  <span className="map-weather-mini-sep">/</span>
                  <span className="map-weather-mini-lo">{weatherOverlay.dailyLow != null ? `${weatherOverlay.dailyLow}°` : '—'}</span>
                </div>
              </div>
            )}
            <button className="dashboard-map-action" type="button">
              點選查看區域詳情
              <MapPin size={15} />
              {district}
            </button>
          </div>
          </div>
        </section>

        <section className="dashboard-panel" aria-label={`${district} 空氣品質儀表板`}>
          <header className="district-heading">
            <MapPin size={31} strokeWidth={2.3} />
            <h1>{district}</h1>
            <span className="district-time">{currentTime}</span>
          </header>

          <div className="dash-divider" />

          <div className="dashboard-first-row">
            {/* scroll wrapper — desktop: transparent, mobile: horizontal scroll */}
            {/* scroll wrapper */}
            <div className="first-row-scroll">
              {/* AQI section */}
              <div className="first-row-section">
                <SecLabel title="AQI 空氣品質指標" />
                <div className="aqi-card">
                  {aqi !== null ? (
                    <div className="aqi-block">
                      <AQIGauge key={`aqi-${district}-${aqi}`} aqi={aqi} animationKey={`${district}-${aqi}`} />
                      <span className="aqi-hint">數值越低，空氣品質越好</span>
                      {liveSource === 'epa' && (
                        <span className="aqi-data-source">
                          環境部測站
                          {liveDataTime && <> · {liveDataTime}</>}
                        </span>
                      )}
                      {liveSource === 'tydep' && (
                        <span className="aqi-data-source">
                          桃園市環保局測站
                          {liveDataTime && <> · 資料時間：{liveDataTime}</>}
                        </span>
                      )}
                    </div>
                  ) : (
                    <div className="aqi-block" style={{ color: '#7A9AC0', fontSize: 14, fontWeight: 600, padding: '24px 0', textAlign: 'center' }}>
                      {moeLoading ? <LoadingSpinner size={22} label="載入中…" /> : '此區無提供監測資料'}
                    </div>
                  )}
                </div>
              </div>

              {/* 污染物 section */}
              <div className="first-row-section pollut-trend-section">
                <div className="first-row-label-right">
                  <SecLabel title="污染物詳情" sub="（每小時）" />
                </div>
                <div className="pollut-grid">
                  <div className="pollut-cell">
                    <div className="pollut-cell-header">
                      <span className="pollut-cell-name">PM<sub>2.5</sub></span>
                      <span className="pollut-cell-sub">細懸浮微粒</span>
                    </div>
                    {pm25 !== null ? (
                      <>
                        <div className="pollut-cell-value">
                          <span style={{ color: getPM25Color(pm25) }}>{pm25}</span>
                          <small>μg/m³</small>
                        </div>
                        <HBar
                          key={`pm25-${district}-${pm25}`}
                          max={PM25_HBAR_MAX} markerVal={12.4}
                          segments={PM25_HBAR_SEGMENTS}
                          activeLevel={getPollutantLevelIndex('PM2.5', pm25)}
                          animationKey={`${district}-pm25-${pm25}`}
                        />
                        <span className="pollut-cell-ref">參考值 12.4 μg/m³，24小時平均值</span>
                      </>
                    ) : (
                      <span style={{ color: '#7A9AC0', fontSize: 14, fontWeight: 600 }}>—</span>
                    )}
                  </div>
                  <div className="pollut-cell">
                    <div className="pollut-cell-header">
                      <span className="pollut-cell-name">O<sub>3</sub></span>
                      <span className="pollut-cell-sub">臭氧</span>
                    </div>
                    {o3 !== null ? (
                      <>
                        <div className="pollut-cell-value">
                          <span style={{ color: getO3Color(o3) }}>{o3}</span>
                          <small>ppb</small>
                        </div>
                        <HBar
                          key={`o3-${district}-${o3}`}
                          max={O3_HBAR_MAX} markerVal={54}
                          segments={O3_HBAR_SEGMENTS}
                          activeLevel={getPollutantLevelIndex('O3_8h', o3, 1000)}
                          animationKey={`${district}-o3-${o3}`}
                        />
                        <span className="pollut-cell-ref">參考值 54 ppb，8小時平均值</span>
                      </>
                    ) : (
                      <span style={{ color: '#7A9AC0', fontSize: 14, fontWeight: 600 }}>—</span>
                    )}
                  </div>
                </div>
                <div className="pollut-grid pollut-grid-4col">
                  <div className="pollut-cell pollut-cell-sm">
                    <div className="pollut-cell-header">
                      <span className="pollut-cell-name pollut-cell-name-sm">NO<sub>2</sub></span>
                      <span className="pollut-cell-sub pollut-cell-sub-sm">二氧化氮</span>
                    </div>
                    <div className="pollut-cell-value pollut-cell-value-sm">
                      {no2 !== null ? (
                        <><span style={{ color: C.primary }}>{no2}</span><small>ppb</small></>
                      ) : (
                        <span style={{ color: '#7A9AC0', fontSize: 13, fontWeight: 600 }}>—</span>
                      )}
                    </div>
                  </div>
                  <div className="pollut-cell pollut-cell-sm">
                    <div className="pollut-cell-header">
                      <span className="pollut-cell-name pollut-cell-name-sm">SO<sub>2</sub></span>
                      <span className="pollut-cell-sub pollut-cell-sub-sm">二氧化硫</span>
                    </div>
                    <div className="pollut-cell-value pollut-cell-value-sm">
                      {so2 !== null ? (
                        <><span style={{ color: C.primary }}>{so2}</span><small>ppb</small></>
                      ) : (
                        <span style={{ color: '#7A9AC0', fontSize: 13, fontWeight: 600 }}>—</span>
                      )}
                    </div>
                  </div>
                  <div className="pollut-cell pollut-cell-sm">
                    <div className="pollut-cell-header">
                      <span className="pollut-cell-name pollut-cell-name-sm">CO</span>
                      <span className="pollut-cell-sub pollut-cell-sub-sm">一氧化碳</span>
                    </div>
                    <div className="pollut-cell-value pollut-cell-value-sm">
                      {co !== null ? (
                        <><span style={{ color: C.primary }}>{co.toFixed(2)}</span><small>ppm</small></>
                      ) : (
                        <span style={{ color: '#7A9AC0', fontSize: 13, fontWeight: 600 }}>—</span>
                      )}
                    </div>
                  </div>
                  <div className="pollut-cell pollut-cell-sm">
                    <div className="pollut-cell-header">
                      <span className="pollut-cell-name pollut-cell-name-sm">PM<sub>10</sub></span>
                      <span className="pollut-cell-sub pollut-cell-sub-sm">懸浮微粒</span>
                    </div>
                    <div className="pollut-cell-value pollut-cell-value-sm">
                      {pm10 !== null ? (
                        <><span style={{ color: C.primary }}>{pm10}</span><small>μg/m³</small></>
                      ) : (
                        <span style={{ color: '#7A9AC0', fontSize: 13, fontWeight: 600 }}>—</span>
                      )}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div className="dashboard-lower-row">
            <div>
              <SecLabel title="活動建議" />
              {activity && ActivityIcon ? (
                <div className="advice-card" style={{ backgroundColor: `${activity.color}18`, border: `1px solid ${activity.color}55` }}>
                  <span className="advice-icon" style={{ backgroundColor: `${activity.color}28`, borderColor: `${activity.color}88` }}>
                    <ActivityIcon size={18} color={activity.color} />
                  </span>
                  <p>{activity.advice}</p>
                </div>
              ) : (
                <div className="advice-card" style={{ backgroundColor: 'rgba(0,0,0,0.03)', border: '1px solid rgba(0,0,0,0.08)' }}>
                  <p style={{ color: '#7A9AC0' }}>
                    {moeLoading ? '載入中…' : '此區無提供監測資料'}
                  </p>
                </div>
              )}
            </div>

            <section className="trend-section">
              <TrendBars district={district} />
            </section>
          </div>

        </section>

        
      </main>
    </>
  );
}
