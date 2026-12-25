'use client';

/**
 * IOPView — IOP 密集觀測主視圖
 *
 * 結構：
 * 1. IOP 選擇畫面（橫向卡片）
 * 2. 點選卡片 → expand 動畫展開詳細內容（wind-lidar / vocs sub-tab）
 */

import { useEffect, useRef, useState, Suspense } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { ChevronLeft, Wind, FlaskConical, Microscope, Calendar, Atom, Map, Radio, Droplets, Plane, ScanLine, BookOpen } from 'lucide-react';
import { fetchIOPs, type IOPSummary } from '@/lib/iopApi';
import { fetchStations, type StationInfo } from '@/lib/windLidarApi';import IOPWindLidar from './IOPWindLidar';
import IOPVocsTable from './IOPVocsTable';
import IOPAerosolTable from './IOPAerosolTable';
import IOPLcsTable from './IOPLcsTable';
import IOPHgTable from './IOPHgTable';
import IOPSpatialPM25 from './IOPSpatialPM25';
import IOPUASView from './IOPUASView';
import IOPMpl from './IOPMpl';

import { C as _C } from '@shared/constants/theme';
// primaryAlpha / primaryBorder / glass / glassShadow 與全站標準不同，保留覆寫
const C = {
  ..._C,
  primaryAlpha:  'rgba(72,149,236,0.10)',
  primaryBorder: 'rgba(72,149,236,0.28)',
  glass:         'rgba(255,255,255,0.90)',
  glassShadow:   '0 4px 20px rgba(30,58,95,0.12)',
};

const MONTH_ZH = [
  '1月','2月','3月','4月','5月','6月',
  '7月','8月','9月','10月','11月','12月',
];

function formatDateZH(dateStr: string): string {
  const [, m, d] = dateStr.split('-');
  return `${MONTH_ZH[parseInt(m, 10) - 1]}${parseInt(d, 10)}日`;
}

/** 計算 IOP 官方觀測天數 */
function calcDays(start: string, end: string): number {
  return Math.round(
    (new Date(end).getTime() - new Date(start).getTime()) / 86400000,
  ) + 1;
}

type IOPSubTab = 'spatial-pm25' | 'wind-lidar' | 'vocs' | 'aerosol' | 'lcs' | 'hg' | 'uas' | 'mpl';

// ── IOP 選擇卡片（橫向） ─────────────────────────────────────────────────────
function IOPCard({
  iop,
  onClick,
}: {
  iop: IOPSummary;
  onClick: () => void;
}) {
  const [hovered, setHovered] = useState(false);
  const hasVocsData = iop.trigger_samples > 0 || iop.uav_samples > 0;
  const hasAerosolData = iop.aerosol_samples > 0;
  const lcsSites = iop.lcs_sites ?? 0;
  const hgSamples = iop.hg_samples ?? 0;
  const windDays = iop.wind_lidar_days ?? 0;
  const spatialDays = iop.spatial_days ?? 0;
  const officialDays = calcDays(iop.start_date, iop.end_date);
  const startZH = formatDateZH(iop.start_date);
  const endZH   = formatDateZH(iop.end_date);

  // IOP 序號（IOP1 → 1）
  const iopNum = iop.iop_id.replace('IOP', '');

  return (
    <button
      onClick={onClick}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      style={{
        display: 'flex',
        flexDirection: 'row',
        alignItems: 'stretch',
        gap: 0,
        padding: 0,
        background: hovered ? 'rgba(72,149,236,0.04)' : '#fff',
        border: `2px solid ${hovered ? C.primary : C.primaryBorder}`,
        borderRadius: 20,
        boxShadow: hovered
          ? '0 10px 36px rgba(72,149,236,0.20)'
          : C.glassShadow,
        cursor: 'pointer',
        textAlign: 'left',
        transition: 'all 0.22s cubic-bezier(0.34,1.56,0.64,1)',
        fontFamily: 'inherit',
        overflow: 'hidden',
        transform: hovered ? 'translateY(-2px)' : 'none',
      }}
      aria-label={`進入 ${iop.iop_name}`}
    >
      {/* 左側色塊 */}
      <div
        style={{
          width: 6,
          background: C.primary,
          flexShrink: 0,
          borderRadius: '18px 0 0 18px',
          opacity: hovered ? 1 : 0.45,
          transition: 'opacity 0.22s',
        }}
      />

      {/* 內容區 */}
      <div style={{ flex: 1, padding: '24px 28px', display: 'flex', flexDirection: 'column', gap: 16, minWidth: 0 }}>

        {/* 第一行：badge + 標題 + 描述 */}
        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 14 }}>
          <div
            style={{
              width: 44, height: 44, borderRadius: 12, flexShrink: 0,
              background: hovered ? C.primary : C.primaryAlpha,
              border: `1.5px solid ${hovered ? C.primary : C.primaryBorder}`,
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              transition: 'all 0.22s',
            }}
          >
            <span style={{
              fontSize: 11, fontWeight: 900,
              color: hovered ? '#fff' : C.primary,
              letterSpacing: '-0.3px',
            }}>
              IOP{iopNum}
            </span>
          </div>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontSize: 17, fontWeight: 900, color: hovered ? C.primary : C.text, transition: 'color 0.2s' }}>
              {iop.iop_name}
            </div>
            <div style={{ fontSize: 12, color: C.hint, fontWeight: 500, marginTop: 2 }}>
              {iop.description}
            </div>
          </div>
        </div>

        {/* 第二行：日期 + 天數 */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <Calendar size={13} strokeWidth={2} color={C.hint} style={{ flexShrink: 0 }} />
          <span style={{ fontSize: 14, fontWeight: 800, color: hovered ? C.primary : C.muted, transition: 'color 0.2s' }}>
            {startZH} – {endZH}
          </span>
          <span
            style={{
              padding: '2px 9px', borderRadius: 999,
              background: hovered ? C.primaryAlpha : 'rgba(72,149,236,0.06)',
              fontSize: 11, fontWeight: 700, color: C.primary,
              border: `1px solid ${hovered ? C.primaryBorder : 'transparent'}`,
              transition: 'all 0.2s',
            }}
          >
            {officialDays} 天
          </span>
        </div>

        {/* 第三行：統計資訊格子 */}
        <div className="iop-stat-grid">
          {/* PM2.5 空間推估（名稱與分頁標籤一致） */}
          <StatCell
            icon={<Map size={13} strokeWidth={2} color={C.primary} />}
            label={<>PM<sub style={{ fontSize: '0.72em' }}>2.5</sub> 空間推估</>}
            value={spatialDays > 0 ? `${spatialDays} 天` : '—'}
            hovered={hovered}
          />
          {/* 風光達資料天數（名稱與分頁標籤一致） */}
          <StatCell
            icon={<Wind size={13} strokeWidth={2} color={C.primary} />}
            label="Wind Lidar 風光達"
            value={windDays > 0 ? `${windDays} 天` : '—'}
            hovered={hovered}
          />
          {/* VOCs 採樣（觸發＋無人機，名稱與分頁標籤一致） */}
          <StatCell
            icon={<FlaskConical size={13} strokeWidth={2} color={C.primary} />}
            label="VOCs 採樣"
            value={iop.trigger_samples + iop.uav_samples > 0
              ? `${iop.trigger_samples + iop.uav_samples} 罐`
              : '—'}
            hovered={hovered}
          />
          {/* 氣膠化學 */}
          <StatCell
            icon={<Atom size={13} strokeWidth={2} color={C.primary} />}
            label="氣膠化學"
            value={iop.aerosol_samples > 0 ? `${iop.aerosol_samples} 筆` : '—'}
            hovered={hovered}
          />
          {/* 微型感測器 */}
          <StatCell
            icon={<Radio size={13} strokeWidth={2} color={C.primary} />}
            label="微型感測器"
            value={lcsSites > 0 ? `${lcsSites} 站` : '—'}
            hovered={hovered}
          />
          {/* 大氣汞 */}
          <StatCell
            icon={<Droplets size={13} strokeWidth={2} color={C.primary} />}
            label="大氣汞"
            value={hgSamples > 0 ? `${hgSamples} 筆` : '—'}
            hovered={hovered}
          />
        </div>

        <style>{`
          .iop-stat-grid {
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 10px;
          }
          @media (max-width: 600px) {
            .iop-stat-grid {
              grid-template-columns: repeat(2, 1fr);
              gap: 6px;
            }
          }
        `}</style>

        {/* 第四行：資料狀態標語 + 箭頭 */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
          {!hasVocsData && !hasAerosolData && lcsSites === 0 && hgSamples === 0 && (
            <span
              style={{
                padding: '4px 11px', borderRadius: 999,
                background: 'rgba(180,190,200,0.15)',
                fontSize: 11, fontWeight: 600, color: C.hint,
              }}
            >
              VOCs 資料整備中
            </span>
          )}
          <span
            style={{
              marginLeft: 'auto',
              fontSize: 12, fontWeight: 700,
              color: hovered ? C.primary : C.hint,
              transition: 'color 0.2s, transform 0.2s',
              transform: hovered ? 'translateX(3px)' : 'none',
            }}
          >
            查看觀測資料 →
          </span>
        </div>

      </div>
    </button>
  );
}

// 小格統計元件
function StatCell({
  icon,
  label,
  value,
  hovered,
}: {
  icon: React.ReactNode;
  label: React.ReactNode;
  value: string;
  hovered: boolean;
}) {
  return (
    <div
      style={{
        display: 'flex', flexDirection: 'column', gap: 4,
        padding: '10px 14px',
        borderRadius: 12,
        background: hovered ? 'rgba(72,149,236,0.07)' : 'rgba(72,149,236,0.04)',
        border: `1px solid ${hovered ? C.primaryBorder : 'transparent'}`,
        transition: 'all 0.2s',
        minWidth: 0,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 5, flexWrap: 'wrap' }}>
        {icon}
        <span className="iop-stat-label">{label}</span>
      </div>
      <span className="iop-stat-value" style={{ color: value === '—' ? '#C8D4E0' : C.text }}>
        {value}
      </span>

      <style>{`
        .iop-stat-label {
          font-size: 10px;
          font-weight: 700;
          color: ${C.hint};
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }
        .iop-stat-value {
          font-size: 15px;
          font-weight: 900;
        }
        @media (max-width: 480px) {
          .iop-stat-label { font-size: 9px; }
          .iop-stat-value { font-size: 13px; }
        }
      `}</style>
    </div>
  );
}

// ── IOP 內部 sub-tab 列 ───────────────────────────────────────────────────────
function IOPSubTabBar({
  active,
  onChange,
}: {
  active: IOPSubTab;
  onChange: (t: IOPSubTab) => void;
}) {
  const tabs: { id: IOPSubTab; label: React.ReactNode; icon: React.ReactNode }[] = [
    { id: 'spatial-pm25', label: <>PM<sub style={{ fontSize: '0.72em' }}>2.5</sub> 空間推估</>, icon: <Map size={14} strokeWidth={2} /> },
    { id: 'wind-lidar',   label: 'Wind Lidar 風光達', icon: <Wind size={14} strokeWidth={2} /> },
    { id: 'mpl',          label: 'miniMPL 光達',       icon: <ScanLine size={14} strokeWidth={2} /> },
    { id: 'uas',          label: 'UAS 垂直剖面',        icon: <Plane size={14} strokeWidth={2} /> },
    { id: 'vocs',         label: 'VOCs 採樣',          icon: <FlaskConical size={14} strokeWidth={2} /> },
    { id: 'aerosol',      label: '氣膠化學',            icon: <Atom size={14} strokeWidth={2} /> },
    { id: 'lcs',          label: '微型感測器',          icon: <Radio size={14} strokeWidth={2} /> },
    { id: 'hg',           label: '大氣汞',              icon: <Droplets size={14} strokeWidth={2} /> },
  ];

  return (
    <div
      style={{
        display: 'flex', gap: 6, padding: '5px',
        background: 'rgba(255,255,255,0.70)',
        borderRadius: 999,
        border: `1px solid ${C.primaryBorder}`,
        boxShadow: C.glassShadow,
        width: 'fit-content',
        maxWidth: '100%',
        overflowX: 'auto',
      }}
    >
      {tabs.map((tab) => {
        const isActive = active === tab.id;
        return (
          <button
            key={tab.id}
            onClick={() => onChange(tab.id)}
            style={{
              display: 'flex', alignItems: 'center', gap: 7, flexShrink: 0, whiteSpace: 'nowrap',
              padding: '7px 18px', borderRadius: 999, border: 'none',
              cursor: 'pointer', fontSize: 12,
              fontWeight: isActive ? 800 : 600,
              color: isActive ? '#fff' : C.muted,
              background: isActive ? C.primary : 'transparent',
              boxShadow: isActive ? '0 2px 10px rgba(72,149,236,0.30)' : 'none',
              transition: 'all 0.18s', fontFamily: 'inherit',
            }}
            aria-pressed={isActive}
          >
            {tab.icon}
            {tab.label}
          </button>
        );
      })}
    </div>
  );
}

// ── Expand 動畫容器 ───────────────────────────────────────────────────────────
// 使用 CSS keyframes via <style> + className，避免 JS 動畫庫依賴
function ExpandPanel({ children }: { children: React.ReactNode }) {
  return (
    <>
      <style>{`
        @keyframes iop-expand {
          from {
            opacity: 0;
            transform: scale(0.97) translateY(12px);
          }
          to {
            opacity: 1;
            transform: scale(1) translateY(0);
          }
        }
        .iop-expand-panel {
          animation: iop-expand 0.32s cubic-bezier(0.34, 1.40, 0.64, 1) both;
          transform-origin: top center;
        }
      `}</style>
      <div className="iop-expand-panel">{children}</div>
    </>
  );
}

// ── 主元件 ────────────────────────────────────────────────────────────────────
/**
 * onDetailChange：進入／離開某個 IOP 的詳細頁時通知外層
 * （事件紀錄頁用來在看 IOP 詳細資料時隱藏上半部的高污染事件）
 */
export default function IOPView({ onDetailChange }: { onDetailChange?: (open: boolean) => void } = {}) {
  return (
    <Suspense fallback={null}>
      <IOPViewInner onDetailChange={onDetailChange} />
    </Suspense>
  );
}

function IOPViewInner({ onDetailChange }: { onDetailChange?: (open: boolean) => void }) {
  const searchParams = useSearchParams();
  const router = useRouter();
  const [iops, setIops]               = useState<IOPSummary[]>([]);
  const [stations, setStations]       = useState<StationInfo[]>([]);
  const [selectedIop, setSelectedIop] = useState<IOPSummary | null>(null);
  const [subTab, setSubTab]           = useState<IOPSubTab>('wind-lidar');
  const [loading, setLoading]         = useState(true);
  const [error, setError]             = useState<string | null>(null);
  const mountedRef = useRef(true);
  const restoredRef = useRef(false);
  const stationsFetchedRef = useRef(false);  // 避免重複 prefetch

  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  useEffect(() => {
    onDetailChange?.(selectedIop !== null);
  }, [selectedIop, onDetailChange]);

  // 只打 fetchIOPs()，不等 fetchStations()，頁面立刻顯示
  useEffect(() => {
    setLoading(true);
    fetchIOPs()
      .then((iopData) => {
        if (!mountedRef.current) return;
        setIops(iopData);

        // 從 URL query 恢復 state（由 instruments 頁面返回時帶入）
        if (!restoredRef.current) {
          restoredRef.current = true;
          const fromIop    = searchParams.get('iop');
          const fromSubtab = searchParams.get('subtab') as IOPSubTab | null;
          if (fromIop) {
            const match = iopData.find((i) => i.iop_id === fromIop);
            if (match) {
              setSelectedIop(match);
              setSubTab(fromSubtab ?? 'wind-lidar');
              // 從 URL 直接進入 IOP 詳細頁，立刻 prefetch stations
              triggerStationsPrefetch();
            }
          }
        }
      })
      .catch((err: Error) => {
        if (!mountedRef.current) return;
        setError(err.message);
      })
      .finally(() => {
        if (mountedRef.current) setLoading(false);
      });
  }, []);  // eslint-disable-line react-hooks/exhaustive-deps

  // prefetch stations（只跑一次）
  const triggerStationsPrefetch = () => {
    if (stationsFetchedRef.current) return;
    stationsFetchedRef.current = true;
    fetchStations()
      .then((data) => {
        if (!mountedRef.current) return;
        setStations(data);
      })
      .catch(() => {
        // prefetch 失敗靜默忽略，IOPWindLidar 收到 null 會自己處理
        stationsFetchedRef.current = false;  // 允許重試
      });
  };

  const handleSelectIop = (iop: IOPSummary) => {
    setSelectedIop(iop);
    setSubTab('spatial-pm25');
    triggerStationsPrefetch();  // 點進 IOP 時立刻在背景取 stations
  };

  const handleBack = () => {
    setSelectedIop(null);
  };

  if (loading) {
    return (
      <div style={{ padding: '60px 24px', textAlign: 'center', color: C.hint,
        fontSize: 14, fontWeight: 600, background: '#fff', borderRadius: 16,
        boxShadow: C.glassShadow }}>
        載入中…
      </div>
    );
  }

  if (error) {
    return (
      <div style={{ padding: '40px 24px', textAlign: 'center', color: '#c0392b',
        background: 'rgba(192,57,43,0.07)', borderRadius: 16, fontSize: 14, fontWeight: 600 }}>
        ⚠ {error}
      </div>
    );
  }

  const stationInfo = stations[0] ?? null;

  // ── IOP 選擇層 ─────────────────────────────────────────────────────────────
  if (!selectedIop) {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 24 }}>
        {/* 標題（統一樣式：圖標 + 大標 + 副標） */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <div
            style={{
              width: 40, height: 40, borderRadius: 12, flexShrink: 0,
              background: C.primaryAlpha, border: `1px solid ${C.primaryBorder}`,
              display: 'flex', alignItems: 'center', justifyContent: 'center',
            }}
          >
            <Microscope size={20} color={C.primary} strokeWidth={2} />
          </div>
          <div>
            <h1 style={{ margin: 0, fontSize: 22, fontWeight: 900, color: C.primary, lineHeight: 1.2 }}>
              IOP 密集觀測
            </h1>
          </div>
          <button
            className="iop-instruments-btn"
            onClick={() => router.push('/instruments?from=events')}
            title="查看介紹 →"
          >
            <span className="iop-instruments-btn-label">儀器介紹？</span>
            <span className="iop-instruments-btn-hover-text">查看介紹 →</span>
          </button>
        </div>

        <style>{`
          .iop-instruments-btn {
            position: relative;
            display: inline-flex;
            align-items: center;
            gap: 5px;
            padding: 4px 11px;
            border-radius: 999px;
            border: 1.5px solid ${C.primaryBorder};
            background: rgba(255,255,255,0.80);
            color: ${C.muted};
            font-size: 11px;
            font-weight: 700;
            font-family: inherit;
            cursor: pointer;
            white-space: nowrap;
            overflow: hidden;
            transition: color 0.22s, border-color 0.22s, background 0.22s, box-shadow 0.22s;
            box-shadow: 0 1px 6px rgba(72,149,236,0.10);
            flex-shrink: 0;
          }
          .iop-instruments-btn-label {
            transition: opacity 0.2s, transform 0.2s;
          }
          .iop-instruments-btn-hover-text {
            position: absolute;
            left: 50%; top: 50%;
            transform: translate(-50%, -50%) translateY(6px);
            opacity: 0;
            color: #fff;
            font-size: 11px;
            font-weight: 700;
            white-space: nowrap;
            pointer-events: none;
            transition: opacity 0.2s, transform 0.2s;
          }
          .iop-instruments-btn:hover {
            background: ${C.primary};
            border-color: ${C.primary};
            color: #fff;
            box-shadow: 0 3px 14px rgba(72,149,236,0.35);
          }
          .iop-instruments-btn:hover .iop-instruments-btn-label {
            opacity: 0;
            transform: translateY(-6px);
          }
          .iop-instruments-btn:hover .iop-instruments-btn-hover-text {
            opacity: 1;
            transform: translate(-50%, -50%) translateY(0);
          }
          .iop-instruments-btn:active { transform: scale(0.96); }
        `}</style>

        {/* IOP 卡片（一行兩欄，橫向；小螢幕單欄）*/}
        <div className="iop-card-grid">
          {iops.map((iop) => (
            <IOPCard
              key={iop.iop_id}
              iop={iop}
              onClick={() => handleSelectIop(iop)}
            />
          ))}
        </div>

        <style>{`
          .iop-card-grid {
            display: flex;
            gap: 20px;
            flex-wrap: nowrap;
          }
          /* 橫向時等分寬度 */
          .iop-card-grid > * {
            flex: 1 1 0;
            min-width: 0;
            width: 0;          /* 強制等分，防止內容撐開 */
          }
          @media (max-width: 780px) {
            .iop-card-grid {
              flex-direction: column;
            }
            /* 縱向時自然高度，佔滿寬度 */
            .iop-card-grid > * {
              flex: none;
              width: 100%;
            }
          }
        `}</style>
      </div>
    );
  }

  // ── IOP 詳細層（expand 動畫） ──────────────────────────────────────────────
  const startZH = formatDateZH(selectedIop.start_date);
  const endZH   = formatDateZH(selectedIop.end_date);

  return (
    <ExpandPanel>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>

        {/* 返回 + 標題列（統一樣式） */}
        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 14 }}>
          <button
            onClick={handleBack}
            style={{
              display: 'flex', alignItems: 'center', gap: 6,
              padding: '8px 16px', borderRadius: 999,
              border: `1px solid ${C.primaryBorder}`,
              background: '#fff',
              color: C.muted, fontSize: 12, fontWeight: 700,
              cursor: 'pointer', fontFamily: 'inherit',
              boxShadow: C.glassShadow, transition: 'all 0.15s',
              flexShrink: 0, marginTop: 2,
            }}
            aria-label="返回 IOP 選擇"
          >
            <ChevronLeft size={14} strokeWidth={2.5} />
            返回
          </button>

          {/* 圖標 + 標題（選擇頁有圖標，詳細頁簡化只保留文字） */}
          <div style={{ display: 'flex', alignItems: 'center', gap: 12, flex: 1 }}>
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                <h1 style={{ margin: 0, fontSize: 22, fontWeight: 900, color: C.primary, lineHeight: 1.2 }}>
                  {selectedIop.iop_name}
                </h1>
                <span
                  style={{
                    fontSize: 12, fontWeight: 700, color: C.hint,
                    padding: '3px 10px', borderRadius: 999,
                    background: C.primaryAlpha, border: `1px solid ${C.primaryBorder}`,
                    whiteSpace: 'nowrap',
                  }}
                >
                  {startZH} – {endZH}
                </span>
              </div>
              <p style={{ margin: '3px 0 0', fontSize: 12, color: C.hint }}>
                {selectedIop.description}
              </p>
            </div>
          </div>
        </div>

        {/* Sub-tab 切換 */}
        <IOPSubTabBar active={subTab} onChange={setSubTab} />

        {/* Sub-tab 內容 */}
        <div>
          {subTab === 'spatial-pm25' && (
            <IOPSpatialPM25 iopId={selectedIop.iop_id} />
          )}
          {subTab === 'wind-lidar' && (
            <IOPWindLidar
              stationInfo={stationInfo}
              iopId={selectedIop.iop_id}
              iopStart={selectedIop.start_date}
              iopEnd={selectedIop.end_date}
            />
          )}
          {subTab === 'vocs' && (
            <IOPVocsTable
              iopId={selectedIop.iop_id}
              iopStart={selectedIop.start_date}
              iopEnd={selectedIop.end_date}
            />
          )}
          {subTab === 'aerosol' && (
            <IOPAerosolTable
              iopId={selectedIop.iop_id}
              iopStart={selectedIop.start_date}
              iopEnd={selectedIop.end_date}
            />
          )}
          {subTab === 'lcs' && (
            <IOPLcsTable
              iopId={selectedIop.iop_id}
              iopStart={selectedIop.start_date}
              iopEnd={selectedIop.end_date}
            />
          )}
          {subTab === 'hg' && (
            <IOPHgTable
              iopId={selectedIop.iop_id}
              iopStart={selectedIop.start_date}
              iopEnd={selectedIop.end_date}
            />
          )}
          {subTab === 'uas' && (
            <IOPUASView
              iopId={selectedIop.iop_id}
              iopStart={selectedIop.start_date}
              iopEnd={selectedIop.end_date}
            />
          )}
          {subTab === 'mpl' && (
            <IOPMpl
              iopId={selectedIop.iop_id}
              iopStart={selectedIop.start_date}
              iopEnd={selectedIop.end_date}
            />
          )}
        </div>
      </div>
    </ExpandPanel>
  );
}
