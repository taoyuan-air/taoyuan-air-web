#!/usr/bin/env bash
# 每小時資料匯入：由 systemd timer（deploy/systemd/taoyuan-air-data-import.timer）呼叫，也可手動執行。
#
#   TYDEP 即時：匯入 data/raw/tydep-stations/realtime/ 裡由 watcher 搬進來的 CSV
#   氣象署即時：呼叫氣象署 O-A0001-001 存一筆桃園各站觀測（累積測站列表的過去 24 小時）
#   環境部原始資料：設定 MOE_REALTIME_CAPTURE_ENABLED=true 才保存 AQX_P_432 原始回應；尚不入庫
#   環境部測站小時值：預設抓取完整日期；可額外啟用當天未完成日期，尚不入庫
#   環境部候選暫存：設定 MOE_HOURLY_STAGE_ENABLED=true 才重試匯入原始擷取檔至隔離暫存表
#   氣象署模型測站原始資料：設定 CWA_REALTIME_CAPTURE_ENABLED=true 才擷取，不寫觀測表
#   氣象署隔離暫存：設定 CWA_REALTIME_STAGE_ENABLED=true 才匯入擷取檔，不寫觀測表
#   氣象署短期歷史：設定 CWA_HISTORY_CAPTURE_ENABLED=true 才保存可取得的 XML
#   氣象署歷史隔離暫存：設定 CWA_HISTORY_STAGE_ENABLED=true 才寫入隔離表
#   歷史網格 worker：設定 HISTORY_WORKER_ENABLED=true 才處理已排入的工作
#   歷史網格觀測入庫：MOE_HOURLY_IMPORT_ENABLED / CWA_HISTORY_IMPORT_ENABLED=true 才將擷取檔寫入觀測表
#   歷史網格排程：HISTORY_PLAN_ENABLED=true 才凍結近 72 小時輸入並排入工作
#   一鍵啟用整條 history 網格流程：HISTORY_PIPELINE_ENABLED=true（見 deploy/deploy.env.example）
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

# HISTORY_PIPELINE_ENABLED=true 開啟 history 頁面所需的完整鏈路；個別旗標仍可覆寫為 false。
if [ "${HISTORY_PIPELINE_ENABLED:-false}" = "true" ]; then
  : "${CWA_HISTORY_CAPTURE_ENABLED:=true}" "${CWA_HISTORY_IMPORT_ENABLED:=true}"
  : "${MOE_HOURLY_CAPTURE_ENABLED:=true}" "${MOE_HOURLY_INCLUDE_CURRENT_DAY:=true}" "${MOE_HOURLY_IMPORT_ENABLED:=true}"
  : "${HISTORY_PLAN_ENABLED:=true}" "${HISTORY_WORKER_ENABLED:=true}" "${HISTORY_RECOVERY_ENABLED:=true}"
  : "${CWA_MODEL_RUN_ID:=${HISTORY_WORKER_RUN_ID:-}}" "${HISTORY_RECOVERY_RUN_ID:=${HISTORY_WORKER_RUN_ID:-}}"
fi
ML_PY="${HISTORY_WORKER_PYTHON:-$REPO_ROOT/ml/.venv/bin/python}"
MOE_CAPTURE_DIR="${MOE_HOURLY_CAPTURE_DIR:-$REPO_ROOT/data/raw/moe-hourly/captures}"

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
if [ "${CWA_REALTIME_CAPTURE_ENABLED:-false}" = "true" ]; then
  if [ -z "${CWA_MODEL_RUN_ID:-}" ]; then
    log "氣象署模型測站原始資料擷取失敗：未設定 CWA_MODEL_RUN_ID"
    failed+=("氣象署模型測站原始資料擷取")
  else
    run_step "氣象署模型測站原始資料擷取" "${CWA_MODEL_PYTHON:-$ML_PY}" \
      -m taoyuan_ml --env-file "$REPO_ROOT/backend/.env" --run-id "$CWA_MODEL_RUN_ID" history-cwa-realtime-capture
  fi
fi
if [ "${CWA_REALTIME_STAGE_ENABLED:-false}" = "true" ]; then
  if [ -z "${CWA_MODEL_RUN_ID:-}" ]; then
    log "氣象署模型測站隔離暫存失敗：未設定 CWA_MODEL_RUN_ID"
    failed+=("氣象署模型測站隔離暫存")
  else
    run_step "氣象署模型測站隔離暫存" "${CWA_MODEL_PYTHON:-$ML_PY}" \
      -m taoyuan_ml --env-file "$REPO_ROOT/backend/.env" --run-id "$CWA_MODEL_RUN_ID" history-cwa-realtime-stage
  fi
fi
if [ "${CWA_HISTORY_CAPTURE_ENABLED:-false}" = "true" ]; then
  if [ -z "${CWA_MODEL_RUN_ID:-}" ]; then
    log "氣象署短期歷史擷取失敗：未設定 CWA_MODEL_RUN_ID"
    failed+=("氣象署短期歷史擷取")
  else
    run_step "氣象署短期歷史擷取" "${CWA_MODEL_PYTHON:-$ML_PY}" \
      -m taoyuan_ml --env-file "$REPO_ROOT/backend/.env" --run-id "$CWA_MODEL_RUN_ID" history-cwa-history-capture
  fi
fi
if [ "${CWA_HISTORY_IMPORT_ENABLED:-false}" = "true" ]; then
  if [ -z "${CWA_MODEL_RUN_ID:-}" ]; then
    log "氣象署短期歷史入庫失敗：未設定 CWA_MODEL_RUN_ID"
    failed+=("氣象署短期歷史入庫")
  else
    run_step "氣象署短期歷史入庫" "$ML_PY" -m taoyuan_ml --env-file "$REPO_ROOT/backend/.env" \
      --run-id "$CWA_MODEL_RUN_ID" history-observation-import cwa-history --recent-files 30
  fi
fi
if [ "${CWA_HISTORY_STAGE_ENABLED:-false}" = "true" ]; then
  if [ -z "${CWA_MODEL_RUN_ID:-}" ]; then
    log "氣象署短期歷史隔離暫存失敗：未設定 CWA_MODEL_RUN_ID"
    failed+=("氣象署短期歷史隔離暫存")
  else
    run_step "氣象署短期歷史隔離暫存" "${CWA_MODEL_PYTHON:-$ML_PY}" \
      -m taoyuan_ml --env-file "$REPO_ROOT/backend/.env" --run-id "$CWA_MODEL_RUN_ID" history-cwa-history-stage
  fi
fi
if [ "${MOE_REALTIME_CAPTURE_ENABLED:-false}" = "true" ]; then
  run_step "環境部原始資料擷取" "$ML_PY" -m taoyuan_ml --env-file "$REPO_ROOT/backend/.env" history-moe-realtime-capture
fi
if [ "${MOE_HOURLY_CAPTURE_ENABLED:-false}" = "true" ]; then
  moe_hourly_args=()
  if [ "${MOE_HOURLY_INCLUDE_CURRENT_DAY:-false}" = "true" ]; then
    moe_hourly_args+=(--include-current-day)
  fi
  run_step "環境部測站小時值擷取" "$ML_PY" -m taoyuan_ml --env-file "$REPO_ROOT/backend/.env" \
    history-moe-hourly-capture --output-dir "$MOE_CAPTURE_DIR" "${moe_hourly_args[@]}"
fi
if [ "${MOE_HOURLY_IMPORT_ENABLED:-false}" = "true" ]; then
  if [ -z "${HISTORY_WORKER_RUN_ID:-}" ]; then
    log "環境部測站小時值入庫失敗：未設定 HISTORY_WORKER_RUN_ID"
    failed+=("環境部測站小時值入庫")
  else
    run_step "環境部測站小時值入庫" "$ML_PY" -m taoyuan_ml --env-file "$REPO_ROOT/backend/.env" \
      --run-id "$HISTORY_WORKER_RUN_ID" history-observation-import moe --directory "$MOE_CAPTURE_DIR" --recent-files 6
  fi
fi
if [ "${HISTORY_PLAN_ENABLED:-false}" = "true" ]; then
  if [ -z "${HISTORY_WORKER_RUN_ID:-}" ] || [ -z "${HISTORY_WORKER_INPUT_ROOT:-}" ]; then
    log "歷史網格排程失敗：缺少 HISTORY_WORKER_RUN_ID 或 HISTORY_WORKER_INPUT_ROOT"
    failed+=("歷史網格排程")
  else
    run_step "歷史網格排程" "$ML_PY" -m taoyuan_ml --env-file "$REPO_ROOT/backend/.env" \
      --run-id "$HISTORY_WORKER_RUN_ID" history-plan --input-root "$HISTORY_WORKER_INPUT_ROOT"
  fi
fi
if [ "${MOE_HOURLY_STAGE_ENABLED:-false}" = "true" ]; then
  run_step "環境部測站小時值暫存" "$ML_PY" -m taoyuan_ml --env-file "$REPO_ROOT/backend/.env" \
    history-moe-hourly-stage --directory "$MOE_CAPTURE_DIR"
fi
if [ "${HISTORY_RECOVERY_ENABLED:-false}" = "true" ]; then
  if [ -z "${HISTORY_RECOVERY_RUN_ID:-}" ]; then
    log "歷史網格自動恢復失敗：未設定 HISTORY_RECOVERY_RUN_ID"
    failed+=("歷史網格自動恢復")
  else
    run_step "歷史網格自動恢復" "${HISTORY_RECOVERY_PYTHON:-$ML_PY}" \
      -m taoyuan_ml --env-file "$REPO_ROOT/backend/.env" --run-id "$HISTORY_RECOVERY_RUN_ID" \
      history-auto-recover --actor scheduled-import
  fi
fi
if [ "${HISTORY_WORKER_ENABLED:-false}" = "true" ]; then
  if [ -z "${HISTORY_WORKER_RUN_ID:-}" ] || [ -z "${HISTORY_WORKER_OWNER:-}" ] || \
     [ -z "${HISTORY_WORKER_INPUT_ROOT:-}" ] || [ -z "${HISTORY_WORKER_ARTIFACT_ROOT:-}" ] || \
     [ -z "${HISTORY_WORKER_MODEL_SHA256:-}" ] || [ -z "${HISTORY_WORKER_SCHEMA_SHA256:-}" ]; then
    log "歷史網格 worker 失敗：缺少必要設定"
    failed+=("歷史網格 worker")
  else
    run_step "歷史網格 worker" "$ML_PY" \
      -m taoyuan_ml --env-file "$REPO_ROOT/backend/.env" --run-id "$HISTORY_WORKER_RUN_ID" \
      history-worker --owner "$HISTORY_WORKER_OWNER" --input-root "$HISTORY_WORKER_INPUT_ROOT" \
      --artifact-root "$HISTORY_WORKER_ARTIFACT_ROOT" --model-sha256 "$HISTORY_WORKER_MODEL_SHA256" \
      --schema-sha256 "$HISTORY_WORKER_SCHEMA_SHA256" --max-jobs "${HISTORY_WORKER_MAX_JOBS:-72}" \
      --lease-seconds "${HISTORY_WORKER_LEASE_SECONDS:-900}"
  fi
fi

# 擷取檔可能尚未匯入（例如匯入失敗或超出每次處理的檔案數），不能依檔案年齡自動刪除。

if [ "${#failed[@]}" -gt 0 ]; then
  log "本次失敗：${failed[*]}"
  exit 1
fi
log "全部完成"
