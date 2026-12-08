/**
 * 載入中動畫：旋轉圓環 + 文字。
 * 動畫 keyframes（ty-spin）定義在 globals.css；系統開啟「減少動態效果」時改為靜止。
 */
export function LoadingSpinner({
  size = 16,
  color = '#4895EC',
  label,
  labelColor = '#7A9AC0',
}: {
  size?: number;
  color?: string;
  label?: string;
  labelColor?: string;
}) {
  return (
    <span role="status" aria-live="polite"
      style={{ display: 'inline-flex', alignItems: 'center', gap: 8, color: labelColor, fontSize: 13, fontWeight: 600 }}>
      <span
        aria-hidden
        className="ty-spinner"
        style={{
          width: size, height: size, flex: '0 0 auto', borderRadius: '50%',
          border: `${Math.max(2, Math.round(size / 8))}px solid ${color}33`,
          borderTopColor: color,
        }}
      />
      {label ?? <span className="sr-only">載入中</span>}
    </span>
  );
}
