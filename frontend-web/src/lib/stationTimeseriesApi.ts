import { API_BASE } from './apiBase';

export interface TimeseriesParam {
  key: string;
  label: string;
  unit: string;
}

/** t 為台灣時間 'YYYY-MM-DDTHH:mm'，其餘欄位為各測項數值 */
export type TimeseriesPoint = { t: string } & Record<string, number | string | null | undefined>;

export interface TimeseriesResponse {
  source: string;
  station: string;
  params: TimeseriesParam[];
  past: TimeseriesPoint[];
  future: TimeseriesPoint[];
  notes: string[];
}

export async function fetchStationTimeseries(
  source: string,
  station: string,
  signal?: AbortSignal,
): Promise<TimeseriesResponse> {
  const qs = new URLSearchParams({ source, station });
  const res = await fetch(`${API_BASE}/explorer/timeseries?${qs}`, { signal });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}
