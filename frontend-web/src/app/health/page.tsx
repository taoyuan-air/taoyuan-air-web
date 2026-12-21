'use client';

import { useEffect, useMemo, useRef, useState, useCallback } from 'react';
import { useRouter } from 'next/navigation';
import { MapPin, Pencil, Eye, CheckCircle, XCircle, PlusCircle, ChevronRight, Tag } from 'lucide-react';
import type { MoeStationData } from '@shared/api/moe';
import {
  EPA_STATION_TO_DISTRICT,
  findNearestDistrict,
} from '@shared/constants/districts';
import { useAuth } from '@/lib/auth-context';
import { canEditArticles } from '@/lib/auth-utils';
import { getAqiLevel } from '@/lib/health/aqiUtils';
import { AqiGauge } from '@/components/shared/AqiGauge';
import { Disclaimer } from '@/components/health/Disclaimer';
import { ArticleEditModal } from '@/components/health/ArticleEditModal';
import { OFFICIAL_LEVEL_TEXT } from '@shared/constants/officialText';
import { AQI_LEVELS } from '@shared/constants/airHealth';
import { API_BASE } from '@/lib/apiBase';
import { AuthGuard } from '@/components/auth/AuthGuard';
import { C } from '@shared/constants/theme';
import { articlesApi, ArticleCard, ArticleDetail } from '@/lib/api/articles';

/* ── fetch MOE ───────────────────────────────────────────── */
const fetchMoeStations = (): Promise<MoeStationData[]> =>
  fetch(`${API_BASE}/moe`)
    .then((r) => r.json())
    .then((res) => res.data);

/* ── 污染物定義 ──────────────────────────────────────────── */
type PollutantKey = 'PM2.5' | 'PM10' | 'O₃' | 'NO₂' | 'SO₂' | 'CO';
const POLLUTANT_KEYS: PollutantKey[] = ['PM2.5', 'O₃', 'PM10', 'NO₂', 'SO₂', 'CO'];

const POLLUTANT_NAME_JSX: Record<PollutantKey, React.ReactNode> = {
  'PM2.5': <><span style={{ fontSize: 12, fontWeight: 800 }}>PM</span><sub style={{ fontSize: 8, fontWeight: 700 }}>2.5</sub></>,
  'PM10':  <><span style={{ fontSize: 12, fontWeight: 800 }}>PM</span><sub style={{ fontSize: 8, fontWeight: 700 }}>10</sub></>,
  'O₃':   <><span style={{ fontSize: 12, fontWeight: 800 }}>O</span><sub style={{ fontSize: 8, fontWeight: 700 }}>3</sub></>,
  'NO₂':  <><span style={{ fontSize: 12, fontWeight: 800 }}>NO</span><sub style={{ fontSize: 8, fontWeight: 700 }}>2</sub></>,
  'SO₂':  <><span style={{ fontSize: 12, fontWeight: 800 }}>SO</span><sub style={{ fontSize: 8, fontWeight: 700 }}>2</sub></>,
  'CO':   <span style={{ fontSize: 12, fontWeight: 800 }}>CO</span>,
};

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

/* ── Tooltip ─────────────────────────────────────────────── */
function Tooltip({ children, borderColor }: { children: React.ReactNode; borderColor?: string }) {
  const bc = borderColor ?? C.primaryBorder;
  return (
    <div style={{
      position: 'absolute', bottom: 'calc(100% + 7px)', left: '50%',
      transform: 'translateX(-50%)', backgroundColor: '#EBF3FE',
      border: `1px solid ${bc}`, color: C.text, borderRadius: 8,
      padding: '5px 10px', fontSize: 11, fontWeight: 600, whiteSpace: 'nowrap',
      zIndex: 100, pointerEvents: 'none', boxShadow: '0 4px 12px rgba(72,149,236,0.18)',
      animation: 'tooltipPop 0.15s ease',
    }}>
      {children}
      <span style={{ position: 'absolute', top: '100%', left: '50%', transform: 'translateX(-50%)', borderLeft: '6px solid transparent', borderRight: '6px solid transparent', borderTop: `6px solid ${bc}` }} />
      <span style={{ position: 'absolute', top: 'calc(100% - 1px)', left: '50%', transform: 'translateX(-50%)', borderLeft: '5px solid transparent', borderRight: '5px solid transparent', borderTop: '5px solid #EBF3FE' }} />
    </div>
  );
}

/* ── AQI 色票選擇器 ─────────────────────────────────────── */
function AqiLevelPicker({ activeLevelId, selectedLevelId, onSelect }: {
  activeLevelId: number; selectedLevelId: number; onSelect: (id: number) => void;
}) {
  const [tooltipId, setTooltipId] = useState<number | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const show = (id: number) => { if (timerRef.current) clearTimeout(timerRef.current); setTooltipId(id); };
  const hide = () => { timerRef.current = setTimeout(() => setTooltipId(null), 100); };
  return (
    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
      {AQI_LEVELS.map((l) => {
        const isActive = l.id === activeLevelId;
        const isSelected = l.id === selectedLevelId;
        const showTip = tooltipId === l.id;
        return (
          <div key={l.id} style={{ position: 'relative' }}>
            <button onClick={() => onSelect(l.id)} onMouseEnter={() => show(l.id)} onMouseLeave={hide} style={{
              display: 'flex', alignItems: 'center', gap: 5, padding: '5px 10px', borderRadius: 99,
              border: isSelected ? `2px solid ${l.hex}` : '2px solid transparent',
              backgroundColor: isSelected ? `${l.hex}22` : `${l.hex}11`,
              cursor: 'pointer', outline: 'none', transition: 'all 0.2s ease',
              boxShadow: isSelected ? `0 0 0 3px ${l.hex}30` : 'none',
              transform: isSelected ? 'scale(1.05)' : 'scale(1)',
            }}>
              {isSelected && <span style={{ width: 9, height: 9, borderRadius: '50%', backgroundColor: l.hex, flexShrink: 0 }} />}
              <span style={{ fontSize: 12, fontWeight: isSelected ? 800 : 600, color: isSelected ? l.hex : C.hint, whiteSpace: 'nowrap' }}>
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
  );
}

/* ── 活動建議欄 ─────────────────────────────────────────── */
function AdviceColumn({ title, items, highlight, levelHex, showBadge }: {
  title: string; items: string[]; highlight: boolean; levelHex: string; showBadge: boolean;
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
          <span style={{ fontSize: 10, fontWeight: 700, color: C.primary, letterSpacing: 0.3, backgroundColor: C.primaryAlpha, padding: '2px 8px', borderRadius: 99 }}>依您的設定</span>
        )}
      </div>
      {items.map((line, i) => {
        const text = line.replace(/^\d+[.\s]\s*/, '');
        const hasNum = /^\d+[.\s]/.test(line);
        return (
          <div key={i} style={{ display: 'flex', gap: 7, alignItems: 'flex-start' }}>
            {hasNum && (
              <span style={{ flexShrink: 0, width: 17, height: 17, borderRadius: '50%', backgroundColor: `${levelHex}22`, border: `1.2px solid ${levelHex}66`, color: levelHex, fontSize: 10, fontWeight: 800, display: 'flex', alignItems: 'center', justifyContent: 'center', marginTop: 2 }}>{i + 1}</span>
            )}
            <p style={{ fontSize: 11.5, lineHeight: 1.75, color: C.text, margin: 0 }}>{text}</p>
          </div>
        );
      })}
    </div>
  );
}

/* ═══════════════════ 健康文章 ══════════════════════════ */

function ArticleCardUI({
  article, canEdit, onEdit, onToggle, isMobile,
}: {
  article: ArticleCard;
  canEdit: boolean;
  onEdit: (a: ArticleCard) => void;
  onToggle: (a: ArticleCard) => void;
  isMobile: boolean;
}) {
  const router = useRouter();
  const isDraft = article.open_status !== null && article.published_at === null;
  const statusLabel: Record<string, string> = {
    draft: '草稿', pending: '待審', rejected: '退件',
  };

  return (
    <div
      style={{
        backgroundColor: 'rgba(255,255,255,0.68)',
        border: `1.5px solid ${isDraft ? 'rgba(215,174,41,0.35)' : C.glassBorder}`,
        borderRadius: 16, padding: '18px 20px',
        display: 'flex', flexDirection: 'column', gap: 10,
        boxShadow: C.glassShadow, opacity: isDraft ? 0.9 : 1,
        transition: 'box-shadow 0.2s, transform 0.2s', cursor: 'pointer',
        position: 'relative',
      }}
      onClick={() => router.push(`/health/articles/${article.id}`)}
      onMouseEnter={(e) => { const el = e.currentTarget as HTMLDivElement; el.style.boxShadow = '0 6px 24px rgba(72,149,236,0.14)'; el.style.transform = 'translateY(-2px)'; }}
      onMouseLeave={(e) => { const el = e.currentTarget as HTMLDivElement; el.style.boxShadow = C.glassShadow; el.style.transform = 'none'; }}
    >
      {/* Draft / status badge */}
      {canEdit && article.open_status && (
        <span style={{
          position: 'absolute', top: 14, right: 14,
          fontSize: 10, fontWeight: 800, color: '#d7ae29',
          backgroundColor: 'rgba(215,174,41,0.12)',
          border: '1px dashed rgba(215,174,41,0.5)',
          padding: '2px 8px', borderRadius: 99,
        }}>{statusLabel[article.open_status] ?? article.open_status}</span>
      )}

      {/* Tags + date */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 7, flexWrap: 'wrap' }}>
        {article.tags.slice(0, 2).map((tag) => (
          <span key={tag} style={{
            fontSize: 11, fontWeight: 700, color: C.primary,
            backgroundColor: C.primaryAlpha, border: `1px solid ${C.primaryBorder}`,
            padding: '2px 8px', borderRadius: 99,
          }}>{tag}</span>
        ))}
        {article.published_at && (
          <span style={{ fontSize: 11, color: C.hint, marginLeft: 'auto' }}>
            {new Date(article.published_at).toLocaleDateString('zh-TW')}
          </span>
        )}
      </div>

      {/* Title */}
      <h3 style={{ fontSize: isMobile ? 15 : 16, fontWeight: 800, color: C.text, margin: 0, lineHeight: 1.5 }}>
        {article.title}
      </h3>

      {/* Summary */}
      <p style={{ fontSize: 13, color: C.muted, lineHeight: 1.75, margin: 0 }}>
        {article.summary}
      </p>

      {/* Footer */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginTop: 4 }}>
        <span style={{
          display: 'inline-flex', alignItems: 'center', gap: 4,
          fontSize: 12, fontWeight: 700, color: C.primary,
        }}>
          閱讀更多 <ChevronRight size={13} strokeWidth={2.5} />
        </span>

        {canEdit && (
          <div
            style={{ display: 'flex', gap: 6 }}
            onClick={(e) => e.stopPropagation()}
          >
            <button onClick={() => onEdit(article)} style={editorBtnStyle(C.primary)}>
              <Pencil size={12} strokeWidth={2.5} /> 編輯
            </button>
            {article.open_status && article.published_at === null ? (
              <button onClick={() => onToggle(article)} style={editorBtnStyle('#79b360', true)}>
                <CheckCircle size={12} strokeWidth={2.5} /> 發布
              </button>
            ) : (
              article.published_at !== null && (
                <button onClick={() => onToggle(article)} style={editorBtnStyle('#9CA3AF')}>
                  <XCircle size={12} strokeWidth={2.5} /> 取消發布
                </button>
              )
            )}
          </div>
        )}
      </div>
    </div>
  );
}

function editorBtnStyle(color: string, filled = false): React.CSSProperties {
  return {
    display: 'inline-flex', alignItems: 'center', gap: 5,
    fontSize: 11, fontWeight: 700,
    color: filled ? '#fff' : color,
    backgroundColor: filled ? color : `${color}18`,
    border: `1px solid ${color}44`,
    borderRadius: 8, padding: '5px 10px', cursor: 'pointer', transition: 'all 0.15s',
  };
}

/* ── 文章區 ─────────────────────────────────────────────── */
function HealthArticlesSection({ canEdit, isMobile }: { canEdit: boolean; isMobile: boolean }) {
  const [articles, setArticles]       = useState<ArticleCard[]>([]);
  const [loading, setLoading]         = useState(true);
  const [modalTarget, setModalTarget] = useState<ArticleDetail | null | 'new'>('new' as unknown as null);
  const [modalOpen, setModalOpen]     = useState(false);

  const loadArticles = useCallback(async () => {
    setLoading(true);
    try {
      const res = await articlesApi.list();
      if (res.ok) setArticles(await res.json());
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { loadArticles(); }, [loadArticles]);

  const openNew = () => { setModalTarget(null); setModalOpen(true); };

  const openEdit = async (card: ArticleCard) => {
    const res = await articlesApi.get(card.id);
    if (res.ok) { setModalTarget(await res.json()); setModalOpen(true); }
  };

  const handleToggle = async (card: ArticleCard) => {
    const action = card.published_at ? 'unpublish' : 'publish';
    const res = await articlesApi.action(card.id, action);
    if (res.ok) loadArticles();
  };

  const handleSave = () => { setModalOpen(false); loadArticles(); };

  return (
    <>
      {modalOpen && (
        <ArticleEditModal
          article={modalTarget as ArticleDetail | null}
          onSave={handleSave}
          onClose={() => setModalOpen(false)}
        />
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
        {/* 標題列 */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 12 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
            <div style={{ width: 3, height: 16, borderRadius: 2, backgroundColor: C.primary, boxShadow: `0 0 8px ${C.primaryBorder}` }} />
            <span style={{ fontSize: 16, fontWeight: 800, color: C.text }}>健康文章</span>
            <span style={{ fontSize: 12, color: C.hint }}>空氣污染與健康的最新資訊</span>
          </div>
          {canEdit && (
            <button onClick={openNew} style={{
              display: 'inline-flex', alignItems: 'center', gap: 6,
              fontSize: 13, fontWeight: 700, color: '#fff',
              backgroundColor: C.primary, border: 'none',
              borderRadius: 10, padding: '8px 16px', cursor: 'pointer',
            }}>
              <PlusCircle size={15} strokeWidth={2.5} /> 新增文章
            </button>
          )}
        </div>

        {/* Loading */}
        {loading && (
          <div style={{ textAlign: 'center', color: C.hint, padding: '40px 0' }}>載入中…</div>
        )}

        {/* Grid */}
        {!loading && (
          <div style={{
            display: 'grid',
            gridTemplateColumns: isMobile ? '1fr' : 'repeat(auto-fill, minmax(300px, 1fr))',
            gap: 16,
          }}>
            {articles.length === 0 ? (
              <div style={{ gridColumn: '1/-1', textAlign: 'center', padding: '40px 0', color: C.hint, fontSize: 14 }}>
                目前尚無已發布的文章。
              </div>
            ) : articles.map((a) => (
              <ArticleCardUI
                key={a.id}
                article={a}
                canEdit={canEdit}
                onEdit={openEdit}
                onToggle={handleToggle}
                isMobile={isMobile}
              />
            ))}
          </div>
        )}

        {/* Editor hint */}
        {canEdit && !loading && articles.some((a) => a.open_status !== null) && (
          <div style={{
            display: 'flex', alignItems: 'center', gap: 8,
            padding: '10px 16px', borderRadius: 10,
            backgroundColor: 'rgba(215,174,41,0.08)',
            border: '1px dashed rgba(215,174,41,0.4)',
          }}>
            <Eye size={14} color="#d7ae29" strokeWidth={2.5} />
            <span style={{ fontSize: 12, color: '#d7ae29', fontWeight: 600 }}>
              您正以編輯視角瀏覽，草稿／待審文章僅限 moderator 和 admin 可見。
            </span>
          </div>
        )}
      </div>
    </>
  );
}

/* ═══════════════════════════════════════════════════════ */
export default function HealthPage() {
  const { user } = useAuth();
  const editorAccess = canEditArticles(user);

  const [district,       setDistrict]       = useState('中壢區');
  const [allStations,    setAllStations]    = useState<MoeStationData[]>([]);
  const [stationsLoaded, setStationsLoaded] = useState(false);
  const [isMobile,       setIsMobile]       = useState(false);
  const [previewLevelId, setPreviewLevelId] = useState<number | null>(null);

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
    fetchMoeStations()
      .then((data) => { setAllStations(data); setStationsLoaded(true); })
      .catch(() => setStationsLoaded(true));
  }, []);

  const remoteMetrics = useMemo(() => {
    if (!allStations.length) return null;
    const sitename = Object.entries(EPA_STATION_TO_DISTRICT).find(([, d]) => d === district)?.[0];
    if (!sitename) return null;
    const station = allStations.find((s) => s.sitename === sitename);
    if (!station) return null;
    return { district, aqi: station.aqi };
  }, [district, allStations]);

  const live = remoteMetrics?.district === district ? remoteMetrics : null;
  const aqi = live?.aqi ?? 0;
  const hasData = stationsLoaded && live !== null;

  const level = useMemo(() => getAqiLevel(aqi), [aqi]);
  useEffect(() => { setPreviewLevelId(null); }, [district]);

  const activeLevelId   = level?.id ?? 1;
  const displayLevelId  = previewLevelId ?? activeLevelId;
  const displayLevel    = AQI_LEVELS.find((l) => l.id === displayLevelId);
  const displayLevelText = OFFICIAL_LEVEL_TEXT.find((t) => t.levelId === displayLevelId);
  const isSensitive     = (user?.sensitivity ?? '一般民眾') === '敏感族群';

  const liveStation = useMemo(() => {
    if (!allStations.length) return null;
    const sitename = Object.entries(EPA_STATION_TO_DISTRICT).find(([, d]) => d === district)?.[0];
    return allStations.find((s) => s.sitename === sitename) ?? null;
  }, [district, allStations]);

  const pollutantValues: Record<PollutantKey, number | null> = {
    'PM2.5': liveStation?.pm25 ?? null,
    'PM10':  liveStation?.pm10 ?? null,
    'O₃':   liveStation?.o3   ?? null,
    'NO₂':  liveStation?.no2  ?? null,
    'SO₂':  liveStation?.so2  ?? null,
    'CO':   liveStation?.co   ?? null,
  };

  return (
    <AuthGuard>
      <style>{`@keyframes tooltipPop { from { opacity:0; transform:translateX(-50%) translateY(4px); } to { opacity:1; transform:translateX(-50%) translateY(0); } }`}</style>
      <div style={{ background: 'var(--app-bg-gradient)' }}>
        <div style={{
          padding: isMobile ? '20px 16px 80px' : '50px 40px 50px',
          display: 'flex', flexDirection: 'column', gap: 32,
        }}>

          {/* ── AQI 面板（全寬） ─────────────────────────── */}
          <div style={{
            display: 'flex', flexDirection: 'column', gap: 20,
            backgroundColor: C.glass,
            border: `1px solid ${C.glassBorder}`,
            borderRadius: 20, boxShadow: C.glassShadow,
            padding: '24px 20px',
          }}>
            {/* 小標題 */}
            <div style={{ display: 'flex', alignItems: 'center', gap: 9, minHeight: 16, marginBottom: 8 }}>
              <div style={{ width: 3, height: 16, borderRadius: 2, backgroundColor: C.primary, boxShadow: `0 0 8px ${C.primaryBorder}` }} />
              <span style={{ fontSize: 14, fontWeight: 800, color: C.text }}>AQI 空氣品質指標</span>
            </div>

            {/* 地區 + 等級 */}
            <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                <MapPin size={18} color={C.primary} strokeWidth={2.5} />
                <span style={{ fontSize: 24, fontWeight: 800, color: C.primary }}>{district}</span>
              </div>
              {hasData && level && (
                <span style={{ fontSize: 14, fontWeight: 700, padding: '5px 14px', borderRadius: 99, backgroundColor: level.hex, color: '#fff' }}>{level.label}</span>
              )}
              {stationsLoaded && !hasData && (
                <span style={{ fontSize: 13, fontWeight: 600, padding: '5px 14px', borderRadius: 99, backgroundColor: 'rgba(120,140,160,0.12)', border: '1px solid rgba(120,140,160,0.25)', color: C.hint }}>此區無提供監測資料</span>
              )}
            </div>

            {stationsLoaded && !hasData && (
              <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 10, padding: '40px 20px', borderRadius: 16, backgroundColor: 'rgba(120,140,160,0.06)', border: '1px dashed rgba(120,140,160,0.25)', color: C.hint, textAlign: 'center' }}>
                <span style={{ fontSize: 32 }}>—</span>
                <span style={{ fontSize: 14, fontWeight: 700 }}>此區域無提供監測資料</span>
              </div>
            )}

            {hasData && (<>
              <div style={{ display: 'flex', flexDirection: isMobile ? 'column' : 'row', gap: isMobile ? 20 : 24, alignItems: isMobile ? 'stretch' : 'flex-start', marginTop: 12 }}>
                <div style={{ flexShrink: 0 }}>
                  <AqiGauge key={`${district}-${aqi}`} aqi={aqi} animationKey={`${district}-${aqi}`} size={190} />
                </div>
                <div style={{ width: isMobile ? '100%' : 1, height: isMobile ? 1 : 'auto', alignSelf: 'stretch', flexShrink: 0, backgroundColor: 'rgba(30,58,95,0.08)' }} />
                <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 12 }}>
                  <AqiLevelPicker activeLevelId={activeLevelId} selectedLevelId={displayLevelId} onSelect={(id) => setPreviewLevelId(id === activeLevelId ? null : id)} />
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 14px', borderRadius: 10, minHeight: 38, marginTop: 4, backgroundColor: `${displayLevel?.hex}18`, border: `1px ${previewLevelId !== null && previewLevelId !== activeLevelId ? 'dashed' : 'solid'} ${displayLevel?.hex}66`, transition: 'all 0.3s ease' }}>
                    <span style={{ fontSize: 13, color: C.muted }}>
                      <strong style={{ color: displayLevel?.hex }}>{displayLevel?.label}</strong>　AQI {displayLevel?.min}–{displayLevel?.max}
                    </span>
                    {previewLevelId !== null && previewLevelId !== activeLevelId ? (
                      <button onClick={() => setPreviewLevelId(null)} style={{ fontSize: 11, color: C.hint, background: 'none', border: 'none', cursor: 'pointer', padding: '2px 8px', borderRadius: 4, flexShrink: 0 }}>回到當前</button>
                    ) : (
                      <span style={{ fontSize: 11, padding: '2px 8px', flexShrink: 0, visibility: 'hidden' }}>回到當前</span>
                    )}
                  </div>
                  <div style={{ padding: '14px 16px', borderRadius: 12, marginTop: 2, backgroundColor: displayLevel ? `${displayLevel.hex}18` : 'rgba(30,58,95,0.04)', border: `1px solid ${displayLevel ? displayLevel.hex + '44' : C.glassBorder}`, transition: 'all 0.3s ease' }}>
                    <p style={{ fontSize: 12, fontWeight: 700, color: C.hint, margin: '0 0 6px', letterSpacing: 0.5 }}>人體健康影響</p>
                    <p style={{ fontSize: 14, lineHeight: 1.8, color: C.text, margin: 0 }}>{displayLevelText?.healthImpact ?? '—'}</p>
                  </div>
                </div>
              </div>

              <div style={{ height: 1, backgroundColor: 'rgba(30,58,95,0.08)' }} />

              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                <span style={{ fontSize: 13, fontWeight: 700, color: C.hint, letterSpacing: 0.5 }}>活動建議</span>
                <div style={{ display: 'flex', gap: 12, flexDirection: isMobile ? 'column' : 'row' }}>
                  <AdviceColumn title="一般民眾活動建議" items={displayLevelText?.generalAdvice ?? ['—']} highlight={!isSensitive} levelHex={displayLevel?.hex ?? C.primary} showBadge={false} />
                  <AdviceColumn title="敏感性族群活動建議" items={displayLevelText?.sensitiveAdvice ?? ['—']} highlight={isSensitive} levelHex={displayLevel?.hex ?? C.primary} showBadge={true} />
                </div>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                <span style={{ fontSize: 13, fontWeight: 700, color: C.hint, letterSpacing: 0.5 }}>污染物等級</span>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                  {POLLUTANT_KEYS.map((key) => {
                    const { status, color } = getPollutantStatus(key, pollutantValues[key] ?? 0);
                    return (
                      <div key={key} style={{ display: 'flex', alignItems: 'center', gap: 5, padding: '5px 10px', borderRadius: 99, backgroundColor: `${color}18`, border: `1px solid ${color}55` }}>
                        <span style={{ fontSize: 12, fontWeight: 700, color: C.muted, lineHeight: 1 }}>{POLLUTANT_NAME_JSX[key]}</span>
                        <span style={{ fontSize: 11, fontWeight: 700, color, lineHeight: 1 }}>{status}</span>
                      </div>
                    );
                  })}
                </div>
              </div>

              <div style={{ height: 1, backgroundColor: 'rgba(30,58,95,0.08)' }} />

              <div>
                <p style={{ fontSize: 12, fontWeight: 700, color: C.hint, letterSpacing: 0.4, margin: '0 0 8px' }}>官方出處</p>
                <div style={{ display: 'flex', flexDirection: 'column' }}>
                  <a href="https://airtw.moenv.gov.tw/CHT/Information/Standard/AirQualityIndicatorNew.aspx" target="_blank" rel="noopener noreferrer" style={{ fontSize: 12, color: C.primary, textDecoration: 'none', fontWeight: 600 }}>
                    環境部空氣品質監測網-空氣品質指標
                  </a>
                  <span style={{ fontSize: 11, color: C.hint }}>資料核對日 2026-11-21</span>
                </div>
              </div>
              <div>
                <Disclaimer variant="short" />
              </div>
            </>)}
          </div>

          {/* ── 健康文章區（全寬） ───────────────────────── */}
          <HealthArticlesSection canEdit={editorAccess} isMobile={isMobile} />

        </div>
      </div>
    </AuthGuard>
  );
}
