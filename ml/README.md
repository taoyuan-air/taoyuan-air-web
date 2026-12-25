# 桃園空氣品質 ML

訓練空氣品質與氣象推估模型，並產生網站 `/history` 使用的逐時 PM2.5 網格（3 × 3 km，XGBoost）。網格是小時濃度的空間推估，不是未來預報或日 AQI。

## 架構

```text
訓練：資料庫觀測 → export 資料集 → train 模型 → validate / compare / shap

網格（二擇一）：
  即時計算  後端收到查詢 → 呼叫 ML 產生網格 → 快取
  背景快照  擷取觀測 → 入庫 → history-plan 排入工作 → history-worker 產生並發布 → 後端只讀取快照
```

| 位置 | 用途 |
|---|---|
| `ml/src/taoyuan_ml/data/`、`features/` | 讀取資料、建立特徵 |
| `ml/src/taoyuan_ml/models/`、`spatial/` | 訓練、空間推估 |
| `ml/src/taoyuan_ml/evaluation/`、`reporting/` | 評估、圖表與 SHAP 報告 |
| `ml/src/taoyuan_ml/history/` | `/history` 網格：資料擷取、入庫、排程、發布與重試 |
| `ml/configs/` | 模型參數、鄰近測站清單 |
| `scripts/*regional*.py`、`scripts/download_moe_neighbor_hours.py` | 加入鄰近縣市測站的下載、訓練與比較 |
| `data/processed/ml/<dataset-id>/` | 資料集 |
| `data/models/<run-id>/` | 模型與訓練設定 |
| `data/exports/ml/<run-id>/` | 評估結果與即時計算的網格 |

`data/` 內的資料集、模型與輸出不進 Git，部署時需另外搬移。使用模型時會驗證其資料集，兩者必須一起部署。

## 安裝

需要 Python 3.11 以上，在專案根目錄執行（PowerShell）：

```powershell
python -m venv ml/.venv
.\ml\.venv\Scripts\Activate.ps1
python -m pip install -e "./ml[test]"
```

## 設定

**ML**：將 `ml/.env.example` 複製為 `ml/.env`。也可用 `--env-file backend/.env` 沿用後端設定。

| 變數 | 說明 |
|---|---|
| `DATABASE_URL` | PostgreSQL 連線字串 |
| `ML_DATA_ROOT` | 選填，預設為專案的 `data/` |

**模型參數**：預設值在 [`configs/default.toml`](configs/default.toml)。要覆寫時，在 `export` 或 `train` 前加上 `--config <檔案>`，範例見 [`configs/experiments/`](configs/experiments/)。

**後端**（`backend/.env`）：

| 變數 | 說明 |
|---|---|
| `ML_HISTORY_RUN_ID` | `/history` 使用的模型 run |
| `ML_PYTHON`、`ML_DATA_ROOT` | 選填，預設為 `ml/.venv` 的 Python 與專案的 `data/` |
| `ML_HISTORY_SNAPSHOT_ENABLED` | 啟用背景快照 API，預設 `false` |
| `ML_HISTORY_STORAGE_ROOT` | 快照位置，須與 `HISTORY_WORKER_ARTIFACT_ROOT` 相同 |

**前端**（`frontend-web/.env.local`）：

| 變數 | 說明 |
|---|---|
| `NEXT_PUBLIC_MAPBOX_TOKEN` | Mapbox token |
| `NEXT_PUBLIC_HISTORY_SNAPSHOTS` | 改用背景快照，預設 `false`；修改後需重新建置 |

## 訓練與即時計算

```powershell
python -m taoyuan_ml --dataset-id pm25-data-v1 export --variable pm25
python -m taoyuan_ml --dataset-id pm25-data-v1 --run-id pm25-v1 train --variable pm25
python -m taoyuan_ml --run-id pm25-v1 validate

# 建立 /history 可查詢的時刻，即時計算模式必須先執行
python -m taoyuan_ml --run-id pm25-v1 history-map --catalog
```

- `dataset-id` 與 `run-id` 不能重複使用，更新資料或重新訓練時請取新名稱。
- `--run-id`、`--env-file` 等共用選項放在動作名稱之前。
- 完整指令見 `python -m taoyuan_ml --help`；各動作的選項見 `python -m taoyuan_ml <動作> --help`。

## 背景快照

由 `scripts/run_data_imports.sh` 定期執行，維護近 72 小時的網格。

1. 執行 `database/migrate_history_grid_jobs.sql`，再執行 `database/migrate_history_grid_recovery.sql`。
2. 在 `backend/.env` 設定 `DATABASE_URL`、`MOE_API_KEY` 與 `CWA_API_KEY`。
3. 依 [`deploy/deploy.env.example`](../deploy/deploy.env.example) 填寫 `HISTORY_WORKER_*`，並設定 `HISTORY_PIPELINE_ENABLED=true`。
4. 確認快照已產生後，啟用上述後端與前端的快照設定。

## 測試

```powershell
python -m pytest ml/tests -q
```

需要 PostgreSQL 的測試預設略過；設定 `HISTORY_STAGING_TEST_URL` 指向獨立的測試資料庫才會執行，請勿使用正式資料庫。
