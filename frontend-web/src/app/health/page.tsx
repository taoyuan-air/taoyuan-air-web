'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { MapPin } from 'lucide-react';
import type { MoeStationData } from '@shared/api/moe';
import {
  EPA_STATION_TO_DISTRICT,
  findNearestDistrict,
} from '@shared/constants/districts';
import { useAuth } from '@/lib/auth-context';
import { getAqiLevel } from '@/lib/health/aqiUtils';
import { AqiGauge } from '@/components/shared/AqiGauge';
import { Disclaimer } from '@/components/health/Disclaimer';
import { OFFICIAL_LEVEL_TEXT } from '@shared/constants/officialText';
import { AQI_LEVELS } from '@shared/constants/airHealth';
import { API_BASE } from '@/lib/apiBase';
import TaoyuanSVGMap from '@/components/map/TaoyuanSVGMap';
import { AuthGuard } from '@/components/auth/AuthGuard';

/* ── fetch ───────────────────────────────────────────── */
const fetchMoeStations = (): Promise<MoeStationData[]> =>
  fetch(`${API_BASE}/moe`)
    .then((r) => r.json())
    .then((res) => res.data);

/* ── 設計 token ───────────────────────────────────────── */
const C = {
  primary:       '#4895EC',
  primaryAlpha:  'rgba(72,149,236,0.12)',
  primaryBorder: 'rgba(72,149,236,0.30)',
  glass:         'rgba(255,255,255,0.52)',
  glassBorder:   'rgba(255,255,255,0.72)',
  glassShadow:   '0 4px 16px rgba(30,58,95,0.10)',
  text:          '#0F1D3A',
  muted:         '#4A6080',
  hint:          '#7A9AC0',
};



/* ── 污染物名稱 JSX（供等級列使用） ─────────────────── */
const POLLUTANT_NAME_JSX: Record<PollutantKey, React.ReactNode> = {
  'PM2.5': <><span style={{ fontSize: 12, fontWeight: 800 }}>PM</span><sub style={{ fontSize: 8, fontWeight: 700 }}>2.5</sub></>,
  'PM10':  <><span style={{ fontSize: 12, fontWeight: 800 }}>PM</span><sub style={{ fontSize: 8, fontWeight: 700 }}>10</sub></>,
  'O₃':   <><span style={{ fontSize: 12, fontWeight: 800 }}>O</span><sub style={{ fontSize: 8, fontWeight: 700 }}>3</sub></>,
  'NO₂':  <><span style={{ fontSize: 12, fontWeight: 800 }}>NO</span><sub style={{ fontSize: 8, fontWeight: 700 }}>2</sub></>,
  'SO₂':  <><span style={{ fontSize: 12, fontWeight: 800 }}>SO</span><sub style={{ fontSize: 8, fontWeight: 700 }}>2</sub></>,
  'CO':   <span style={{ fontSize: 12, fontWeight: 800 }}>CO</span>,
};

/* ── 污染物六等級判斷（對齊 AQI 標準色） ────────────── */
function getPollutantStatus(key: PollutantKey, value: number): { status: string; color: string } {
  const table: Record<PollutantKey, Array<[number, number]>> = {
    'PM2.5': [[0,12.4],[12.5,30.4],[30.5,50.4],[50.5,125.4],[125.5,225.4],[225.5,500]],
    'PM10':  [[0,30],[31,75],[76,190],[191,354],[355,424],[425,604]],
    'O₃':   [[0,54],[55,70],[71,85],[86,105],[106,200],[201,604]],
    'NO₂':  [[0,21],[22,100],[101,360],[361,649],[650,1249],[1250,2049]],
    'SO₂':  [[0,8],[9,65],[66,160],[161,304],[305,604],[605,1004]],
    'CO':   [[0,4.4],[4.5,9.4],[9.5,12.4],[12.5,15.4],[15.5,30.4],[30.5,50.4]],
  };
  const ranges = table[key];
  for (let i = 0; i < ranges.length; i++) {
    if (value <= ranges[i][1]) return { status: AQI_LEVELS[i].label, color: AQI_LEVELS[i].hex };
  }
  const last = AQI_LEVELS[AQI_LEVELS.length - 1];
  return { status: last.label, color: last.hex };
}

/* ── 污染物定義 ──────────────────────────────────────── */
type PollutantKey = 'PM2.5' | 'PM10' | 'O₃' | 'NO₂' | 'SO₂' | 'CO';

const POLLUTANT_KEYS: PollutantKey[] = ['PM2.5', 'O₃', 'PM10', 'NO₂', 'SO₂', 'CO'];

/* ── Tooltip（共用，藍色主題，含動畫 + 修正三角形） ─── */
function Tooltip({ children, borderColor }: { children: React.ReactNode; borderColor?: string }) {
  const bc = borderColor ?? C.primaryBorder;
  return (
    <div style={{
      position: 'absolute',
      bottom: 'calc(100% + 7px)',
      left: '50%',
      transform: 'translateX(-50%)',
      backgroundColor: '#EBF3FE',
      border: `1px solid ${bc}`,
      color: C.text,
      borderRadius: 8,
      padding: '5px 10px',
      fontSize: 11,
      fontWeight: 600,
      whiteSpace: 'nowrap',
      zIndex: 100,
      pointerEvents: 'none',
      boxShadow: '0 4px 12px rgba(72,149,236,0.18)',
      animation: 'tooltipPop 0.15s ease',
    }}>
      {children}
      {/* 三角：外層（邊框色）+ 內層（填色），修正沒有邊框的問題 */}
      <span style={{
        position: 'absolute', top: '100%', left: '50%',
        transform: 'translateX(-50%)',
        borderLeft: '6px solid transparent',
        borderRight: '6px solid transparent',
        borderTop: `6px solid ${bc}`,
      }} />
      <span style={{
        position: 'absolute', top: 'calc(100% - 1px)', left: '50%',
        transform: 'translateX(-50%)',
        borderLeft: '5px solid transparent',
        borderRight: '5px solid transparent',
        borderTop: '5px solid #EBF3FE',
      }} />
    </div>
  );
}

/* ── AQI 色票選擇器 ───────────────────────────────────── */
function AqiLevelPicker({
  activeLevelId, selectedLevelId, onSelect,
}: {
  activeLevelId: number;
  selectedLevelId: number;
  onSelect: (id: number) => void;
}) {
  const [tooltipId, setTooltipId] = useState<number | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const show = (id: number) => { if (timerRef.current) clearTimeout(timerRef.current); setTooltipId(id); };
  const hide = () => { timerRef.current = setTimeout(() => setTooltipId(null), 100); };

  return (
    <>
      <style>{`@keyframes tooltipPop { from { opacity:0; transform:translateX(-50%) translateY(4px); } to { opacity:1; transform:translateX(-50%) translateY(0); } }`}</style>
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
        {AQI_LEVELS.map((l) => {
          const isActive   = l.id === activeLevelId;
          const isSelected = l.id === selectedLevelId;
          const showTip    = tooltipId === l.id;
          return (
            <div key={l.id} style={{ position: 'relative' }}>
              <button
                onClick={() => onSelect(l.id)}
                onMouseEnter={() => show(l.id)}
                onMouseLeave={hide}
                style={{
                  display: 'flex', alignItems: 'center', gap: 5,
                  padding: '5px 10px', borderRadius: 99,
                  border: isSelected ? `2px solid ${l.hex}` : '2px solid transparent',
                  backgroundColor: isSelected ? `${l.hex}22` : `${l.hex}11`,
                  cursor: 'pointer', outline: 'none',
                  transition: 'all 0.2s ease',
                  boxShadow: isSelected ? `0 0 0 3px ${l.hex}30` : 'none',
                  transform: isSelected ? 'scale(1.05)' : 'scale(1)',
                }}
              >
                {isSelected && (
                  <span style={{ width: 9, height: 9, borderRadius: '50%', backgroundColor: l.hex, flexShrink: 0 }} />
                )}
                <span style={{
                  fontSize: 12, fontWeight: isSelected ? 800 : 600,
                  color: isSelected ? l.hex : C.hint, whiteSpace: 'nowrap',
                }}>
                  {isActive ? `${l.label} ·NOW` : l.label}
                </span>
              </button>

              {showTip && (
                <Tooltip>
                  <span style={{ color: l.hex, fontWeight: 800 }}>{l.colorName}</span>
                  <span style={{ color: C.muted }}>　AQI {l.min}–{l.max}</span>
                </Tooltip>
              )}
            </div>
          );
        })}
      </div>
    </>
  );
}

/* ── 活動建議欄 ───────────────────────────────────────── */
function AdviceColumn({ title, items, highlight, levelHex, showBadge }: {
  title: string; items: string[];
  highlight: boolean; levelHex: string; showBadge: boolean;
}) {
  return (
    <div style={{
      flex: 1, padding: '14px 16px', borderRadius: 16,
      backgroundColor: 'rgba(255,255,255,0.65)',
      border: `1.5px solid ${highlight ? levelHex + '88' : C.glassBorder}`,
      boxShadow: highlight ? `0 0 0 3px ${levelHex}22` : 'none',
      display: 'flex', flexDirection: 'column', gap: 8,
    }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
        <span style={{ fontSize: 12, fontWeight: 700, color: C.text }}>{title}</span>
        {highlight && showBadge && (
          <span style={{
            fontSize: 10, fontWeight: 700, color: C.primary, letterSpacing: 0.3,
            backgroundColor: C.primaryAlpha, padding: '2px 8px', borderRadius: 99,
          }}>依您的設定</span>
        )}
      </div>
      {items.map((line, i) => {
        const text   = line.replace(/^\d+[.\s]\s*/, '');
        const hasNum = /^\d+[.\s]/.test(line);
        return (
          <div key={i} style={{ display: 'flex', gap: 7, alignItems: 'flex-start' }}>
            {hasNum && (
              <span style={{
                flexShrink: 0, width: 17, height: 17, borderRadius: '50%',
                backgroundColor: `${levelHex}22`, border: `1.2px solid ${levelHex}66`,
                color: levelHex, fontSize: 10, fontWeight: 800,
                display: 'flex', alignItems: 'center', justifyContent: 'center', marginTop: 2,
              }}>{i + 1}</span>
            )}
            <p style={{ fontSize: 11.5, lineHeight: 1.75, color: C.text, margin: 0 }}>{text}</p>
          </div>
        );
      })}
    </div>
  );
}

/* ═══════════════════════════════════════════════════════ */
export default function HealthPage() {
  const { user } = useAuth();

  const [district,       setDistrict]       = useState('中壢區');
  const [allStations,    setAllStations]    = useState<MoeStationData[]>([]);
  const [stationsLoaded, setStationsLoaded] = useState(false);
  const [isMobile,       setIsMobile]       = useState(false);
  const [previewLevelId, setPreviewLevelId] = useState<number | null>(null);
  const [aqiBoxHeight,   setAqiBoxHeight]   = useState<number | undefined>(undefined);
  const aqiBoxRef = useRef<HTMLDivElement>(null);
  const maxHeightRef = useRef(0);

  useEffect(() => {
    const check = () => setIsMobile(window.innerWidth < 1000);
    check();
    window.addEventListener('resize', check);
    return () => window.removeEventListener('resize', check);
  }, []);

  useEffect(() => {
    if (!navigator.geolocation) return;
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const nearest = findNearestDistrict(pos.coords.latitude, pos.coords.longitude);
        setDistrict(nearest);
      },
      () => undefined,
      { enableHighAccuracy: false, timeout: 5000, maximumAge: 300000 },
    );
  }, []);

  useEffect(() => {
    fetchMoeStations().then((data) => {
      setAllStations(data);
      setStationsLoaded(true);
    }).catch(() => setStationsLoaded(true));
  }, []);

  /* ── AQI 計算 ───────────────────────────────────────── */
  const remoteMetrics = useMemo(() => {
    if (!allStations.length) return null;
    const sitename = Object.entries(EPA_STATION_TO_DISTRICT)
      .find(([, d]) => d === district)?.[0];
    if (!sitename) return null;
    const station = allStations.find((s) => s.sitename === sitename);
    if (!station) return null;
    return { district, aqi: station.aqi };
  }, [district, allStations]);

  const live = remoteMetrics?.district === district ? remoteMetrics : null;
  const aqi  = live?.aqi ?? 0;
  const hasData = stationsLoaded && live !== null;

  const level = useMemo(() => getAqiLevel(aqi), [aqi]);
  useEffect(() => { setPreviewLevelId(null); }, [district]);

  const activeLevelId    = level?.id ?? 1;
  const displayLevelId   = previewLevelId ?? activeLevelId;
  const displayLevel     = AQI_LEVELS.find((l) => l.id === displayLevelId);
  const displayLevelText = OFFICIAL_LEVEL_TEXT.find((t) => t.levelId === displayLevelId);
  const isSensitive      = (user?.sensitivity ?? '一般民眾') === '敏感族群';

  /* 每次 level 切換後量測高度，記錄最大值並鎖定 */
  useEffect(() => {
    if (isMobile) return;
    const el = aqiBoxRef.current;
    if (!el) return;
    
    // 使用 requestAnimationFrame 確保 DOM 完全渲染後再測量
    requestAnimationFrame(() => {
      el.style.height = 'auto';
      const h = el.offsetHeight;
      if (h > maxHeightRef.current) {
        maxHeightRef.current = h;
        setAqiBoxHeight(h);
      } else {
        el.style.height = `${maxHeightRef.current}px`;
      }
    });
  }, [displayLevelId, isMobile, hasData]);

  /* ── 污染物數值 ──────────────────────────────────────── */
  const liveStation = useMemo(() => {
    if (!allStations.length) return null;
    const sitename = Object.entries(EPA_STATION_TO_DISTRICT)
      .find(([, d]) => d === district)?.[0];
    return allStations.find((s) => s.sitename === sitename) ?? null;
  }, [district, allStations]);

  const pollutantValues: Record<PollutantKey, number | null> = {
    'PM2.5': liveStation ? liveStation.pm25 : null,
    'PM10':  liveStation ? liveStation.pm10 : null,
    'O₃':   liveStation ? liveStation.o3   : null,
    'NO₂':  liveStation ? liveStation.no2  : null,
    'SO₂':  liveStation ? liveStation.so2  : null,
    'CO':   liveStation ? liveStation.co   : null,
  };

  /* ── AQI 資訊框 ──────────────────────────────────────── */
  const mapHeight   = isMobile ? 'min(100vw, 420px)' : (aqiBoxHeight ? `${aqiBoxHeight}px` : 'min(60vh, 540px)');
  const aqiHeight   = isMobile ? undefined : (aqiBoxHeight ?? undefined);

  const renderRight = () => (
    <div ref={aqiBoxRef} style={{
      display: 'flex', flexDirection: 'column', gap: 20,
      backgroundColor: C.glass,
      border: `1px solid ${C.glassBorder}`,
      borderRadius: 20,
      boxShadow: C.glassShadow,
      padding: '24px 20px',
      flex: 1, minWidth: isMobile ? 0 : 280,
      alignSelf: isMobile ? 'auto' : 'stretch',
      height: aqiHeight,
      minHeight: isMobile ? 'auto' : undefined,
    }}>
      {/* 小標題 */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 9, minHeight: 16, marginBottom: 8 }}>
        <div style={{
          width: 3, height: 16, flexShrink: 0, borderRadius: 2,
          backgroundColor: C.primary, boxShadow: `0 0 8px ${C.primaryBorder}`,
        }} />
        <span style={{ fontSize: 14, fontWeight: 800, color: C.text }}>AQI 空氣品質指標</span>
      </div>

      {/* 地區名 + 等級標籤 */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
          <MapPin size={18} color={C.primary} strokeWidth={2.5} />
          <span style={{ fontSize: 24, fontWeight: 800, color: C.primary }}>{district}</span>
        </div>
        {hasData && level && (
          <span style={{
            fontSize: 14, fontWeight: 700, padding: '5px 14px', borderRadius: 99,
            backgroundColor: level.hex, color: '#fff',
          }}>
            {level.label}
          </span>
        )}
        {stationsLoaded && !hasData && (
          <span style={{
            fontSize: 13, fontWeight: 600, padding: '5px 14px', borderRadius: 99,
            backgroundColor: 'rgba(120,140,160,0.12)',
            border: '1px solid rgba(120,140,160,0.25)',
            color: C.hint,
          }}>
            目前無資料
          </span>
        )}
      </div>

      {/* 無資料提示 */}
      {stationsLoaded && !hasData && (
        <div style={{
          display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center',
          gap: 10, padding: '40px 20px', borderRadius: 16,
          backgroundColor: 'rgba(120,140,160,0.06)',
          border: '1px dashed rgba(120,140,160,0.25)',
          color: C.hint, textAlign: 'center',
        }}>
          <span style={{ fontSize: 32 }}>—</span>
          <span style={{ fontSize: 14, fontWeight: 700 }}>目前無資料</span>
          <span style={{ fontSize: 12 }}>此區域暫無空氣品質監測資料，請稍後再試或選擇其他區域</span>
        </div>
      )}

      {/* 有資料時才顯示以下內容 */}
      {hasData && (<>

      {/* 第一排：圓環 ｜ 色票 + 健康影響 */}
      <div style={{
        display: 'flex',
        flexDirection: isMobile ? 'column' : 'row',
        gap: isMobile ? 20 : 24,
        alignItems: isMobile ? 'stretch' : 'flex-start',
        marginTop: 12,
      }}>
        {/* 圓環 */}
        <div style={{ flexShrink: 0 }}>
          <AqiGauge
            key={`${district}-${aqi}`}
            aqi={aqi}
            animationKey={`${district}-${aqi}`}
            size={190}
          />
        </div>

        {/* 間隔 */}
        <div style={{
          width: isMobile ? '100%' : 1, height: isMobile ? 1 : 'auto',
          alignSelf: 'stretch', flexShrink: 0,
        }} />

        {/* 色票 + 健康影響 */}
        <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 12 }}>
          <AqiLevelPicker
            activeLevelId={activeLevelId}
            selectedLevelId={displayLevelId}
            onSelect={(id) => setPreviewLevelId(id === activeLevelId ? null : id)}
          />

          {/* 等級資訊列 */}
          <div style={{
            display: 'flex', alignItems: 'center', justifyContent: 'space-between',
            padding: '8px 14px', borderRadius: 10, minHeight: 38, marginTop: 4,
            backgroundColor: `${displayLevel?.hex}18`,
            border: `1px ${previewLevelId !== null && previewLevelId !== activeLevelId ? 'dashed' : 'solid'} ${displayLevel?.hex}66`,
            transition: 'all 0.3s ease',
          }}>
            <span style={{ fontSize: 13, color: C.muted }}>
              <strong style={{ color: displayLevel?.hex }}>{displayLevel?.label}</strong>
              　AQI {displayLevel?.min}–{displayLevel?.max}
            </span>
            {previewLevelId !== null && previewLevelId !== activeLevelId ? (
              <button onClick={() => setPreviewLevelId(null)} style={{
                fontSize: 11, color: C.hint, background: 'none', border: 'none',
                cursor: 'pointer', padding: '2px 8px', borderRadius: 4, flexShrink: 0,
              }}>回到當前</button>
            ) : (
              <span style={{ fontSize: 11, padding: '2px 8px', flexShrink: 0, visibility: 'hidden' }}>回到當前</span>
            )}
          </div>

          {/* 人體健康影響 */}
          <div style={{
            padding: '14px 16px', borderRadius: 12, marginTop: 2,
            backgroundColor: displayLevel ? `${displayLevel.hex}18` : 'rgba(30,58,95,0.04)',
            border: `1px solid ${displayLevel ? displayLevel.hex + '44' : C.glassBorder}`,
            transition: 'all 0.3s ease',
          }}>
            <p style={{ fontSize: 12, fontWeight: 700, color: C.hint, margin: '0 0 6px', letterSpacing: 0.5 }}>
              人體健康影響
            </p>
            <p style={{ fontSize: 14, lineHeight: 1.8, color: C.text, margin: 0 }}>
              {displayLevelText?.healthImpact ?? '—'}
            </p>
          </div>
        </div>
      </div>

      <div style={{ height: 1, backgroundColor: 'rgba(30,58,95,0.08)' }} />

      {/* 活動建議 */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <span style={{ fontSize: 13, fontWeight: 700, color: C.hint, letterSpacing: 0.5 }}>活動建議</span>
        <div style={{ display: 'flex', gap: 12, flexDirection: isMobile ? 'column' : 'row' }}>
          <AdviceColumn
            title="一般民眾活動建議"
            items={displayLevelText?.generalAdvice ?? ['—']}
            highlight={!isSensitive}
            levelHex={displayLevel?.hex ?? C.primary}
            showBadge={false}
          />
          <AdviceColumn
            title="敏感性族群活動建議"
            items={displayLevelText?.sensitiveAdvice ?? ['—']}
            highlight={isSensitive}
            levelHex={displayLevel?.hex ?? C.primary}
            showBadge={true}
          />
        </div>
      </div>

      {/* 污染物等級列 */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        <span style={{ fontSize: 13, fontWeight: 700, color: C.hint, letterSpacing: 0.5 }}>污染物等級</span>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
          {POLLUTANT_KEYS.map((key) => {
            const { status, color } = getPollutantStatus(key, pollutantValues[key] ?? 0);
            return (
              <div key={key} style={{
                display: 'flex', alignItems: 'center', gap: 5,
                padding: '5px 10px', borderRadius: 99,
                backgroundColor: `${color}18`,
                border: `1px solid ${color}55`,
              }}>
                <span style={{ fontSize: 12, fontWeight: 700, color: C.muted, lineHeight: 1 }}>
                  {POLLUTANT_NAME_JSX[key]}
                </span>
                <span style={{ fontSize: 11, fontWeight: 700, color, lineHeight: 1 }}>
                  {status}
                </span>
              </div>
            );
          })}
        </div>
      </div>

      <div style={{ height: 1, backgroundColor: 'rgba(30,58,95,0.08)' }} />

      {/* 資料來源 */}
      <div>
        <p style={{ fontSize: 12, fontWeight: 700, color: C.hint, letterSpacing: 0.4, margin: '0 0 8px' }}>官方出處</p>
        <div style={{ display: 'flex', flexDirection: 'column' }}>
          <a
            href="https://airtw.moenv.gov.tw/CHT/Information/Standard/AirQualityIndicatorNew.aspx"
            target="_blank"
            rel="noopener noreferrer"
            style={{ fontSize: 12, color: C.primary, textDecoration: 'none', fontWeight: 600 }}
          >
            環境部空氣品質監測網-空氣品質指標
          </a>
          <span style={{ fontSize: 11, color: C.hint }}>資料核對日 2026-11-21</span>
        </div>
      </div>
      {/* 免責聲明 */}
      <div style={{ maxWidth: isMobile ? '100%' : 760 }}>
        <Disclaimer variant="short" />
      </div>
      </>)}

    </div>
  );

  /* ── 地圖欄 ───────────────────────────────────────────── */
  const renderLeft = () => (
    <div style={{
      display: 'flex', flexDirection: 'column', alignItems: 'center',
      flexShrink: 0, flexGrow: 0,
      width: isMobile ? '100%' : 'min(44%, 520px)',
      minWidth: isMobile ? 'unset' : 280,
      position: 'relative',
    }}>
      <div style={{
        width: '100%', height: mapHeight,
        overflow: 'hidden', position: 'relative',
      }}>
        <TaoyuanSVGMap selectedDistrict={district} onSelectDistrict={setDistrict} />
        <button type="button" style={{
          position: 'absolute', left: isMobile ? 12 : 20, bottom: isMobile ? 12 : 16,
          display: 'inline-flex', alignItems: 'center', gap: 8,
          border: `1px solid ${C.primary}`, borderRadius: 999,
          padding: isMobile ? '8px 14px' : '10px 18px',
          background: '#EBF3FE', color: C.primary,
          fontSize: isMobile ? 13 : 15, fontWeight: 800,
          whiteSpace: 'nowrap', cursor: 'default',
          pointerEvents: 'none', userSelect: 'none',
        }}>
          點選查看區域詳情
          <MapPin size={15} strokeWidth={2.5} />
          {district}
        </button>
      </div>
    </div>
  );

  /* ── 完整版面 ──────────────────────────────────────────── */
  return (
    <AuthGuard>
      <style>{`@keyframes tooltipPop { from { opacity:0; transform:translateX(-50%) translateY(4px); } to { opacity:1; transform:translateX(-50%) translateY(0); } }`}</style>
      <div style={{ minHeight: '100vh', background: 'var(--app-bg-gradient)' }}>
        <div style={{
          padding: isMobile ? '20px 16px 80px' : '50px 40px 50px',
          display: 'flex', flexDirection: 'column', gap: 20,
        }}>
          {/* 地圖 + AQI */}
          <div style={{
            display: 'flex',
            flexDirection: isMobile ? 'column' : 'row',
            flexWrap: isMobile ? 'nowrap' : 'wrap',
            gap: 24,
            alignItems: isMobile ? 'stretch' : 'flex-start',
          }}>
            {renderLeft()}
            {renderRight()}
          </div>

          
        </div>
      </div>
    </AuthGuard>
  );
}
