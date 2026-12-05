// 歷史高污染事件 API client（事件紀錄頁上半部）
import { API_BASE } from './apiBase';

const BASE = `${API_BASE}/pollution-events`;

export type EventPollutant = 'O3' | 'PM2.5';
export type EventSeason = '春季' | '夏季' | '秋季' | '冬季';

export interface PollutionEvent {
  id: number;
  pollutant: EventPollutant;
  eventNo: number;
  startDate: string;   // 'YYYY-MM-DD'
  endDate: string;     // 'YYYY-MM-DD'
  totalDays: number;
  stationCount: number;
  season: EventSeason;
  stations: string[];  // 環境部測站名（中壢、大園…）
}

export interface PollutionEventsResponse {
  events: PollutionEvent[];
  total: number;
  totalDays: number;
  byStationCount: { stationCount: number; events: number }[];
}

export interface PollutionEventsQuery {
  pollutant?: EventPollutant;
  year?: number;
  season?: EventSeason;
}

export async function fetchPollutionEvents(q: PollutionEventsQuery = {}): Promise<PollutionEventsResponse> {
  const params = new URLSearchParams();
  if (q.pollutant) params.set('pollutant', q.pollutant);
  if (q.year) params.set('year', String(q.year));
  if (q.season) params.set('season', q.season);
  const qs = params.toString();
  const res = await fetch(`${BASE}${qs ? `?${qs}` : ''}`);
  if (!res.ok) throw new Error(`高污染事件載入失敗（${res.status}）`);
  return res.json();
}

export async function fetchPollutionEventYears(): Promise<number[]> {
  const res = await fetch(`${BASE}/years`);
  if (!res.ok) throw new Error(`年份載入失敗（${res.status}）`);
  return res.json();
}
