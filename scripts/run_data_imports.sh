#!/usr/bin/env bash
# 每小時資料匯入：由 systemd timer（deploy/systemd/taoyuan-air-data-import.timer）呼叫，也可手動執行。
#
#   TYDEP 即時：匯入 data/raw/tydep-stations/realtime/ 裡由 watcher 搬進來的 CSV
#   氣象署即時：呼叫氣象署 O-A0001-001 存一筆桃園各站觀測（累積測站列表的過去 24 小時）
#
# 風光達、無人機 2026/11 起只保留 IOP 期間（老師確認未來只傳 IOP 資料），不再每小時匯入；
# 新檔上傳到 uploads/TYDEP/2026IOP{1,2}/ 對應資料夾後手動執行：
#   風光達：scripts/import_iop_wind_lidar.py
#   無人機：scripts/import_iop_uas.py --raw-dir /data/sftp_root/uploads/TYDEP
#
# 失敗會記錄下來，並以非 0 結束讓 systemd 標記失敗。
# 路徑可用環境變數覆寫（寫在 deploy/deploy.env 即可）。
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

ENV_FILE="$REPO_ROOT/deploy/deploy.env"
# shellcheck disable=SC1090
[ -f "$ENV_FILE" ] && source "$ENV_FILE"

# 匯入程式需要 psycopg2，後端 .venv 沒有裝，所以用系統的 python3
PYTHON="${IMPORT_PYTHON:-$(command -v python3)}"

TYDEP_REALTIME_DIR="${TYDEP_REALTIME_DIR:-$REPO_ROOT/data/raw/tydep-stations/realtime}"

LOG_DIR="${DEPLOY_LOG_DIR:-/var/log/taoyuan-air}"
mkdir -p "$LOG_DIR" 2>/dev/null || LOG_DIR="$REPO_ROOT/data/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/data-import.log"

log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG_FILE"; }

cd "$REPO_ROOT"
failed=()

run_step() {
  local name="$1"; shift
  log "── $name 開始"
  if "$@" >>"$LOG_FILE" 2>&1; then
    log "── $name 完成"
  else
    log "── $name 失敗（詳見 $LOG_FILE）"
    failed+=("$name")
  fi
}

run_step "TYDEP 即時" "$PYTHON" scripts/update_tydep_realtime.py --dir "$TYDEP_REALTIME_DIR"
run_step "氣象署即時" "$PYTHON" scripts/update_cwa_realtime.py

if [ "${#failed[@]}" -gt 0 ]; then
  log "本次失敗：${failed[*]}"
  exit 1
fi
log "全部完成"
