'use client';

import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { Info, X } from 'lucide-react';
import * as Popover from '@radix-ui/react-popover';
import { API_BASE } from '@/lib/apiBase';
import styles from './TrainingReport.module.css';

type Model = 'baseline' | 'regional';
type Task = 'temporal' | 'spatial';
type SparseScore = { n: number; station_count: number; baseline: { mae: number; rmse: number }; regional: { mae: number; rmse: number }; interval?: number[] };
type SparseReport = { median_km: number; bootstrap_repeats: number; stations: { station_id: string; station_name: string; baseline_distance_km: number; regional_distance_km: number; baseline_nearest: string; regional_nearest: string; neighbor_nearest: boolean; metrics: SparseScore | null }[]; groups: { group: 'dense' | 'sparse' | 'neighbor_nearest' | 'other_nearest'; metrics: SparseScore | null }[] };
type Metric = { task: Task; model: Model; n: number; mae: number | null; rmse: number | null; r2: number | null;
  mape: number | null; mape_n: number | null; mape_excluded_zero: number | null };
type ConcentrationMetric = Pick<Metric, 'task' | 'model' | 'n' | 'mae' | 'mape' | 'mape_n' | 'mape_excluded_zero'> & {
  lower: number; upper: number | null; range: string;
};
type Report = {
  active_run_id: string; training_run_id: string; inference_extension: boolean;
  study: null | {
    study_id: string; train_end_exclusive: string; validation_end_exclusive: string; test_end_exclusive: string;
    neighbors: { station_name: string; county: string }[];
    versions: { model: Model; run_id: string; station_count: number; source_rows: number; time_start: string;
      split_rows: { train: number; validation_taoyuan: number; test_taoyuan: number } }[];
    metrics: Metric[];
    concentration_metrics?: ConcentrationMetric[];
    sparse_metrics?: SparseReport;
    uncertainty: { task: Task; low: number | null; high: number | null; repeats: number }[];
  };
};

const number = (value: number) => value.toLocaleString('zh-TW');
const score = (value: number | null | undefined) => value == null ? '—' : value.toFixed(3);
const percentage = (value: number | null | undefined) => value == null ? '—' : `${value.toFixed(2)}%`;
const shortDate = (value: string) => value.slice(0, 10).replaceAll('-', '/');

function InfoTip({ label, children }: { label: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const cancelClose = () => { if (timer.current !== null) clearTimeout(timer.current); };
  const show = () => { cancelClose(); setOpen(true); };
  const hide = () => { cancelClose(); timer.current = setTimeout(() => setOpen(false), 150); };
  useEffect(() => () => { if (timer.current !== null) clearTimeout(timer.current); }, []);
  useEffect(() => {
    if (!open) return;
    const dismiss = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      event.preventDefault(); event.stopPropagation(); setOpen(false);
    };
    document.addEventListener('keydown', dismiss, true);
    return () => document.removeEventListener('keydown', dismiss, true);
  }, [open]);
  return <Popover.Root open={open} onOpenChange={setOpen}>
    <Popover.Trigger asChild>
      <button type="button" className={styles.infoButton} aria-label={`${label}說明`}
        aria-describedby={open ? id : undefined}
        onPointerEnter={event => { if (event.pointerType === 'mouse') show(); }} onPointerLeave={hide}
        onFocus={event => { if (event.currentTarget.matches(':focus-visible')) show(); }} onBlur={hide}
        onKeyDown={event => { if (event.key === 'Escape' && open) { event.stopPropagation(); cancelClose(); setOpen(false); } }}>
        <Info size={13} aria-hidden="true" />
      </button>
    </Popover.Trigger>
    <Popover.Portal><Popover.Content id={id} role="tooltip" className={styles.infoTip}
      side="top" align="center" sideOffset={8} collisionPadding={16}
      onPointerEnter={cancelClose} onPointerLeave={hide}
      onOpenAutoFocus={event => event.preventDefault()} onCloseAutoFocus={event => event.preventDefault()}
      onEscapeKeyDown={event => event.stopPropagation()}>
      <strong>{label}</strong>{children}<Popover.Arrow className={styles.tipArrow} />
    </Popover.Content></Popover.Portal>
  </Popover.Root>;
}

function MetricLabel({ metric, children }: { metric: 'mae' | 'mape'; children: ReactNode }) {
  return <span className={styles.explainedLabel}>{children}<InfoTip label={metric === 'mae' ? 'MAE：平均絕對誤差' : 'MAPE：平均絕對百分比誤差'}>
    {metric === 'mae' ? <>
      <p>把每筆「預測值與實測值相差多少」取絕對值，再求平均。單位是 µg/m³，越低越好。</p>
      <p>例如實測 10、預測 13，這筆絕對誤差就是 3 µg/m³。MAE 保留濃度單位，適合看實際差距，但不表示偏高或偏低。</p>
    </> : <>
      <p>每筆絕對誤差除以實測濃度，再取平均並乘以 100%，越低越好。例如實測 20、預測 24，這筆百分比誤差為 20%。</p>
      <p>本報告僅計算實測大於 0 的樣本。低濃度的小分母容易放大誤差；MAPE 不是準確率，不能用 100% − MAPE 當作準確率。</p>
    </>}
  </InfoTip></span>;
}

function ConcentrationBreakdown({ study, task }: { study: NonNullable<Report['study']>; task: Task }) {
  const [model, setModel] = useState<Model>('regional');
  const rows = (study.concentration_metrics ?? []).filter(row => row.task === task && row.model === model);
  if (!rows.length) return null;
  return <div className={styles.breakdown}>
    <div className={styles.breakdownHeading}>
      <h4>按實測濃度分組</h4>
      <label htmlFor={`concentration-model-${task}`}>模型<select id={`concentration-model-${task}`} value={model}
        onChange={event => setModel(event.target.value as Model)}>
        {study.versions.map(version => <option key={version.model} value={version.model}>{version.model === 'regional' ? '加入鄰站' : '桃園'} {version.station_count} 站</option>)}
      </select></label>
    </div>
    <div className={styles.tableScroll}>
      <table className={`${styles.table} ${styles.groupedTable}`}>
        <caption className={styles.srOnly}>{task === 'spatial' ? '空間診斷' : '時間測試'}按實測 PM2.5 濃度分組；MAE 單位 µg/m³，MAPE 單位百分比</caption>
        <thead><tr><th scope="col">實測 µg/m³</th><th scope="col">樣本數</th><th scope="col"><MetricLabel metric="mae">MAE ↓</MetricLabel></th><th scope="col"><MetricLabel metric="mape">MAPE ↓</MetricLabel></th><th scope="col">MAPE 筆數</th></tr></thead>
        <tbody>{rows.map(row => <tr key={row.lower}>
          <th scope="row">{row.range}</th><td>{number(row.n)}</td><td>{score(row.mae)}</td><td>{percentage(row.mape)}</td><td>{number(row.mape_n ?? 0)}</td>
        </tr>)}</tbody>
      </table>
    </div>
    <p className={styles.note}>依實測值分組，左含右不含；這是誤差分析分組，非 AQI 分級。MAPE 筆數不含實測為 0 的樣本，沒有有效資料時顯示「—」。樣本較少的組別需審慎解讀。</p>
  </div>;
}

function ConcentrationInterpretation({ study }: { study: NonNullable<Report['study']> }) {
  const groups = (study.concentration_metrics ?? []).filter(row => row.model === 'regional');
  const lowTime = groups.find(row => row.task === 'temporal' && row.lower === 0);
  const lowSpace = groups.find(row => row.task === 'spatial' && row.lower === 0);
  const highTime = groups.find(row => row.task === 'temporal' && row.lower === 35);
  const highSpace = groups.find(row => row.task === 'spatial' && row.lower === 35);
  return <section className={styles.section}>
    <h3>成果解讀與限制</h3>
    <p>按實測濃度分組，可以分開看「相對實測值差多少」與「實際濃度差多少」。以下以加入鄰站的模型為例，說明分組現象與可能原因。</p>
    <div className={styles.analysisBlock}>
      <h4>低濃度：小分母放大 MAPE</h4>
      <p>MAPE 以實測濃度作分母，即使只差幾個 µg/m³，在低濃度時也可能變成很大的百分比。例如實測 1、預測 3，MAE 對應的單筆誤差是 2 µg/m³，百分比誤差卻達 200%。排除零值後，接近零的樣本仍會拉高整體 MAPE。</p>
      {lowTime && lowSpace && <p className={styles.note}>本次實測 0–未滿 5 µg/m³：時間測試 MAE {score(lowTime.mae)}、MAPE {percentage(lowTime.mape)}；空間診斷 MAE {score(lowSpace.mae)}、MAPE {percentage(lowSpace.mape)}。低濃度的高 MAPE 不等於同樣巨大的濃度差距。</p>}
    </div>
    <div className={styles.analysisBlock}>
      <h4>高濃度：絕對誤差與尖峰事件</h4>
      <p>濃度較高時，相同百分比誤差本來就對應更大的絕對差距：20% 的誤差，在實測 5 時是 1，在實測 50 時就是 10 µg/m³。因此，高濃度的 MAPE 可能低於低濃度組，但 MAE 仍明顯較大。</p>
      <p>此外，若污染尖峰變化快，模型使用的歷史濃度與移動平均特徵可能來不及反映突升；若訓練中的高濃度事件較少，也可能較難學到這類情境。局部排放、風場與污染傳輸若未被目前特徵充分描述，也可能增加誤差。這些是待驗證的可能原因。</p>
      {highTime && highSpace && <p className={styles.note}>本次實測 ≥ 35 µg/m³：時間測試 {number(highTime.n)} 筆，MAE {score(highTime.mae)}；空間診斷 {number(highSpace.n)} 筆，MAE {score(highSpace.mae)} µg/m³。尤其空間診斷樣本較少，少數極端事件就可能明顯影響平均值。</p>}
    </div>
    <div className={styles.analysisBlock}>
      <h4>空間診斷：局部高值可能被平滑</h4>
      <p>空間診斷拿掉目標站的觀測後，需由其餘測站的距離加權特徵估計該點。若高污染只發生在局部位置，周邊站未出現同樣尖峰，加權結果可能較平滑，難以重現目標站高值。時間測試能保留目標站的歷史濃度，兩者的資訊條件不同。</p>
    </div>
    <p className={styles.note}>分組結果能指出誤差集中在哪些濃度，尚不能證明上述成因。需再檢查訓練資料的濃度分布、分站污染事件、風場及高估／低估情形，才能確認問題來源。</p>
  </section>;
}

function SparseComparison({ data }: { data: SparseReport }) {
  const labels = { dense: '相對密集', sparse: '相對稀疏', neighbor_nearest: '新增鄰站最近', other_nearest: '桃園站仍最近' };
  const change = (m: SparseScore) => m.baseline.mae > 0 ? (m.baseline.mae - m.regional.mae) / m.baseline.mae * 100 : null;
  const displayChange = (m: SparseScore) => {
    const value = change(m);
    return value == null ? '—' : `${value > 0 ? '降低' : value < 0 ? '增加' : '不變'} ${Math.abs(value).toFixed(2)}%`;
  };
  return <section className={styles.section}>
    <h3>測站稀疏程度與空間診斷</h3>
    <p>移除目標站後，依距離其餘桃園站最近距離的中位數 {data.median_km.toFixed(2)} 公里分組：大於中位數為相對稀疏，其餘為相對密集。兩模型比較同一測站與時刻的空間診斷樣本。</p>
    <div className={styles.tableScroll}><table className={styles.table}>
      <thead><tr><th scope="col">分組</th><th scope="col">站數／樣本</th><th scope="col">桃園 MAE</th><th scope="col">加入鄰站 MAE</th><th scope="col">MAE 變化</th><th scope="col">RMSE（桃園／加入）</th></tr></thead>
      <tbody>{data.groups.map(row => <tr key={row.group}>
        <th scope="row">{labels[row.group]}</th>{row.metrics ? <><td>{row.metrics.station_count}／{number(row.metrics.n)}</td><td>{score(row.metrics.baseline.mae)}</td><td>{score(row.metrics.regional.mae)}</td><td>{displayChange(row.metrics)}</td><td>{score(row.metrics.baseline.rmse)}／{score(row.metrics.regional.rmse)}</td></> : <td colSpan={5}>無配對樣本</td>}
      </tr>)}</tbody></table></div>
    {data.groups.filter(row => row.metrics?.interval).map(row => <p className={styles.note} key={row.group}>{labels[row.group]}組 MAE 差值（加入鄰站 − 桃園）95% 區間：{score(row.metrics!.interval![0])} 至 {score(row.metrics!.interval![1])} µg/m³；以日為區塊重抽 {number(data.bootstrap_repeats)} 次。</p>)}
    <details><summary>查看各站結果與距離</summary><div className={styles.tableScroll}><table className={styles.table}>
      <thead><tr><th scope="col">測站</th><th scope="col">原最近站／km</th><th scope="col">加入後最近站／km</th><th scope="col">距離縮短 km</th><th scope="col">樣本</th><th scope="col">MAE（桃園／加入）</th><th scope="col">變化</th></tr></thead>
      <tbody>{[...data.stations].sort((a, b) => (b.baseline_distance_km - b.regional_distance_km) - (a.baseline_distance_km - a.regional_distance_km)).map(station => <tr key={station.station_id}><th scope="row">{station.station_name}</th><td>{station.baseline_nearest}／{station.baseline_distance_km.toFixed(2)}</td><td>{station.regional_nearest}／{station.regional_distance_km.toFixed(2)}</td><td>{(station.baseline_distance_km - station.regional_distance_km).toFixed(2)}</td>{station.metrics ? <><td>{number(station.metrics.n)}</td><td>{score(station.metrics.baseline.mae)}／{score(station.metrics.regional.mae)}</td><td>{displayChange(station.metrics)}</td></> : <td colSpan={3}>無配對樣本</td>}</tr>)}</tbody>
    </table></div></details>
    <p className={styles.note}>距離以固定測站座標計算，不代表每個時刻該站都有可用資料；新增鄰站最近與稀疏程度是兩種分組方式，彼此可能重疊。MAE、RMSE 單位為 µg/m³，平均依樣本數加權。區間僅反映已評估站點的時間變動；模型沿用既有權重，沒有逐站重新訓練，不能直接驗證無測站網格。</p>
  </section>;
}

function Comparison({ study, task }: { study: NonNullable<Report['study']>; task: Task }) {
  const baseline = study.metrics.find(row => row.task === task && row.model === 'baseline');
  const regional = study.metrics.find(row => row.task === task && row.model === 'regional');
  if (!baseline || !regional) return <p>尚無此項比較結果。</p>;
  const improvement = baseline.mae != null && baseline.mae > 0 && regional.mae != null
    ? (baseline.mae - regional.mae) / baseline.mae * 100 : null;
  const interval = study.uncertainty.find(row => row.task === task);
  const maximum = Math.max(baseline.mae ?? 0, regional.mae ?? 0);
  return <section className={styles.section}>
    <div className={styles.sectionHeading}><h3 className={styles.explainedLabel}>{task === 'spatial' ? '地圖空間診斷' : '測站時間測試'}
      <InfoTip label={task === 'spatial' ? '地圖空間診斷' : '測站時間測試'}>
        {task === 'spatial' ? <>
          <p>用意：檢查缺少目標位置的測站資料時，地圖能否由其他測站補出該處濃度。</p>
          <p>做法：移除目標站的當下與歷史觀測輸入，用其餘測站建立特徵，估計目標位置，再與該站實測比較。</p>
          <p>與時間測試的差異：無法使用目標站本身的歷史濃度。模型沿用既有權重，沒有逐站重新訓練，因此不是完全未見測站的泛化測試。</p>
        </> : <>
          <p>用意：檢查模型在已知測站、未參與訓練的獨立測試時段，能否估計正確濃度。</p>
          <p>做法：保留目標站可用的歷史濃度、鄰站與氣象特徵；兩個版本在相同桃園測站、相同時刻上比較誤差。</p>
          <p>與空間診斷的差異：可以使用目標站歷史資料，評估重點是跨時間的表現，不能直接代表無測站位置的地圖補值能力。</p>
        </>}
      </InfoTip>
    </h3><span>配對樣本 {number(baseline.n)} 筆</span></div>
    <p>{task === 'spatial' ? '移除目標站的觀測輸入，由其餘測站估計該點，檢查地圖補值表現。' : '在獨立測試期間，比較相同桃園測站、相同時刻的預測誤差。'}</p>
    {improvement !== null && <div className={`${styles.finding} ${improvement > 0 ? styles.improved : styles.neutral}`}>
      <MetricLabel metric="mae">MAE {improvement > 0 ? '降低' : improvement < 0 ? '增加' : '不變'}</MetricLabel><strong>{Math.abs(improvement).toFixed(2)}<small>%</small></strong>
    </div>}
    <div className={styles.bars} aria-hidden="true">{[baseline, regional].map(row => <div key={row.model} className={styles.barRow}>
      <span>{row.model === 'baseline' ? '桃園' : '加入鄰站'}</span>
      <div className={styles.barTrack}><div className={row.model === 'regional' ? styles.regionalBar : styles.baselineBar} style={{ width: `${maximum ? (row.mae ?? 0) / maximum * 100 : 0}%` }} /></div>
      <span>{score(row.mae)}</span>
    </div>)}</div>
    <table className={styles.table}>
      <caption className={styles.srOnly}>{task === 'spatial' ? '空間診斷' : '時間測試'}指標比較；MAE 與 RMSE 單位為 µg/m³，MAPE 單位為百分比</caption>
      <thead><tr><th scope="col">指標</th><th scope="col">桃園 {study.versions[0].station_count} 站</th><th scope="col">加入鄰站</th></tr></thead>
      <tbody>{(['mae', 'rmse', 'mape', 'r2'] as const).map(key => <tr key={key}><th scope="row">{key === 'mae' || key === 'mape'
        ? <MetricLabel metric={key}>{key.toUpperCase()} ↓</MetricLabel>
        : key === 'r2' ? 'R² ↑' : 'RMSE ↓'}</th><td>{key === 'mape' ? percentage(baseline[key]) : score(baseline[key])}</td><td>{key === 'mape' ? percentage(regional[key]) : score(regional[key])}</td></tr>)}</tbody>
    </table>
    <p className={styles.note}>MAE／RMSE（µg/m³）與 MAPE（%）越低越好；R² 越高越好。</p>
    <p className={styles.note}>MAPE 是每筆絕對誤差除以實際濃度後的平均百分比，僅計算實際濃度大於 0 的樣本；低濃度容易放大百分比誤差。{baseline.mape_n != null && regional.mape_n != null
      ? <>桃園／加入鄰站各使用 {number(baseline.mape_n)}／{number(regional.mape_n)} 筆，排除實際濃度為 0 的 {number(baseline.mape_excluded_zero ?? 0)}／{number(regional.mape_excluded_zero ?? 0)} 筆；零值仍計入其他指標。{baseline.mape_n === 0 && regional.mape_n === 0 && '沒有正濃度樣本，MAPE 無法計算。'}</>
      : '此版本尚未提供 MAPE 評估資料。'}</p>
    {interval && <p className={styles.note}>MAE 差值（加入鄰站 − 桃園）的 95% 區間：{score(interval.low)} 至 {score(interval.high)}；以日為區塊重抽 {number(interval.repeats)} 次。{interval.low != null && interval.high != null && (interval.low <= 0 && interval.high >= 0 ? '區間包含 0，改善證據不足。' : interval.high < 0 ? '區間低於 0，支持本次評估的誤差下降。' : '區間高於 0，顯示本次誤差增加。')}</p>}
    <ConcentrationBreakdown study={study} task={task} />
  </section>;
}

export default function TrainingReport({ onClose }: { onClose: () => void }) {
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const close = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    close.current?.focus();
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape' && !event.defaultPrevented) onClose(); };
    document.addEventListener('keydown', escape);
    return () => { document.removeEventListener('keydown', escape); if (previous?.isConnected) previous.focus(); };
  }, [onClose]);
  useEffect(() => {
    const controller = new AbortController();
    fetch(`${API_BASE}/ml/history/training-report`, { signal: controller.signal }).then(async response => {
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        throw new Error(typeof body?.detail === 'string' ? body.detail : '無法載入訓練成果。');
      }
      return response.json() as Promise<Report>;
    }).then(value => { if (!controller.signal.aborted) setReport(value); }).catch(cause => {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : '無法載入訓練成果。');
    });
    return () => controller.abort();
  }, [attempt]);
  const study = report?.study;
  return <aside id="training-report" className={styles.panel} aria-labelledby="training-report-title">
    <header className={styles.header}>
      <div><span className={styles.eyebrow}>模型評估報告</span><h2 id="training-report-title">訓練成果</h2></div>
      <button ref={close} type="button" onClick={onClose} className={styles.close} aria-label="關閉訓練成果"><X size={20} /></button>
    </header>
    <div className={styles.content}>
      {!report && !error && <p role="status">正在讀取訓練成果…</p>}
      {error && <div role="alert"><p>{error}</p><button className={styles.retry} type="button" onClick={() => { setError(''); setAttempt(value => value + 1); }}>重新載入</button></div>}
      {report && <>
        <section className={styles.section}>
          <h3>目前展示版本</h3><code className={styles.runId}>{report.active_run_id}</code>
          <p>歷史 PM<sub>2.5</sub> 空間推估 · XGBoost · 3 km × 3 km 網格</p>
          {report.inference_extension && <p className={styles.note}>目前版本延長了推估資料期間，沿用既有訓練權重，未以新增觀測重新訓練。以下分數屬於原獨立測試期間。</p>}
          {report.training_run_id !== report.active_run_id && <p className={styles.note}>訓練版本 <code>{report.training_run_id}</code></p>}
        </section>
        {!study && <p>此模型尚未附上版本比較實驗，請切換至具有比較報告的模型版本。</p>}
        {study && <>
          <section className={styles.section}>
            <h3>實驗設計：加入鄰近縣市測站</h3>
            <div className={styles.versions}>{study.versions.map(version => <div key={version.model}>
              <span>{version.model === 'baseline' ? '基準模型' : '擴充模型'}</span><strong>{version.station_count}<small> 站</small></strong><p>{version.model === 'baseline' ? '桃園測站' : '桃園＋新北／新竹'}</p>
            </div>)}</div>
            <p>新增{study.neighbors.map(station => station.station_name).join('、')}。兩版本使用相同參數與氣象配對策略，比較時只取桃園相同測站／時刻的交集。</p>
            <div className={styles.timeline}>
              <div><span>訓練</span><strong>{shortDate(study.train_end_exclusive)} 前</strong><small>來源觀測自 {shortDate(study.versions[0].time_start)}；剔除缺少特徵的樣本</small></div>
              <div><span>驗證</span><strong>{shortDate(study.train_end_exclusive)} 起</strong><small>至 {shortDate(study.validation_end_exclusive)} 前 · early stopping</small></div>
              <div><span>獨立測試</span><strong>{shortDate(study.validation_end_exclusive)} 起</strong><small>至 {shortDate(study.test_end_exclusive)} 前</small></div>
            </div>
            <table className={styles.table}>
              <caption>資料量（筆）</caption>
              <thead><tr><th scope="col">資料階段</th><th scope="col">桃園</th><th scope="col">加入鄰站</th></tr></thead>
              <tbody>{([
                ['來源觀測', (v: typeof study.versions[number]) => v.source_rows],
                ['訓練樣本', (v: typeof study.versions[number]) => v.split_rows.train],
                ['驗證樣本', (v: typeof study.versions[number]) => v.split_rows.validation_taoyuan],
                ['測試樣本', (v: typeof study.versions[number]) => v.split_rows.test_taoyuan],
              ] as const).map(([label, value]) => <tr key={label}><th scope="row">{label}</th>{study.versions.map(v => <td key={v.model}>{number(value(v))}</td>)}</tr>)}</tbody>
            </table>
            <p className={styles.note}>訓練樣本已剔除缺少模型特徵的資料。驗證與測試只使用桃園站；下方比較另取兩版本共同樣本。</p>
          </section>
          <Comparison study={study} task="spatial" />
          {study.sparse_metrics ? <SparseComparison data={study.sparse_metrics} /> : <section className={styles.section}><h3>測站稀疏程度與空間診斷</h3><p>此實驗尚未產生測站稀疏程度統計。</p></section>}
          <Comparison study={study} task="temporal" />
          <ConcentrationInterpretation study={study} />
          <footer className={styles.source}>實驗編號 <code>{study.study_id}</code><br />數據來源：模型 metadata、配對評估與日區塊 bootstrap 報告。切換地圖時刻不會重新訓練或改變評估分數。</footer>
        </>}
      </>}
    </div>
  </aside>;
}
