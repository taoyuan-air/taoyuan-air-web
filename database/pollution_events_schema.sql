-- 歷史高污染事件（事件紀錄頁上半部）
-- 資料來源：老師提供的事件列表（臭氧、PM2.5），環境部桃園 6 站：中壢、大園、平鎮、桃園、觀音、龍潭
-- 匯入程式：scripts/import_pollution_events.py
-- 可重複執行：表、索引用 IF NOT EXISTS；view 用 CREATE OR REPLACE
--
-- 執行（VM）：
--   docker exec -i taoyuan-air-db psql -U taoyuan_user -d taoyuan_air -v ON_ERROR_STOP=1 < database/pollution_events_schema.sql
--
-- 原始檔欄位對照：
--   區域事件編號 → event_no（每種污染物各自從 1 編號）
--   開始日期 / 結束日期 → start_date / end_date
--   事件總天數 → total_days（= end_date - start_date + 1）
--   達標測站數 → station_count（= 達標測站的數量）
--   達標測站 → pollution_event_stations（一站一列）
--   季節 → season（春季 3–5 月、夏季 6–8 月、秋季 9–11 月、冬季 12–2 月，依開始日期）
--   右側「達標測站數量 / 事件數 / 比例」是統計結果，不存；用 view pollution_event_stats 查

BEGIN;

-- ─────────────────────────────────────────────────────────────────────────────
-- 1. 事件（一個事件一列）
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS pollution_events (
    event_id       SERIAL       PRIMARY KEY,
    pollutant      VARCHAR(10)  NOT NULL CHECK (pollutant IN ('O3', 'PM2.5')),
    event_no       INTEGER      NOT NULL,                 -- 原始檔「區域事件編號」
    start_date     DATE         NOT NULL,
    end_date       DATE         NOT NULL,
    total_days     SMALLINT     NOT NULL,
    station_count  SMALLINT     NOT NULL CHECK (station_count BETWEEN 1 AND 6),
    season         VARCHAR(4)   NOT NULL CHECK (season IN ('春季', '夏季', '秋季', '冬季')),
    source_file    VARCHAR(255),
    created_at     TIMESTAMP    NOT NULL DEFAULT NOW(),
    UNIQUE (pollutant, event_no),
    CHECK (end_date >= start_date),
    CHECK (total_days = end_date - start_date + 1)
);

CREATE INDEX IF NOT EXISTS idx_pollution_events_date ON pollution_events (start_date DESC);
CREATE INDEX IF NOT EXISTS idx_pollution_events_pollutant ON pollution_events (pollutant, start_date DESC);

-- ─────────────────────────────────────────────────────────────────────────────
-- 2. 事件達標測站（一個事件 × 一站一列）
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS pollution_event_stations (
    event_id  INTEGER      NOT NULL REFERENCES pollution_events(event_id) ON DELETE CASCADE,
    station   VARCHAR(20)  NOT NULL,                      -- 環境部測站名（同 /api/moe 的 sitename，如「中壢」）
    PRIMARY KEY (event_id, station)
);

CREATE INDEX IF NOT EXISTS idx_pollution_event_stations_station ON pollution_event_stations (station);

-- ─────────────────────────────────────────────────────────────────────────────
-- 3. View：網頁列表用（測站合併成一欄）
-- ─────────────────────────────────────────────────────────────────────────────
CREATE OR REPLACE VIEW pollution_events_list AS
SELECT
    e.event_id,
    e.pollutant,
    e.event_no,
    e.start_date,
    e.end_date,
    e.total_days,
    e.station_count,
    e.season,
    EXTRACT(YEAR FROM e.start_date)::INT                      AS year,
    ARRAY_AGG(s.station ORDER BY s.station)                   AS stations
FROM pollution_events e
LEFT JOIN pollution_event_stations s USING (event_id)
GROUP BY e.event_id;

-- 統計（原始檔右側那張表）：各污染物依達標測站數的事件數與比例
CREATE OR REPLACE VIEW pollution_event_stats AS
SELECT
    pollutant,
    station_count,
    COUNT(*)                                                              AS events,
    ROUND(COUNT(*)::NUMERIC / SUM(COUNT(*)) OVER (PARTITION BY pollutant), 4) AS ratio
FROM pollution_events
GROUP BY pollutant, station_count;

COMMENT ON TABLE pollution_events         IS '歷史高污染事件（臭氧、PM2.5），老師提供的事件列表';
COMMENT ON TABLE pollution_event_stations IS '高污染事件的達標測站';

COMMIT;
