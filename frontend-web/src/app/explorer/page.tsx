'use client';

import React, { useState, useCallback, useEffect, useMemo } from 'react';
import {
  Activity, ChevronDown, ChevronUp, ChevronsUpDown,
  Cloud, Database, Droplets,
  Download, Search, Shield, Thermometer, Wind, X,
} from 'lucide-react';
import type { MoeStationData } from '@shared/api/moe';
import type { CwaWeatherBundle } from '@shared/api/cwa';
import { AQI_LEVELS, POLLUTANT_BREAKPOINTS } from '@shared/constants/airHealth';
import { AuthGuard } from '@/components/auth/AuthGuard';
import { API_BASE } from '@/lib/apiBase';
import { LoadingSpinner } from '@/components/common/LoadingSpinner';
import StationTimeseriesModal, { type TimeseriesTarget } from '@/components/explorer/StationTimeseriesModal';

/* ─── Design tokens ─────────────────────────────────────────── */
const C = {
  primary:       '#4895EC',
  primaryAlpha:  'rgba(72,149,236,0.12)',
  primaryBorder: 'rgba(72,149,236,0.30)',
  glass:         'rgba(255,255,255,0.60)',
  glassBorder:   'rgba(255,255,255,0.80)',
  glassShadow:   '0 4px 16px rgba(30,58,95,0.10)',
  text:          '#0F1D3A',
  muted:         '#4A6080',
  hint:          '#7A9AC0',
  amber:         '#D97706',
  amberAlpha:    'rgba(217,119,6,0.12)',
  amberBorder:   'rgba(217,119,6,0.28)',
  tableBg:       'rgba(255,255,255,0.94)',
  tableHead:     'rgba(72,149,236,0.08)',
  tableRowHover: 'rgba(72,149,236,0.05)',
  tableRowAlt:   'rgba(30,58,95,0.025)',
  tableBorder:   'rgba(30,58,95,0.08)',
};

/* ─── AQI_LEVELS 快速查表 ────────────────────────────────────── */
// AQI_LEVELS 索引 0-5 對應 id 1-6（良好→危害）
// hex 直接使用 airHealth.ts 的標準色碼
function levelByAqi(aqi: number) {
  return AQI_LEVELS.find(l => aqi >= l.min && aqi <= l.max) ?? AQI_LEVELS[AQI_LEVELS.length - 1];
}

function aqiColor(aqi: number): string {
  return levelByAqi(aqi).hex;
}

function aqiLabel(aqi: number): string {
  return levelByAqi(aqi).label;
}

/** 依 POLLUTANT_BREAKPOINTS 對照 PM2.5 濃度回傳對應 AQI 等級色碼 */
function pm25Color(v: number | null): string {
  if (v === null) return C.hint;
  const bp = POLLUTANT_BREAKPOINTS['PM2.5'];
  const idx = bp.findIndex(range => range !== null && v >= range[0] && v <= range[1]);
  const level = idx >= 0 ? AQI_LEVELS[idx] : AQI_LEVELS[AQI_LEVELS.length - 1];
  return level.hex;
}

/**
 * 通用污染物著色：依 POLLUTANT_BREAKPOINTS 查表。
 * key 對應 airHealth.ts 的 Pollutant type。
 * O₃ 只用 O3_8h 區間（後端回傳的是 ppb 小時值，先換算 ppm 再比對）。
 * CO 後端單位 ppm，對應 CO_8h。
 * SO₂ / NO₂ 後端單位 ppb，對應 SO2_1h / NO2_1h。
 */
function pollutantColor(key: 'PM10' | 'O3' | 'NO2' | 'SO2' | 'CO', v: number | null): string {
  if (v === null) return C.hint;

  type BpKey = keyof typeof POLLUTANT_BREAKPOINTS;
  const bpKeyMap: Record<typeof key, BpKey> = {
    PM10: 'PM10',
    O3:   'O3_8h',   // 後端 ppb → 轉成 ppm 比對
    NO2:  'NO2_1h',  // ppb
    SO2:  'SO2_1h',  // ppb
    CO:   'CO_8h',   // ppm
  };

  // O₃ 後端單位是 ppb，POLLUTANT_BREAKPOINTS 用 ppm
  const comparableValue = key === 'O3' ? v / 1000 : v;

  const bp = POLLUTANT_BREAKPOINTS[bpKeyMap[key]];
  const idx = bp.findIndex(range => range !== null && comparableValue >= range[0] && comparableValue <= range[1]);
  const level = idx >= 0 ? AQI_LEVELS[idx] : AQI_LEVELS[AQI_LEVELS.length - 1];
  return level.hex;
}
/** 溫度：低溫藍、正常綠、高溫橘/紅（非 AQI，保留獨立判斷） */
function tempColor(v: number | null): string {
  if (v === null) return C.hint;
  if (v < 10)  return C.primary;   // 寒冷偏藍
  if (v > 38)  return AQI_LEVELS[3].hex;  // 危險高溫 → AQI 紅
  if (v > 36)  return AQI_LEVELS[2].hex;  // 高溫警示 → AQI 橘
  return AQI_LEVELS[0].hex;               // 正常 → AQI 綠
}

/** 風速依蒲福風級對應 AQI 顏色層級（≤5級綠、6-8橘、9+紅） */
function windColor(v: number | null): string {
  if (v === null) return C.hint;
  if (v <= 10.7) return AQI_LEVELS[0].hex;  // 0-5 級 → 綠
  if (v <= 17.1) return AQI_LEVELS[2].hex;  // 6-8 級 → 橘
  return AQI_LEVELS[3].hex;                 // 9+ 級 → 紅
}

/** 雨量分級對應 AQI 顏色層級 */
function rainColor(v: number | null): string {
  if (v === null) return C.hint;
  if (v === 0)  return AQI_LEVELS[0].hex;  // 無雨 → 綠
  if (v <= 10)  return AQI_LEVELS[1].hex;  // 有雨 → 黃
  if (v <= 40)  return AQI_LEVELS[2].hex;  // 大雨 → 橘
  return AQI_LEVELS[5].hex;               // 豪雨 → 褐紅
}

/* ─── Data models ────────────────────────────────────────────── */
interface AirRow {
  id: string;
  stationName: string;
  stationUrl?: string;
  source: string;
  region: string;
  time: string;
  aqi: number | null;
  pm25: number | null;
  pm10: number | null;
  o3: number | null;
  no2: number | null;
  so2: number | null;
  co: number | null;
  co2: number | null;
}

interface WeatherRow {
  id: string;
  stationName: string;
  stationId?: string;
  stationUrl?: string;
  source: string;
  region: string;
  time: string;
  temperature: number | null;
  weather: string;
  windSpeed: number | null;
  past1hrRain: number | null;
  humidity: number | null;
}

/* ─── API response shapes ────────────────────────────────────── */
interface MoeApiResponse  { data: MoeStationData[]; isFallback: boolean; }
interface CwaApiResponse  { data: CwaWeatherBundle; isFallback: boolean; }
interface CwaAllApiResponse { data: Record<string, CwaApiResponse>; isFallback: boolean; cachedAt?: string; dataTime?: string; }

interface NaqoCard {
  id: string; station: string; region: string; source: string;
  time: string; parameter: string; value: number; unit: string; aqi: number;
}
interface NaqoApiResponse { data: NaqoCard[]; count: number; error?: string; latestAt?: string | null; }

interface TydepAirCard {
  id: string; station: string; region: string; source: string;
  time: string;
  pm25: number | null; pm10: number | null; o3: number | null;
  no2: number | null; so2: number | null; co: number | null;
}
interface TydepWeatherCard {
  id: string; stationId: string; station: string; region: string; source: string;
  time: string;
  temperature: number | null; windSpeed: number | null;
  windAngle: number | null; humidity: number | null; weather: string;
}
interface TydepLatestResponse { 
  airData: TydepAirCard[]; 
  weatherData: TydepWeatherCard[];
  airCount: number;
  weatherCount: number;
  latestAt?: string | null; 
}

/* ─── CWA station-id → detail URL ───────────────────────────── */
const CWA_STATION_ID_MAP: Record<string, string> = {
  新屋區: '467050', 楊梅區: 'C0C660', 復興區: 'C0C460', 觀音區: 'C0C740',
  大園區: 'C0C720', 大溪區: 'C0C630', 中壢區: 'C0C700', 龜山區: 'C0C680',
  龍潭區: 'C0C670', 平鎮區: 'C0C650', 蘆竹區: 'C0C620', 八德區: 'C0C490',
};
const MOE_STATION_URL_MAP: Record<string, string> = {
  中壢: 'https://airtw.moenv.gov.tw/CHT/Query/Monthly.aspx?AreaId=05&SiteId=43',
  桃園: 'https://airtw.moenv.gov.tw/CHT/Query/Monthly.aspx?AreaId=05&SiteId=42',
  大園: 'https://airtw.moenv.gov.tw/CHT/Query/Monthly.aspx?AreaId=05&SiteId=44',
  觀音: 'https://airtw.moenv.gov.tw/CHT/Query/Monthly.aspx?AreaId=05&SiteId=45',
  平鎮: 'https://airtw.moenv.gov.tw/CHT/Query/Monthly.aspx?AreaId=05&SiteId=46',
  龍潭: 'https://airtw.moenv.gov.tw/CHT/Query/Monthly.aspx?AreaId=05&SiteId=47',
};

/* ─── Builders ───────────────────────────────────────────────── */
const MOE_REGION_MAP: Record<string, string> = {
  桃園: '桃園區', 中壢: '中壢區', 平鎮: '平鎮區',
  龍潭: '龍潭區', 大園: '大園區', 觀音: '觀音區',
};

const TIME_FMT = new Intl.DateTimeFormat('zh-TW', {
  timeZone: 'Asia/Taipei', month: 'numeric', day: 'numeric',
  hour: '2-digit', minute: '2-digit', hour12: false,
});

/** 'YYYY-MM-DD HH:mm:ss' 或 'YYYY/MM/DD HH:mm:ss' 或 ISO 字串 → 格式化時間；超過 30 天顯示年份，否則只顯示月日時分 */
function formatObsTime(raw: string | null | undefined, fallback = '—'): string {
  if (!raw) return fallback;
  
  // 處理多種格式：YYYY/MM/DD 或 YYYY-MM-DD
  let dateStr = raw;
  if (raw.includes('/')) {
    // 將 2026/12/08 13:00:00 轉換成 2026-12-08T13:00:00+08:00
    dateStr = raw.replace(/\//g, '-').replace(' ', 'T') + '+08:00';
  } else if (!raw.includes('T')) {
    // 將 2026-12-08 13:00:00 轉換成 2026-12-08T13:00:00+08:00
    dateStr = raw.replace(' ', 'T') + '+08:00';
  }
  
  const d = new Date(dateStr);
  if (isNaN(d.getTime())) return raw;
  
  // 計算時間差（天數）
  const now = new Date();
  const diffDays = Math.abs(Math.floor((now.getTime() - d.getTime()) / (1000 * 60 * 60 * 24)));
  
  // 超過 30 天顯示年份，否則只顯示月日時分
  if (diffDays > 30) {
    return new Intl.DateTimeFormat('zh-TW', {
      timeZone: 'Asia/Taipei', year: 'numeric', month: 'numeric', day: 'numeric',
      hour: '2-digit', minute: '2-digit', hour12: false,
    }).format(d).replace(/\//g, '/'); // 2026/12/8 14:00
  } else {
    return TIME_FMT.format(d);
  }
}

function buildAirRowsFromMoe(stations: MoeStationData[]): AirRow[] {
  // 後端已依 sitename 去重；這裡不再用 MOE_REGION_MAP 過濾，避免新測站被丟掉
  return stations.map(s => ({
    id: `moe-${s.sitename}`,
    stationName: `${s.sitename}`,
    stationUrl: MOE_STATION_URL_MAP[s.sitename],
    source: '環境部',
    region: MOE_REGION_MAP[s.sitename] ?? `${s.sitename}區`,
    time: formatObsTime(s.datacreationdate, '最新資料'),
    aqi:  s.aqi  || null,
    pm25: s.pm25 || null,
    pm10: s.pm10 || null,
    o3:   s.o3   || null,
    no2:  s.no2  || null,
    so2:  s.so2  || null,
    co:   s.co   || null,
    co2:  null,
  }));
}

function buildAirRowsFromNaqo(cards: NaqoCard[]): AirRow[] {
  // group by station, collapse parameter columns into one row
  const map = new Map<string, AirRow>();
  for (const card of cards) {
    const key = card.station;
    if (!map.has(key)) {
      map.set(key, {
        id: `naqo-${key}`,
        stationName: card.station,
        source: '中大空品站',
        region: card.region ?? '中壢區',
        time: card.time,
        aqi: null, pm25: null, pm10: null,
        o3: null, no2: null, so2: null, co: null, co2: null,
      });
    }
    const row = map.get(key)!;
    const p = card.parameter;
    const v = card.value;
    if (p === 'PM2.5') row.pm25 = v;
    else if (p === 'PM10') row.pm10 = v;
    else if (p === 'O3')   row.o3  = v;
    else if (p === 'NO2')  row.no2 = v;
    else if (p === 'SO2')  row.so2 = v;
    else if (p === 'CO')   row.co  = v;
    else if (p === 'CO2')  row.co2 = v;
  }
  return Array.from(map.values());
}


function buildAirRowsFromTydep(cards: TydepAirCard[]): AirRow[] {
  return cards.map(card => ({
    id: card.id,
    stationName: card.station,
    source: '桃園市環保局',
    region: card.region,
    time: card.time,
    aqi: null,
    pm25: card.pm25,
    pm10: card.pm10,
    o3: card.o3,
    no2: card.no2,
    so2: card.so2,
    co: card.co,
    co2: null,
  }));
}

function buildWeatherRowsFromTydep(cards: TydepWeatherCard[]): WeatherRow[] {
  return cards.map(card => ({
    id: card.id,
    stationName: card.station,
    stationId: card.stationId,
    source: '桃園市環保局',
    region: card.region,
    time: card.time,
    temperature: card.temperature,
    weather: card.weather || '—',
    windSpeed: card.windSpeed,
    past1hrRain: null,  // TYDEP 沒有雨量資料
    humidity: card.humidity,
  }));
}
function buildWeatherRowsFromCwa(
  cwaMap: Map<string, { bundle: CwaWeatherBundle & { isFallback?: boolean }; region: string }>
): WeatherRow[] {
  const rows: WeatherRow[] = [];
  cwaMap.forEach(({ bundle, region }) => {
    if (bundle.isFallback) return;
    const stationId = bundle.current.stationId;
    const stationUrl = stationId
      ? `https://www.cwa.gov.tw/V8/C/W/OBS_Station.html?ID=${stationId}`
      : undefined;
    rows.push({
      id: `cwa-${region}`,
      stationName: bundle.current.stationName ?? region,
      stationId,
      stationUrl,
      source: '氣象署',
      region,
      time: formatObsTime(bundle.current.obsTime, '目前觀測'),
      temperature: parseFloat(bundle.current.temperature) || null,
      weather: bundle.current.weather,
      windSpeed: parseFloat(bundle.current.windSpeed) || null,
      past1hrRain: parseFloat(bundle.past1hrRain) || 0,
      humidity: parseFloat(bundle.current.humidity) || null,
    });
  });
  return rows;
}


/* ─── Sorting ────────────────────────────────────────────────── */
type SortDir = 'asc' | 'desc' | null;

function SortIcon({ dir }: { dir: SortDir }) {
  if (dir === 'asc')  return <ChevronUp   size={13} strokeWidth={2.5} style={{ flexShrink: 0 }} />;
  if (dir === 'desc') return <ChevronDown size={13} strokeWidth={2.5} style={{ flexShrink: 0 }} />;
  return <ChevronsUpDown size={13} strokeWidth={2} style={{ flexShrink: 0, opacity: 0.35 }} />;
}

function useSortState<K extends string>(defaultKey: K) {
  const [sortKey, setSortKey]   = useState<K>(defaultKey);
  const [sortDir, setSortDir]   = useState<SortDir>(null);

  const toggle = useCallback((key: K) => {
    setSortKey(prev => {
      if (prev !== key) { setSortDir('asc'); return key; }
      setSortDir(d => d === 'asc' ? 'desc' : d === 'desc' ? null : 'asc');
      return key;
    });
  }, []);

  return { sortKey, sortDir, toggle };
}

function sortRows<T>(rows: T[], key: keyof T, dir: SortDir): T[] {
  if (!dir) return rows;
  return [...rows].sort((a, b) => {
    const av = a[key], bv = b[key];
    if (av === null || av === undefined) return 1;
    if (bv === null || bv === undefined) return -1;
    if (av < bv) return dir === 'asc' ? -1 : 1;
    if (av > bv) return dir === 'asc' ? 1 : -1;
    return 0;
  });
}

/* ─── Cell helpers ───────────────────────────────────────────── */
function NumCell({ value, color, unit }: { value: number | null; color?: string; unit?: string }) {
  if (value === null || value === undefined) {
    return <span style={{ color: C.hint }}>—</span>;
  }
  return (
    <span style={{ color: color ?? C.text, fontWeight: 600 }}>
      {value}
      {unit && <span style={{ fontSize: 11, color: C.hint, marginLeft: 2 }}>{unit}</span>}
    </span>
  );
}

function SourceBadge({ source }: { source: string }) {
  const color =
    source === '環境部'      ? C.primary             :
    source === '桃園市環保局' ? AQI_LEVELS[2].hex     :  // 橘 #ff9800
    source === '中大空品站'   ? AQI_LEVELS[4].hex     :  // 紫 #9c27b0
    source === '氣象署'       ? AQI_LEVELS[0].hex     :  // 綠 #4caf50
    C.hint;
  return (
    <span style={{
      display: 'inline-block',
      padding: '2px 8px', borderRadius: 99,
      backgroundColor: `${color}18`, border: `1px solid ${color}40`,
      fontSize: 11, fontWeight: 700, color, whiteSpace: 'nowrap',
    }}>
      {source}
    </span>
  );
}

function AqiBadge({ aqi }: { aqi: number | null }) {
  if (!aqi) return <span style={{ color: C.hint }}>—</span>;
  const color = aqiColor(aqi);
  return (
    <span style={{
      display: 'inline-block',
      padding: '2px 10px', borderRadius: 99,
      backgroundColor: `${color}18`, border: `1px solid ${color}40`,
      fontSize: 12, fontWeight: 700, color,
    }}>
      {aqi}
    </span>
  );
}

/* ─── Table shell ────────────────────────────────────────────── */
function ThCell({
  label, sortKey, activeKey, dir, onSort, minWidth = 72,
}: {
  label: React.ReactNode; sortKey: string; activeKey: string;
  dir: SortDir; onSort: (k: string) => void; minWidth?: number;
}) {
  const active = sortKey === activeKey;
  return (
    <th
      onClick={() => onSort(sortKey)}
      style={{
        padding: '10px 12px',
        textAlign: 'left',
        fontSize: 12,
        fontWeight: 700,
        color: active ? C.primary : C.muted,
        cursor: 'pointer',
        userSelect: 'none',
        whiteSpace: 'nowrap',
        borderBottom: `2px solid ${C.tableBorder}`,
        backgroundColor: C.tableHead,
        minWidth,
      }}
    >
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
        {label}
        <SortIcon dir={active ? dir : null} />
      </span>
    </th>
  );
}

function StaticTh({ label, minWidth = 72 }: { label: React.ReactNode; minWidth?: number }) {
  return (
    <th style={{
      padding: '10px 12px', textAlign: 'left',
      fontSize: 12, fontWeight: 700, color: C.muted,
      whiteSpace: 'nowrap', borderBottom: `2px solid ${C.tableBorder}`,
      backgroundColor: C.tableHead, minWidth,
    }}>
      {label}
    </th>
  );
}

/* ─── Filter controls ────────────────────────────────────────── */
const DEFAULT_SOURCE = '全部來源';
const DEFAULT_REGION = '所有區域';
const SOURCES  = [DEFAULT_SOURCE, '環境部', '桃園市環保局', '氣象署', '中大空品站'];
const REGIONS  = [DEFAULT_REGION, '桃園區', '中壢區', '平鎮區', '龍潭區', '大園區', '觀音區', '蘆竹區', '龜山區', '新屋區', '楊梅區', '復興區', '八德區'];

const SOURCE_REGION_OPTIONS: Record<string, string[]> = {
  [DEFAULT_SOURCE]: REGIONS,
  環境部:            [DEFAULT_REGION, '桃園區', '中壢區', '平鎮區', '龍潭區', '大園區', '觀音區'],
  桃園市環保局:      [DEFAULT_REGION, '蘆竹區', '中壢區', '龜山區', '觀音區'],
  氣象署:            [DEFAULT_REGION, '新屋區', '楊梅區', '復興區', '觀音區', '大園區', '大溪區', '中壢區', '龜山區', '龍潭區', '平鎮區', '蘆竹區', '八德區'],
  中大空品站:        [DEFAULT_REGION, '中壢區'],
};


function Dropdown({ id, value, options, onSelect, openId, setOpenId }: {
  id: string; value: string; options: string[];
  onSelect: (v: string) => void;
  openId: string | null; setOpenId: (v: string | null) => void;
}) {
  const isOpen   = openId === id;
  const isActive = value !== options[0];
  return (
    <div style={{ position: 'relative', minWidth: 0 }}>
      <button
        onClick={e => { e.stopPropagation(); setOpenId(isOpen ? null : id); }}
        style={{
          display: 'flex', alignItems: 'center', gap: 7,
          padding: '9px 16px', borderRadius: 999, cursor: 'pointer',
          backgroundColor: isActive ? C.primaryAlpha : C.glass,
          border: `1px solid ${isActive ? C.primaryBorder : C.glassBorder}`,
          boxShadow: C.glassShadow,
          fontSize: 13, fontWeight: isActive ? 700 : 500,
          color: isActive ? C.primary : C.muted, transition: 'all 0.15s',
        }}
      >
        <span style={{ whiteSpace: 'nowrap' }}>{value}</span>
        <ChevronDown size={14} strokeWidth={2.5} style={{ transform: isOpen ? 'rotate(180deg)' : 'none', transition: 'transform 0.15s' }} />
      </button>
      {isOpen && (
        <div
          onClick={e => e.stopPropagation()}
          style={{
            position: 'absolute', top: 'calc(100% + 8px)', left: 0, zIndex: 200,
            backgroundColor: 'rgba(255,255,255,0.97)', border: '1px solid rgba(0,0,0,0.07)',
            borderRadius: 16, boxShadow: '0 8px 24px rgba(0,0,0,0.12)', minWidth: 160, overflow: 'hidden',
          }}
        >
          {options.map((opt, i) => (
            <button key={opt} onClick={() => { onSelect(opt); setOpenId(null); }} style={{
              display: 'block', width: '100%', textAlign: 'left',
              padding: '11px 16px', border: 'none', cursor: 'pointer',
              fontSize: 13, fontWeight: value === opt ? 700 : 500,
              color: value === opt ? C.primary : C.text,
              backgroundColor: value === opt ? C.primaryAlpha : 'transparent',
              borderBottom: i < options.length - 1 ? `1px solid rgba(30,58,95,0.08)` : 'none',
            }}>
              {opt}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/* ─── Air quality table ──────────────────────────────────────── */
type AirSortKey = keyof AirRow;

function AirTable({ rows, title, onSelect }: { rows: AirRow[]; title?: string; onSelect?: (row: AirRow) => void }) {
  const { sortKey, sortDir, toggle } = useSortState<AirSortKey>('stationName');
  const sorted = useMemo(() => sortRows(rows, sortKey, sortDir), [rows, sortKey, sortDir]);

  const haspm10 = rows.some(r => r.pm10 !== null);
  const hasco2  = rows.some(r => r.co2  !== null);
  const hasSource = new Set(rows.map(r => r.source)).size > 1;

  const th = (label: React.ReactNode, key: AirSortKey, minWidth?: number) => (
    <ThCell label={label} sortKey={key} activeKey={sortKey} dir={sortDir} onSort={k => toggle(k as AirSortKey)} minWidth={minWidth} />
  );

  return (
    <div style={{ marginBottom: 32 }}>
      {title && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 12 }}>
          <Activity size={16} color={C.primary} strokeWidth={2.2} />
          <span style={{ fontSize: 15, fontWeight: 800, color: C.text }}>{title}</span>
          <span style={{
            padding: '2px 10px', borderRadius: 99,
            backgroundColor: C.primaryAlpha, border: `1px solid ${C.primaryBorder}`,
            fontSize: 12, fontWeight: 700, color: C.primary,
          }}>
            {rows.length} 站
          </span>
        </div>
      )}
      <div style={{ overflowX: 'auto', borderRadius: 16, boxShadow: C.glassShadow }}>
        <table style={{
          width: '100%', borderCollapse: 'collapse',
          backgroundColor: C.tableBg, fontSize: 13,
        }}>
          <thead>
            <tr>
              {th('測站名稱', 'stationName', 120)}
              {th('觀測時間', 'time', 110)}
              {hasSource && <StaticTh label="來源" minWidth={90} />}
              {th('區域', 'region', 80)}
              {th('AQI', 'aqi', 80)}
              {th(<>PM<sub>2.5</sub> <span style={{ fontSize: 10, fontWeight: 500 }}>μg/m³</span></>, 'pm25', 90)}
              {haspm10 && th(<>PM<sub>10</sub> <span style={{ fontSize: 10, fontWeight: 500 }}>μg/m³</span></>, 'pm10', 90)}
              {th(<>O<sub>3</sub> <span style={{ fontSize: 10, fontWeight: 500 }}>ppb</span></>, 'o3', 72)}
              {th(<>NO<sub>2</sub> <span style={{ fontSize: 10, fontWeight: 500 }}>ppb</span></>, 'no2', 72)}
              {th(<>SO<sub>2</sub> <span style={{ fontSize: 10, fontWeight: 500 }}>ppb</span></>, 'so2', 72)}
              {th(<>CO <span style={{ fontSize: 10, fontWeight: 500 }}>ppm</span></>, 'co', 72)}
              {hasco2 && th(<>CO<sub>2</sub> <span style={{ fontSize: 10, fontWeight: 500 }}>ppm</span></>, 'co2', 80)}
            </tr>
          </thead>
          <tbody>
            {sorted.map((row, i) => (
              <tr key={row.id} style={{
                backgroundColor: i % 2 === 1 ? C.tableRowAlt : 'transparent',
                transition: 'background-color 0.1s',
                cursor: onSelect ? 'pointer' : undefined,
              }}
                title={onSelect ? '點選查看 24 小時趨勢' : undefined}
                tabIndex={onSelect ? 0 : undefined}
                onClick={onSelect ? () => onSelect(row) : undefined}
                onKeyDown={onSelect ? e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelect(row); } } : undefined}
                onMouseEnter={e => (e.currentTarget.style.backgroundColor = C.tableRowHover)}
                onMouseLeave={e => (e.currentTarget.style.backgroundColor = i % 2 === 1 ? C.tableRowAlt : 'transparent')}
              >
                <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}`, whiteSpace: 'nowrap' }}>
                  <span style={{ color: C.text, fontWeight: 600 }}>{row.stationName}</span>
                </td>
                <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}`, color: C.muted, whiteSpace: 'nowrap' }}>{row.time}</td>
                {hasSource && <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}` }}><SourceBadge source={row.source} /></td>}
                <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}`, color: C.muted, whiteSpace: 'nowrap' }}>{row.region}</td>
                <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}` }}><AqiBadge aqi={row.aqi} /></td>
                <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}` }}><NumCell value={row.pm25} color={pm25Color(row.pm25)} /></td>
                {haspm10 && <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}` }}><NumCell value={row.pm10} color={pollutantColor('PM10', row.pm10)} /></td>}
                <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}` }}><NumCell value={row.o3}  color={pollutantColor('O3',  row.o3)}  /></td>
                <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}` }}><NumCell value={row.no2} color={pollutantColor('NO2', row.no2)} /></td>
                <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}` }}><NumCell value={row.so2} color={pollutantColor('SO2', row.so2)} /></td>
                <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}` }}><NumCell value={row.co}  color={pollutantColor('CO',  row.co)}  /></td>
                {hasco2 && <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}` }}><NumCell value={row.co2} /></td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/* ─── Weather table ──────────────────────────────────────────── */
type WeatherSortKey = keyof WeatherRow;

function WeatherTable({ rows, title, onSelect }: { rows: WeatherRow[]; title?: string; onSelect?: (row: WeatherRow) => void }) {
  const { sortKey, sortDir, toggle } = useSortState<WeatherSortKey>('stationName');
  const sorted = useMemo(() => sortRows(rows, sortKey, sortDir), [rows, sortKey, sortDir]);

  const th = (label: React.ReactNode, key: WeatherSortKey, minWidth?: number) => (
    <ThCell label={label} sortKey={key} activeKey={sortKey} dir={sortDir} onSort={k => toggle(k as WeatherSortKey)} minWidth={minWidth} />
  );

  return (
    <div style={{ marginBottom: 32 }}>
      {title && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 12 }}>
          <Cloud size={16} color={AQI_LEVELS[0].hex} strokeWidth={2.2} />
          <span style={{ fontSize: 15, fontWeight: 800, color: C.text }}>{title}</span>
          <span style={{
            padding: '2px 10px', borderRadius: 99,
            backgroundColor: `${AQI_LEVELS[0].hex}20`, border: `1px solid ${AQI_LEVELS[0].hex}50`,
            fontSize: 12, fontWeight: 700, color: AQI_LEVELS[0].hex,
          }}>
            {rows.length} 站
          </span>
        </div>
      )}
      <div style={{ overflowX: 'auto', borderRadius: 16, boxShadow: C.glassShadow }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', backgroundColor: C.tableBg, fontSize: 13 }}>
          <thead>
            <tr>
              {th('測站名稱', 'stationName', 130)}
              {th('觀測時間', 'time', 110)}
              {th('區域', 'region', 80)}
              {th(<><Thermometer size={12} style={{ verticalAlign: 'middle' }} /> 溫度 <span style={{ fontSize: 10, fontWeight: 500 }}>°C</span></>, 'temperature', 88)}
              <StaticTh label="天氣" minWidth={90} />
              {th(<><Wind size={12} style={{ verticalAlign: 'middle' }} /> 風速 <span style={{ fontSize: 10, fontWeight: 500 }}>m/s</span></>, 'windSpeed', 88)}
              {th(<><Droplets size={12} style={{ verticalAlign: 'middle' }} /> 1hr雨量 <span style={{ fontSize: 10, fontWeight: 500 }}>mm</span></>, 'past1hrRain', 96)}
              {th(<><Droplets size={12} style={{ verticalAlign: 'middle' }} /> 相對溼度 <span style={{ fontSize: 10, fontWeight: 500 }}>%</span></>, 'humidity', 96)}
            </tr>
          </thead>
          <tbody>
            {sorted.map((row, i) => (
              <tr key={row.id} style={{
                backgroundColor: i % 2 === 1 ? C.tableRowAlt : 'transparent',
                transition: 'background-color 0.1s',
                cursor: onSelect ? 'pointer' : undefined,
              }}
                title={onSelect ? '點選查看 24 小時趨勢' : undefined}
                tabIndex={onSelect ? 0 : undefined}
                onClick={onSelect ? () => onSelect(row) : undefined}
                onKeyDown={onSelect ? e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelect(row); } } : undefined}
                onMouseEnter={e => (e.currentTarget.style.backgroundColor = C.tableRowHover)}
                onMouseLeave={e => (e.currentTarget.style.backgroundColor = i % 2 === 1 ? C.tableRowAlt : 'transparent')}
              >
                <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}`, whiteSpace: 'nowrap' }}>
                  <span style={{ color: C.text, fontWeight: 600 }}>{row.stationName}</span>
                </td>
                <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}`, color: C.muted, whiteSpace: 'nowrap' }}>{row.time}</td>
                <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}`, color: C.muted, whiteSpace: 'nowrap' }}>{row.region}</td>
                <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}` }}><NumCell value={row.temperature} color={C.muted} /></td>
                <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}`, color: C.muted }}>{row.weather || '—'}</td>
                <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}` }}><NumCell value={row.windSpeed} color={C.muted} /></td>
                <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}` }}><NumCell value={row.past1hrRain} color={C.muted} /></td>
                <td style={{ padding: '10px 12px', borderBottom: `1px solid ${C.tableBorder}` }}><NumCell value={row.humidity} color={C.muted} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/* ─── Empty state ────────────────────────────────────────────── */
function EmptyState({ message }: { message: string }) {
  return (
    <div style={{
      backgroundColor: 'rgba(255,255,255,0.60)',
      border: `1px solid ${C.glassBorder}`,
      borderRadius: 16, boxShadow: C.glassShadow,
      padding: '48px 24px',
      display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 12,
      marginBottom: 32,
    }}>
      <Activity size={28} color={C.hint} strokeWidth={1.5} />
      <p style={{ fontSize: 14, fontWeight: 600, color: C.muted }}>{message}</p>
    </div>
  );
}

function LoadingState({ message }: { message: string }) {
  return (
    <div style={{
      backgroundColor: 'rgba(255,255,255,0.60)',
      border: `1px solid ${C.glassBorder}`,
      borderRadius: 16, boxShadow: C.glassShadow,
      padding: '48px 24px', marginBottom: 32,
      display: 'flex', justifyContent: 'center',
    }}>
      <LoadingSpinner size={22} label={message} labelColor={C.muted} />
    </div>
  );
}

/* ─── Notice banner ──────────────────────────────────────────── */
function Banner({ text, kind = 'info', loading = false }: { text: string; kind?: 'info' | 'warn'; loading?: boolean }) {
  const color  = kind === 'warn' ? C.amber   : C.primary;
  const alpha  = kind === 'warn' ? C.amberAlpha  : C.primaryAlpha;
  const border = kind === 'warn' ? C.amberBorder : C.primaryBorder;
  return (
    <div style={{
      marginBottom: 12, padding: '10px 15px', borderRadius: 12,
      backgroundColor: alpha, border: `1px solid ${border}`,
      color, fontSize: 13, fontWeight: 600,
    }}>
      {loading ? <LoadingSpinner size={14} label={text} labelColor={color} /> : text}
    </div>
  );
}

/* ─── 全部測站資料下載（過去 24 小時，CSV） ─────────────────── */
function ExportControl() {
  const [busy, setBusy] = useState(false);

  const download = async () => {
    setBusy(true);
    try {
      const res = await fetch(`${API_BASE}/explorer/export?hours=24`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = await res.blob();
      const name = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') ?? '')?.[1]
        ?? 'taoyuan_air_24h.csv';
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = name;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      window.alert('下載失敗，請稍後再試。');
    } finally {
      setBusy(false);
    }
  };

  return (
    <button type="button" onClick={download} disabled={busy}
      title="下載全部來源、全部測站過去 24 小時的資料（CSV）"
      style={{
        height: 38, padding: '0 14px', borderRadius: 12, border: `1px solid ${C.primaryBorder}`,
        fontSize: 13, fontWeight: 700, color: C.primary, backgroundColor: 'rgba(255,255,255,0.85)',
        display: 'inline-flex', alignItems: 'center', gap: 6, whiteSpace: 'nowrap',
        cursor: busy ? 'wait' : 'pointer',
      }}>
      {busy ? <LoadingSpinner size={14} label="準備中…" labelColor={C.primary} /> : <><Download size={14} /> 下載資料</>}
    </button>
  );
}

/* ─── Page ───────────────────────────────────────────────────── */
export default function ExplorerPage() {
  const [searchText, setSearchText]       = useState('');
  const [selectedRegion, setSelectedRegion] = useState(DEFAULT_REGION);
  const [selectedSource, setSelectedSource] = useState(DEFAULT_SOURCE);
  const [openId, setOpenId]               = useState<string | null>(null);
  const [isMobile, setIsMobile]           = useState(false);

  // data
  const [moeStations, setMoeStations]     = useState<MoeStationData[]>([]);
  const [cwaMap, setCwaMap]               = useState<Map<string, { bundle: CwaWeatherBundle & { isFallback?: boolean }; region: string }>>(new Map());
  const [naqoCards, setNaqoCards]         = useState<NaqoCard[]>([]);
  const [tydepAirCards, setTydepAirCards] = useState<TydepAirCard[]>([]);
  const [tydepWeatherCards, setTydepWeatherCards] = useState<TydepWeatherCard[]>([]);

  // loading
  const [moeLoading, setMoeLoading]       = useState(true);
  const [cwaLoading, setCwaLoading]       = useState(true);
  const [naqoLoading, setNaqoLoading]     = useState(true);
  const [tydepLoading, setTydepLoading]    = useState(true);

  // errors / notices
  const [moeError, setMoeError]           = useState('');
  const [cwaError, setCwaError]           = useState('');
  const [naqoError, setNaqoError]         = useState('');
  const [tydepError, setTydepError]       = useState('');
  const [tydepLatestAt, setTydepLatestAt] = useState<string | null>(null);
  const [tsTarget, setTsTarget] = useState<TimeseriesTarget | null>(null);
  const closeTimeseries = useCallback(() => setTsTarget(null), []);
  const openAirTimeseries = useCallback((row: AirRow) => {
    setTsTarget({ source: row.source, station: row.stationName, title: row.stationName });
  }, []);
  const openWeatherTimeseries = useCallback((row: WeatherRow) => {
    // 氣象署以行政區查預報；環保局氣象站用站名查資料庫
    if (row.source === '氣象署') {
      setTsTarget({ source: row.source, station: row.region, title: `${row.stationName}（${row.region}）`, preferParam: 'temperature' });
    } else {
      setTsTarget({ source: row.source, station: row.stationName, title: row.stationName, preferParam: 'temperature' });
    }
  }, []);

  const regionOptions = SOURCE_REGION_OPTIONS[selectedSource] ?? REGIONS;

  useEffect(() => {
    const check = () => setIsMobile(window.innerWidth < 768);
    check();
    window.addEventListener('resize', check);
    return () => window.removeEventListener('resize', check);
  }, []);

  /* MOE */
  useEffect(() => {
    const ctrl = new AbortController();
    fetch(`${API_BASE}/moe`, { signal: ctrl.signal })
      .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json() as Promise<MoeApiResponse>; })
      .then(r => { setMoeStations(r.data); if (r.isFallback) setMoeError('環境部目前無法取得資料。'); })
      .catch(e => { if (e.name !== 'AbortError') setMoeError('環境部資料載入失敗。'); })
      .finally(() => { if (!ctrl.signal.aborted) setMoeLoading(false); });
    return () => ctrl.abort();
  }, []);

  /* NAQO */
  useEffect(() => {
    const ctrl = new AbortController();
    fetch(`${API_BASE}/naqo/latest?limit=20`, { signal: ctrl.signal })
      .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json() as Promise<NaqoApiResponse>; })
      .then(r => { setNaqoCards(r.data); if (r.error) setNaqoError('中大空品站 Supabase 尚未設定或目前無法讀取。'); })
      .catch(e => { if (e.name !== 'AbortError') setNaqoError('中大空品站資料載入失敗。'); })
      .finally(() => { if (!ctrl.signal.aborted) setNaqoLoading(false); });
    return () => ctrl.abort();
  }, []);

  /* CWA — 後端每小時預先快取，一次拿齊全部行政區（地區篩選在下方 useMemo 處理） */
  useEffect(() => {
    const ctrl = new AbortController();
    fetch(`${API_BASE}/cwa/all`, { signal: ctrl.signal })
      .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json() as Promise<CwaAllApiResponse>; })
      .then(r => {
        const next = new Map<string, { bundle: CwaWeatherBundle & { isFallback?: boolean }; region: string }>();
        Object.entries(r.data ?? {}).forEach(([district, payload]) => {
          if (!payload?.data?.current) return; // 格式不對的行政區略過，不讓整頁壞掉
          next.set(district, { bundle: { ...payload.data, isFallback: payload.isFallback }, region: district });
        });
        setCwaMap(next);
        if (next.size === 0) setCwaError('氣象署目前無法取得資料。');
        else if ([...next.values()].some(v => v.bundle.isFallback)) setCwaError('氣象署部分測站無資料，已略過。');
      })
      .catch(e => { if (e.name !== 'AbortError') setCwaError('氣象署資料載入失敗。'); })
      .finally(() => { if (!ctrl.signal.aborted) setCwaLoading(false); });
    return () => ctrl.abort();
  }, []);

  /* TYDEP latest (48hr fallback) */
  useEffect(() => {
    const ctrl = new AbortController();
    fetch(`${API_BASE}/explorer/tydep/latest?hours=48`, { signal: ctrl.signal })
      .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json() as Promise<TydepLatestResponse>; })
      .then(r => {
        setTydepAirCards(r.airData);
        setTydepWeatherCards(r.weatherData);
        // 只有資料超過 2 小時沒更新時才記錄，用來顯示提醒；正常即時傳輸時不顯示
        const latest = r.latestAt ? new Date(`${r.latestAt.replace(' ', 'T')}:00+08:00`).getTime() : NaN;
        setTydepLatestAt(!isNaN(latest) && Date.now() - latest > 2 * 3600_000 ? r.latestAt ?? null : null);
      })
      .catch(e => { if (e.name !== 'AbortError') setTydepError('環保局資料庫無法連線。'); })
      .finally(() => { if (!ctrl.signal.aborted) setTydepLoading(false); });
    return () => ctrl.abort();
  }, []);

  const closeDropdown = useCallback(() => setOpenId(null), []);

  const handleSourceSelect = useCallback((source: string) => {
    const nextRegions = SOURCE_REGION_OPTIONS[source] ?? REGIONS;
    setSelectedSource(source);
    setSelectedRegion(r => nextRegions.includes(r) ? r : nextRegions[0]);
  }, []);

  /* ── Build rows ── */
  const { airRows, weatherRows } = useMemo(() => {
    let air: AirRow[] = [
      ...buildAirRowsFromMoe(moeStations),
      ...buildAirRowsFromNaqo(naqoCards),
      ...buildAirRowsFromTydep(tydepAirCards),
    ];
    let weather: WeatherRow[] = [
      ...buildWeatherRowsFromCwa(cwaMap),
      ...buildWeatherRowsFromTydep(tydepWeatherCards),
    ];

    // filter by source
    const showAir = selectedSource === DEFAULT_SOURCE
      || ['環境部', '桃園市環保局', '中大空品站'].includes(selectedSource);
    const showWeather = selectedSource === DEFAULT_SOURCE
      || selectedSource === '氣象署'
      || selectedSource === '桃園市環保局';

    if (selectedSource !== DEFAULT_SOURCE) {
      air     = air.filter(r => r.source === selectedSource);
      weather = weather.filter(r => r.source === selectedSource);
    }
    if (!showAir)     air     = [];
    if (!showWeather) weather = [];

    // filter by region
    if (selectedRegion !== DEFAULT_REGION) {
      air     = air.filter(r => r.region === selectedRegion);
      weather = weather.filter(r => r.region === selectedRegion);
    }

    // filter by search
    if (searchText.trim()) {
      const q = searchText.toLowerCase();
      air     = air.filter(r => r.stationName.toLowerCase().includes(q) || r.region.toLowerCase().includes(q));
      weather = weather.filter(r => r.stationName.toLowerCase().includes(q) || r.region.toLowerCase().includes(q));
    }

    return { airRows: air, weatherRows: weather };
  }, [moeStations, naqoCards, tydepAirCards, tydepWeatherCards, cwaMap, selectedSource, selectedRegion, searchText]);

  /* ── Stats ── */
  // 「空品＋氣象」站會同時出現在兩張表，站數以「來源＋站名」去重
  const totalStations = new Set([...airRows, ...weatherRows].map(r => `${r.source}|${r.stationName}`)).size;
  const airWithAqi    = airRows.filter(r => r.aqi !== null);
  const avgAqi = airWithAqi.length
    ? Math.round(airWithAqi.reduce((s, r) => s + (r.aqi ?? 0), 0) / airWithAqi.length)
    : null;
  const goodAir = airRows.filter(r => (r.aqi ?? 0) <= 100).length;

  const loadingParts = [
    moeLoading ? '環境部' : '',
    cwaLoading ? '氣象署' : '',
    naqoLoading ? '中大空品站' : '',
    tydepLoading ? '環保局' : '',
  ].filter(Boolean);


  const isSplitView = selectedSource === DEFAULT_SOURCE;
  const airLoading = moeLoading || naqoLoading || tydepLoading;

  /* ── Render ── */
  return (
    <AuthGuard>
      <div
        style={{ minHeight: '100vh', background: 'var(--app-bg-gradient)', paddingBottom: 60, maxWidth: '100vw', overflowX: 'hidden' }}
        onClick={closeDropdown}
      >
        <div style={{ width: '100%', maxWidth: '100%', minWidth: 0, padding: isMobile ? '16px 16px 0' : '28px 40px 0' }}>

          {/* ── Title ── */}
          <div style={{ marginBottom: 20 }}>
            <h1 style={{ fontSize: isMobile ? 22 : 28, fontWeight: 900, color: C.text, margin: 0, lineHeight: 1.2 }}>
              測站列表
            </h1>

          </div>

          {/* ── Stat chips + search ── */}
          <div style={{ display: 'flex', flexDirection: isMobile ? 'column' : 'row', alignItems: isMobile ? 'stretch' : 'center', gap: isMobile ? 10 : 14, marginBottom: 16 }}>
            {/* search */}
            <div style={{
              backgroundColor: 'rgba(255,255,255,0.85)', border: '1px solid rgba(255,255,255,0.92)',
              borderRadius: 999, boxShadow: C.glassShadow,
              display: 'flex', alignItems: 'center', padding: '10px 18px', gap: 10,
              ...(isMobile ? {} : { width: 300, flexShrink: 0 }),
            }}>
              <Search size={16} strokeWidth={2} color={C.hint} />
              <input
                type="text" value={searchText} onChange={e => setSearchText(e.target.value)}
                placeholder="搜尋測站或區域…"
                style={{ flex: 1, border: 'none', background: 'transparent', fontSize: 14, color: C.text, outline: 'none', fontFamily: 'inherit' }}
              />
              {searchText && (
                <button onClick={() => setSearchText('')} style={{ background: 'none', border: 'none', cursor: 'pointer', color: C.hint, padding: 2, display: 'flex', borderRadius: 99 }}>
                  <X size={14} strokeWidth={2.5} />
                </button>
              )}
            </div>

            {/* stats */}
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <span style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: 14, fontWeight: 700, color: C.primary }}>
                <Database size={14} strokeWidth={2.2} />
                {totalStations} 站
              </span>
              {avgAqi !== null && (
                <>
                  <span style={{ color: C.hint }}>·</span>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: 14, fontWeight: 700, color: aqiColor(avgAqi) }}>
                    <Shield size={14} strokeWidth={2.2} />
                    平均 AQI {avgAqi}
                    <span style={{ fontSize: 11, fontWeight: 500, color: C.muted }}>({aqiLabel(avgAqi)})</span>
                  </span>
                </>
              )}
              {airRows.length > 0 && (
                <>
                  <span style={{ color: C.hint }}>·</span>
                  <span style={{ fontSize: 13, fontWeight: 600, color: AQI_LEVELS[0].hex }}>{goodAir} 站 AQI ≤100</span>
                </>
              )}
            </div>
          </div>

          {/* ── Controls ── */}
          <div style={{ display: 'flex', gap: 10, marginBottom: 20, flexWrap: 'wrap', alignItems: 'center' }} onClick={e => e.stopPropagation()}>
            <Dropdown id="source" value={selectedSource} options={SOURCES} onSelect={handleSourceSelect} openId={openId} setOpenId={setOpenId} />
            <Dropdown id="region" value={selectedRegion} options={regionOptions} onSelect={setSelectedRegion} openId={openId} setOpenId={setOpenId} />
            <span style={{ marginLeft: 'auto', fontSize: 13, color: C.muted, fontWeight: 600 }}>
              空品 {airRows.length}・氣象 {weatherRows.length} 筆
            </span>
            <ExportControl />
          </div>

          {/* ── Banners ── */}
          {loadingParts.length > 0 && <Banner loading text={`正在載入 ${loadingParts.join('、')} 資料…`} />}
          {moeError   && <Banner text={moeError}    kind="warn" />}
          {cwaError   && <Banner text={cwaError}    kind="warn" />}
          {naqoError  && <Banner text={naqoError}   kind="warn" />}
          {tydepError && <Banner text={tydepError}  kind="warn" />}
          {tydepLatestAt && (tydepAirCards.length > 0 || tydepWeatherCards.length > 0) && (
            <Banner text={`環保局資料截至 ${tydepLatestAt}，已超過 2 小時未更新。`} kind="warn" />
          )}
          <div style={{ fontSize: 12, color: C.hint, margin: '4px 0 12px' }}>點選任一測站，可查看 24 小時趨勢圖並下載資料。</div>
          {/* ── Tables ── */}
          {isSplitView ? (
            /* 全部來源：上下分兩張表 */
            <>
              {airRows.length > 0
                ? <AirTable rows={airRows} title="空氣品質觀測" onSelect={openAirTimeseries} />
                : airLoading ? <LoadingState message="空氣品質資料載入中…" /> : <EmptyState message="目前無空氣品質資料" />
              }
              {weatherRows.length > 0
                ? <WeatherTable rows={weatherRows} title="氣象觀測" onSelect={openWeatherTimeseries} />
                : cwaLoading ? <LoadingState message="氣象資料載入中…" /> : <EmptyState message="目前無氣象觀測資料" />
              }
            </>
          ) : (
            /* 單一來源 */
            selectedSource === '氣象署' ? (
              weatherRows.length > 0
                ? <WeatherTable rows={weatherRows} onSelect={openWeatherTimeseries} />
                : cwaLoading ? <LoadingState message="氣象資料載入中…" /> : <EmptyState message="目前無氣象觀測資料" />
            ) : (
              airRows.length > 0
                ? <AirTable rows={airRows} onSelect={openAirTimeseries} />
                : airLoading ? <LoadingState message="空氣品質資料載入中…" /> : <EmptyState message="目前無空氣品質資料" />
            )
          )}

        </div>
      </div>
      {tsTarget && <StationTimeseriesModal target={tsTarget} onClose={closeTimeseries} />}
    </AuthGuard>
  );
}
