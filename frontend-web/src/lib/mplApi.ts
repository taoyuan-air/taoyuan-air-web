// miniMPL API client — 與 windLidarApi.ts 使用相同的 /api proxy 模式
import { API_BASE } from './apiBase';

const BASE = `${API_BASE}/mpl`;

export type MplPanelKey = 'nrb_co' | 'depol';

export interface MplStationInfo {
  station: string;
  site: string;
  latitude: number | null;
  longitude: number | null;
  elevation_m: number | null;
  dates: string[];  // YYYY-MM-DD，降冪排序（最新在前）
}

export interface MplPanelData {
  z: (number | null)[][];  // z[heightIdx][timeIdx]，null = 透明
  unit: string;
  colorMin: number;
  colorMax: number;
  colorscale: string;
}

export interface MplPlotData {
  station: string;
  timezone: string;
  heightsKm: number[];   // 升冪，單位公里
  times: string[];       // 'YYYY-MM-DD HH:MM'，台灣本地時間
  panels: {
    nrb_co: MplPanelData;
    depol:  MplPanelData;
  };
}

export async function fetchMplStations(): Promise<MplStationInfo[]> {
  const res = await fetch(`${BASE}/stations`);
  if (!res.ok) throw new Error(`無法取得 MPL 測站清單（HTTP ${res.status}）`);
  return res.json();
}

export async function fetchMplPlotData(
  station: string,
  date: string,
  heightMax: number,
): Promise<MplPlotData> {
  const params = new URLSearchParams({
    station,
    date,
    heightMax: String(heightMax),
  });

  const res = await fetch(`${BASE}/plot-data?${params.toString()}`);

  if (res.status === 404) {
    throw new Error('所選日期無資料');
  }
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = body.detail;
    } catch {
      // ignore
    }
    throw new Error(`取得 MPL 資料失敗：${detail}`);
  }

  return res.json();
}
