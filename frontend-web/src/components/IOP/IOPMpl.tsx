'use client';

/**
 * IOPMpl — IOP 內部的 miniMPL 光達視圖
 *
 * 顯示兩個 Plotly heatmap 面板（時間-高度截面）：
 *   1. Co-polar NRB (log₁₀)       — Viridis 色標，zmin=-4, zmax=1
 *   2. Depolarization Ratio (log₁₀) — Plasma 色標,  zmin=-3, zmax=0
 *
 * 結構與 IOPWindLidar 完全相同：
 *   - IOPDateSlider 切換日期
 *   - X 軸縮放同步（sharedXRange）
 *   - 重用 WindLidarPanel（SSR disabled）
 */

import dynamic from 'next/dynamic';
import { Component, type ErrorInfo, type ReactNode, useEffect, useMemo, useRef, useState } from 'react';
import { ScanLine } from 'lucide-react';
import IOPDateSlider from './IOPDateSlider';
import { fetchMplStations, fetchMplPlotData, type MplStationInfo, type MplPlotData } from '@/lib/mplApi';

const WindLidarPanel = dynamic(() => import('@/components/WindLidar/WindLidarPanel'), { ssr: false });

import { C as _C } from '@shared/constants/theme';
// primaryAlpha / primaryBorder / glass / glassShadow 與全站標準不同，保留覆寫
const C = {
  ..._C,
  primaryAlpha:  'rgba(72,149,236,0.10)',
  primaryBorder: 'rgba(72,149,236,0.28)',
  glass:         'rgba(255,255,255,0.90)',
  glassShadow:   '0 4px 20px rgba(30,58,95,0.12)',
};

// 高度上限選項（km）
const HEIGHT_OPTIONS = [1, 2, 3, 5, 8] as const;
const DEFAULT_HEIGHT = 1;   // 老師 12 月：預設 1 km

// 面板設定（colorscale 只使用 WindLidarPanel 已有的 Viridis / Plasma）
const PANEL_CONFIGS = [
  {
    key:        'nrb_co' as const,
    title:      'Co-polar NRB (log₁₀)',
    colorscale: 'Viridis' as const,
    zmin:       -4,
    zmax:        1,
    unit:       'log₁₀(MHz km² μJ⁻¹)',
    showArrows: false,
  },
  {
    key:        'depol' as const,
    title:      'Depolarization Ratio (log₁₀)',
    colorscale: 'Plasma' as const,
    zmin:       -3,
    zmax:        0,
    unit:       'log₁₀(ratio)',
    showArrows: false,
  },
];

// ── Error Boundary ────────────────────────────────────────────────────────────
class ChartErrorBoundary extends Component<{ children: ReactNode }, { hasError: boolean }> {
  constructor(props: { children: ReactNode }) {
    super(props);
    this.state = { hasError: false };
  }
  static getDerivedStateFromError() { return { hasError: true }; }
  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('[IOPMpl Error Boundary]', error, info);
  }
  render() {
    if (this.state.hasError) {
      return (
        <div style={{ padding: '32px 24px', textAlign: 'center', color: '#c0392b',
          background: 'rgba(192,57,43,0.07)', borderRadius: 12, fontSize: 14, fontWeight: 600 }}>
          圖表載入失敗，請重新整理頁面
        </div>
      );
    }
    return this.props.children;
  }
}

// ── Props ─────────────────────────────────────────────────────────────────────
interface IOPMplProps {
  iopId: string;
  iopStart: string;  // 'YYYY-MM-DD'
  iopEnd: string;    // 'YYYY-MM-DD'
}

// ── 主元件 ────────────────────────────────────────────────────────────────────
export default function IOPMpl({ iopId, iopStart, iopEnd }: IOPMplProps) {
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  const [stationInfo, setStationInfo] = useState<MplStationInfo | null>(null);
  const [stationError, setStationError] = useState<string | null>(null);

  const [selectedDate, setSelectedDate]   = useState<string>('');
  const [heightMax, setHeightMax]         = useState<number>(DEFAULT_HEIGHT);
  const [plotData, setPlotData]           = useState<MplPlotData | null>(null);
  const [loading, setLoading]             = useState(false);
  const [dataError, setDataError]         = useState<string | null>(null);
  const [sharedXRange, setSharedXRange]   = useState<[string, string] | null>(null);

  // 載入 MPL 測站清單（僅需要第一個站）
  useEffect(() => {
    fetchMplStations()
      .then((stations) => {
        if (!mountedRef.current) return;
        if (stations.length === 0) {
          setStationError('目前無可用 MPL 測站資料');
          return;
        }
        setStationInfo(stations[0]);
      })
      .catch((err: Error) => {
        if (!mountedRef.current) return;
        setStationError(err.message);
      });
  }, []);

  // 計算此 IOP 期間內有資料的日期
  const filteredDates = stationInfo
    ? [...stationInfo.dates].filter((d) => d >= iopStart && d <= iopEnd).sort()
    : [];

  // 設定初始日期（IOP 期間內第一個有資料的日期）
  useEffect(() => {
    if (filteredDates.length === 0) return;
    setSelectedDate((prev) => {
      if (!prev || prev < iopStart || prev > iopEnd) {
        return filteredDates[0] ?? '';
      }
      return prev;
    });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [iopStart, iopEnd, stationInfo]);

  // 取得圖表資料（不含 heightMax，完整高度一次取回）
  useEffect(() => {
    if (!selectedDate || !stationInfo) return;
    let cancelled = false;

    setLoading(true);
    setDataError(null);
    setPlotData(null);
    setSharedXRange(null);

    fetchMplPlotData(stationInfo.station, selectedDate)
      .then((data) => {
        if (cancelled || !mountedRef.current) return;
        setPlotData(data);
      })
      .catch((err: Error) => {
        if (cancelled || !mountedRef.current) return;
        setDataError(err.message);
      })
      .finally(() => {
        if (!cancelled && mountedRef.current) setLoading(false);
      });

    return () => { cancelled = true; };
  }, [selectedDate, stationInfo]);   // ← heightMax 不再是依賴項

  // 依 heightMax 過濾 plotData（前端 slice，不重新 fetch）
  const filteredPlotData = useMemo(() => {
    if (!plotData) return null;
    const cutIdx = plotData.heightsKm.findLastIndex((h) => h <= heightMax);
    if (cutIdx < 0) return null;
    if (cutIdx === plotData.heightsKm.length - 1) return plotData;  // 不需裁切
    return {
      ...plotData,
      heightsKm: plotData.heightsKm.slice(0, cutIdx + 1),
      panels: {
        nrb_co: { ...plotData.panels.nrb_co, z: plotData.panels.nrb_co.z.slice(0, cutIdx + 1) },
        depol:  { ...plotData.panels.depol,  z: plotData.panels.depol.z.slice(0, cutIdx + 1)  },
      },
    };
  }, [plotData, heightMax]);

  const handleRelayout = (event: Record<string, unknown>) => {
    if (event['xaxis.range[0]'] && event['xaxis.range[1]']) {
      setSharedXRange([
        String(event['xaxis.range[0]']),
        String(event['xaxis.range[1]']),
      ]);
    } else if (event['xaxis.autorange']) {
      setSharedXRange(null);
    }
  };

  const handleDoubleClick = () => setSharedXRange(null);

  // 測站載入失敗
  if (stationError) {
    return (
      <div style={{ padding: '40px 24px', textAlign: 'center', color: '#c0392b',
        background: 'rgba(192,57,43,0.07)', borderRadius: 16, fontSize: 14, fontWeight: 600 }}>
        ⚠ {stationError}
      </div>
    );
  }

  // 此 IOP 期間內無 MPL 資料
  const noDataInIop = stationInfo !== null && filteredDates.length === 0;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>

      {/* 控制列 */}
      <div
        style={{
          background: C.glass,
          border: '1px solid rgba(72,149,236,0.08)',
          borderRadius: 16,
          boxShadow: C.glassShadow,
          padding: '18px 24px',
          display: 'flex',
          flexDirection: 'column',
          gap: 16,
        }}
      >
        {/* 第一行：測站資訊 + 高度上限選擇器 */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <ScanLine size={15} strokeWidth={2} color={C.primary} />
            <span style={{ fontSize: 14, color: C.primary, fontWeight: 800 }}>
              {stationInfo ? `測站：${stationInfo.site}（${stationInfo.station}）` : '載入中…'}
            </span>
          </div>

          {/* 高度上限選擇 */}
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={{ fontSize: 12, color: C.muted, fontWeight: 700, whiteSpace: 'nowrap' }}>
              高度上限
            </span>
            <div style={{ display: 'flex', gap: 4 }}>
              {HEIGHT_OPTIONS.map((h) => {
                const isActive = h === heightMax;
                return (
                  <button
                    key={h}
                    onClick={() => setHeightMax(h)}
                    style={{
                      padding: '5px 11px',
                      borderRadius: 999,
                      border: `1.5px solid ${isActive ? C.primary : C.primaryBorder}`,
                      background: isActive ? C.primary : 'transparent',
                      color: isActive ? '#fff' : C.muted,
                      fontSize: 12,
                      fontWeight: 700,
                      cursor: 'pointer',
                      fontFamily: 'inherit',
                      transition: 'all 0.15s',
                    }}
                  >
                    {h} km
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        {/* 分隔線 */}
        <div style={{ height: 1, background: 'rgba(30,58,95,0.10)' }} />

        {/* 日期滑桿 */}
        {noDataInIop ? (
          <div style={{ textAlign: 'center', color: C.hint, fontSize: 13, fontWeight: 600 }}>
            此 IOP 期間無 miniMPL 資料
          </div>
        ) : filteredDates.length > 0 ? (
          <IOPDateSlider
            dates={filteredDates}
            selected={selectedDate}
            onChange={(d) => setSelectedDate(d)}
            iopStart={iopStart}
            iopEnd={iopEnd}
          />
        ) : (
          <div style={{ textAlign: 'center', color: C.hint, fontSize: 13, fontWeight: 600 }}>
            載入中…
          </div>
        )}
      </div>

      {/* 說明卡片：解釋 log10 色標含義 */}
      {!noDataInIop && (
        <div
          style={{
            background: 'rgba(72,149,236,0.04)',
            border: `1px solid ${C.primaryBorder}`,
            borderRadius: 14,
            padding: '14px 18px',
            display: 'flex',
            gap: 20,
            flexWrap: 'wrap',
          }}
        >
          <InfoItem
            label="Co-polar NRB"
            desc="後向散射強度（同極化）。高值（Viridis 亮黃）代表有粒子層、雲或霧；低值代表乾淨空氣。"
          />
          <InfoItem
            label="Depolarization Ratio"
            desc="退極化比 = 交叉極化 / 同極化，反映粒子形狀。高值（>0.1，Plasma 亮色）為非球形粒子（沙塵、冰晶）；低值為球形粒子（液態水滴）。"
          />
        </div>
      )}

      {/* 圖表區 */}
      {!noDataInIop && filteredDates.length > 0 && (
        <>
          {loading && (
            <div style={{ padding: '60px 24px', textAlign: 'center', color: C.hint,
              background: C.glass, borderRadius: 16, boxShadow: C.glassShadow,
              fontSize: 14, fontWeight: 600 }}>
              載入中…
            </div>
          )}

          {dataError && !loading && (
            <div style={{ padding: '40px 24px', textAlign: 'center',
              color: dataError === '所選日期無資料' ? C.hint : '#c0392b',
              background: dataError === '所選日期無資料' ? C.glass : 'rgba(192,57,43,0.07)',
              borderRadius: 16, fontSize: 14, fontWeight: 600, boxShadow: C.glassShadow }}>
              {dataError === '所選日期無資料' ? '所選日期無 MPL 資料' : `⚠ ${dataError}`}
            </div>
          )}

          {!loading && !dataError && filteredPlotData && (
            <ChartErrorBoundary>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
                {PANEL_CONFIGS.map((cfg) => {
                  const panel = filteredPlotData.panels[cfg.key];
                  if (!panel) return null;
                  return (
                    <WindLidarPanel
                      key={`${selectedDate}-${cfg.key}-${heightMax}`}
                      title={cfg.title}
                      times={filteredPlotData.times}
                      heightsKm={filteredPlotData.heightsKm}
                      z={panel.z}
                      colorscale={cfg.colorscale}
                      zmin={cfg.zmin}
                      zmax={cfg.zmax}
                      unit={cfg.unit}
                      showArrows={cfg.showArrows}
                      xRange={sharedXRange}
                      onRelayout={handleRelayout}
                      onDoubleClick={handleDoubleClick}
                    />
                  );
                })}
              </div>
            </ChartErrorBoundary>
          )}
        </>
      )}
    </div>
  );
}

// 說明小元件
function InfoItem({ label, desc }: { label: string; desc: string }) {
  return (
    <div style={{ flex: '1 1 240px', minWidth: 0 }}>
      <div style={{ fontSize: 12, fontWeight: 800, color: C.primary, marginBottom: 4 }}>
        {label}
      </div>
      <div style={{ fontSize: 12, color: C.muted, lineHeight: 1.6 }}>
        {desc}
      </div>
    </div>
  );
}
