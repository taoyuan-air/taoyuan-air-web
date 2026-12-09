---
title: Taoyuan Air 登入功能完整設置指南

---

> **文件定位（2026-12-09 更新）**
>
> 本文件只保留登入/登出功能、使用者資料表遷移與 FastAPI 設置紀錄。
> Web 前端環境變數、啟動方式與數據檢索目前狀態，請以
> `README.md` 為準。


## 歷史更新紀錄

### 2026-06-18 更新

修改資料庫結構: 把 age_range 移除，新增 birth_date

若已經跑過 sql，須執行：
```bash
# 新增 birth_date
docker exec -i taoyuan-air-db psql -U taoyuan_user -d taoyuan_air -c "ALTER TABLE users ADD COLUMN IF NOT EXISTS birth_date DATE;"

# 移除 age_range
docker exec -i taoyuan-air-db psql -U taoyuan_user -d taoyuan_air -c "ALTER TABLE users DROP COLUMN IF EXISTS age_range;"
```

### 2026-11 更新
- API keys 移到後端，前端不再使用 `NEXT_PUBLIC_CWA_API_KEY`、`NEXT_PUBLIC_MOE_API_KEY`
- 後端新增 `gov_cache` 機制，每小時預先抓取政府 API 資料
- 新增健康防護頁、儀器觀測頁



# 完整操作指南

## 目錄
1. 最終資料夾結構
2. 步驟一：安裝依賴
3. 步驟二：資料庫腳本
4. 步驟三：啟動與測試



## 1. 最終資料夾結構

```
taoyuan-air/
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── database.py
│   │   ├── models/
│   │   │   ├── __init__.py
│   │   │   └── user.py
│   │   ├── schemas/
│   │   │   ├── __init__.py
│   │   │   └── user.py
│   │   ├── routers/
│   │   │   ├── __init__.py
│   │   │   ├── auth.py
│   │   │   ├── user.py
│   │   │   ├── moe.py          # 環境部 API（快取）
│   │   │   ├── cwa.py          # 氣象署 API（快取）
│   │   │   └── ...             # 其他路由
│   │   ├── core/
│   │   │   ├── __init__.py
│   │   │   ├── security.py
│   │   │   └── deps.py
│   │   └── services/
│   │       ├── __init__.py
│   │       ├── gov_cache.py    # 政府 API 快取服務
│   │       ├── naqo_client.py
│   │       └── naqo_quality.py
│   ├── api_cache/              # 政府 API 快取檔案（不進 git）
│   │   └── gov_api_cache.json
│   ├── requirements.txt
│   └── .env                     # 自行建立（不進 git）
│
├── database/
│   ├── auth_schema.sql          # 使用者帳號、refresh_tokens
│   └── ...                      # 其他 schema
│
├── frontend-web/
│   └── src/
│       ├── app/
│       │   ├── (auth)/          # 認證 route group
│       │   │   ├── login/
│       │   │   │   └── page.tsx
│       │   │   └── register/
│       │   │       └── page.tsx
│       │   ├── dashboard/
│       │   ├── map/
│       │   ├── explorer/
│       │   ├── health/          # 健康防護頁
│       │   ├── instruments/     # 儀器觀測頁
│       │   ├── events/
│       │   ├── notifications/
│       │   ├── settings/
│       │   │   └── page.tsx     # 修改
│       │   └── layout.tsx       # 修改
│       ├── components/
│       │   ├── auth/
│       │   │   └── AuthGuard.tsx
│       │   └── ...
│       ├── lib/
│       │   ├── auth-context.tsx
│       │   ├── api-client.ts
│       │   └── auth-utils.ts
│       └── middleware.ts        # 路由保護（專案根層 src/）
```



## 2. 步驟一：安裝依賴

確保資料夾結構存在：

```bash
mkdir -p backend/app/models backend/app/schemas backend/app/routers backend/app/core backend/app/services
mkdir -p backend/api_cache
```

**`backend/requirements.txt`** 內容：

```
fastapi==0.115.5
uvicorn[standard]==0.32.1
sqlalchemy==2.0.36
greenlet==3.1.1
asyncpg==0.30.0
alembic==1.14.0
python-jose[cryptography]==3.3.0
passlib[bcrypt]==1.7.4
python-multipart==0.0.12
pydantic[email]==2.10.3
pydantic-settings==2.6.1
python-dotenv==1.0.1
httpx==0.28.1
bcrypt==4.0.1
pandas==2.2.3
numpy==1.26.4
```

安裝步驟：

```bash
cd backend
python -m venv venv

# Windows
venv\Scripts\activate
# macOS / Linux
source venv/bin/activate

pip install -r requirements.txt
```



## 3. 步驟二：資料庫腳本

### `database/auth_schema.sql`

```sql
-- 使用者帳號表
CREATE TABLE IF NOT EXISTS users (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    username            VARCHAR(50) NOT NULL,
    email               VARCHAR(255) NOT NULL UNIQUE,
    hashed_password     TEXT NOT NULL,
    birth_date          DATE,
    gender              VARCHAR(10),
    default_district    VARCHAR(20),
    sensitivity         VARCHAR(20) DEFAULT '一般民眾',
    has_respiratory     BOOLEAN DEFAULT FALSE,
    two_factor_enabled  BOOLEAN DEFAULT FALSE,
    notif_pm25          BOOLEAN DEFAULT TRUE,
    notif_aqi           BOOLEAN DEFAULT TRUE,
    notif_health        BOOLEAN DEFAULT FALSE,
    notif_system        BOOLEAN DEFAULT TRUE,
    is_active           BOOLEAN DEFAULT TRUE,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW(),
    password_changed_at TIMESTAMPTZ DEFAULT NOW(),
    has_elderly         BOOLEAN DEFAULT FALSE,
    has_child           BOOLEAN DEFAULT FALSE
);

-- Refresh Token 表
CREATE TABLE IF NOT EXISTS refresh_tokens (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash  TEXT NOT NULL UNIQUE,
    expires_at  TIMESTAMPTZ NOT NULL,
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    revoked     BOOLEAN DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
CREATE INDEX IF NOT EXISTS idx_refresh_tokens_user_id ON refresh_tokens(user_id);
CREATE INDEX IF NOT EXISTS idx_refresh_tokens_hash ON refresh_tokens(token_hash);

-- 自動更新 updated_at
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trigger_users_updated_at
    BEFORE UPDATE ON users
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
```

執行方式：

```bash
# 確保 docker-compose 已啟動
docker-compose up -d

# 執行 SQL（將 <你的POSTGRES_USER> 替換為實際使用者名稱）
docker exec -i taoyuan-air-db psql -U <你的POSTGRES_USER> -d taoyuan_air < database/auth_schema.sql
```



## 4. 步驟三：FastAPI 後端設定

### `backend/.env`
```env
# 資料庫連線（依實際設定調整）
DATABASE_URL=postgresql+asyncpg://你的USER:你的PASSWORD@localhost:5432/taoyuan_air

# JWT 設定
SECRET_KEY=請換成一個至少64字元的隨機字串
ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30
REFRESH_TOKEN_EXPIRE_DAYS=7

# CORS
FRONTEND_URL=http://localhost:3000

# Cookie 設定（本機開發）
COOKIE_SECURE=false
COOKIE_SAMESITE=lax
COOKIE_PATH=/

# 政府 API Key（可選，未設定時使用模擬資料）
MOE_API_KEY=
CWA_API_KEY=
```

產生隨機 SECRET_KEY：

```bash
python -c "import secrets; print(secrets.token_hex(64))"
```


## 4. 步驟三：啟動與測試

### 啟動順序

```bash
# 1. 啟動資料庫
docker-compose up -d

# 2. 執行 auth schema
docker exec -i taoyuan-air-db psql -U <USER> -d taoyuan_air < database/auth_schema.sql

# 3. 啟動 FastAPI 後端
cd backend
source venv/bin/activate  # 或 Windows: venv\Scripts\activate
uvicorn app.main:app --reload --port 8001

# 4. 啟動 Next.js（另開 terminal）
cd frontend-web
npm install  # 首次需要
npm run dev
```

### 驗證 API 正常運作

```bash
# 健康檢查
curl http://localhost:8001/health

# 查看 API 文件
open http://localhost:8001/docs   # macOS
# 或在瀏覽器開啟 http://localhost:8001/docs
```

### 安全測試（在瀏覽器）

1. 直接前往 `http://localhost:3000/map` → 應跳轉到 `/auth/login`
2. 直接前往 `http://localhost:3000/dashboard` → 應正常顯示（訪客可看）
3. 註冊新帳號 → 應成功並自動登入
4. 輸入錯誤密碼登入 → 應顯示「電子郵件或密碼錯誤」
5. 正確登入後前往 `/map` → 應正常顯示
6. 在 Settings 修改通知偏好，儲存後登出再登入 → 設定應保留
7. 在 Settings 修改密碼，用新密碼重新登入 → 應成功

### 檢查快取狀態

```bash
# 查看 gov_cache 快取檔案
cat backend/api_cache/gov_api_cache.json | python -m json.tool

# 查看快取時間
cat backend/api_cache/gov_api_cache.json | grep -E '"cachedAt"|"dataTime"'
```

