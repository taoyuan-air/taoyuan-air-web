# 管理員登入與權限

一般民眾**不需要帳號**就能使用全站；只有管理員（政府、老師、系統管理者）有帳號。
角色只剩 `admin` 一種：`users.role = 'admin'` 才能登入。

## 權限對照

| 功能 | 未登入 | 管理員 |
| --- | --- | --- |
| 即時空品、地圖、測站列表、時序圖、健康、高污染事件、ML 歷史網格 | ✅ | ✅ |
| 閱讀已發布的文章 | ✅ | ✅ |
| 測站列表「下載資料」（`/api/explorer/export`） | ❌ 401 | ✅ |
| IOP 資料與 CSV（`/api/iop/*`、`/api/uav/*`、`/api/wind-lidar/*`、`/api/mpl/*`） | ❌ 401 | ✅ |
| `/api/explorer/history`（最多 90 天全站資料） | ❌ 401 | ✅ |
| 寫文章、審核、下架、刪除；看草稿與待審修訂 | ❌ | ✅ |
| 帳號設定（`/api/users/me/*`） | ❌ | ✅ |

已登入但不是管理員的舊帳號：登入回 403，舊 cookie 打管理員 API 回 403，refresh 回 401。

## 管理員帳號（`backend/manage_admin.py`）

公開註冊已關閉（`POST /api/auth/register` 回 403）。帳號由現有管理員在 VM 上建立：

```bash
cd ~/tyair/taoyuan-air/backend
.venv/bin/python manage_admin.py list           # 列出所有帳號
.venv/bin/python manage_admin.py create         # 建立新管理員
.venv/bin/python manage_admin.py promote        # 既有帳號 → 管理員
.venv/bin/python manage_admin.py demote         # 拿掉管理員權限（登出所有裝置）
.venv/bin/python manage_admin.py set-password   # 重設密碼（寄信未設定時用）
.venv/bin/python manage_admin.py reset-2fa      # 關閉 2FA（手機遺失時用）
.venv/bin/python manage_admin.py unlock         # 解除登入失敗鎖定
.venv/bin/python manage_admin.py deactivate     # 停用（登出所有裝置）
.venv/bin/python manage_admin.py activate       # 重新啟用
```

email 和密碼都用輸入的，不會留在 shell 歷史紀錄。

## 前端串接（API 對照）

所有請求都要 `credentials: 'include'`（登入狀態放在 httpOnly cookie）。

### 啟動時

`GET /api/auth/features`（公開）

```json
{ "registration_open": false, "mail_enabled": false, "two_factor_available": true }
```

- `registration_open: false` → 拿掉註冊頁和所有「註冊」連結
- `mail_enabled: false` → 登入頁不顯示「忘記密碼」，帳號設定不顯示「驗證 email」

### 登入（兩步）

1. `POST /api/auth/login` `{ email, password }`
   - 沒開 2FA：`{ access_token, two_factor_required: false }`，cookie 已設好，完成
   - 有開 2FA：`{ access_token: null, two_factor_required: true, challenge_token }`，**cookie 還沒設**，顯示「輸入驗證碼」畫面
   - 403 `此帳號沒有管理權限…`：舊的一般帳號
   - 429：失敗太多次被鎖定，或請求太頻繁（每分鐘 10 次）
2. `POST /api/auth/login/2fa` `{ challenge_token, code }`（code 是 App 上的 6 位數）
   - 成功：同上，cookie 已設好
   - 401 `驗證碼錯誤`：可以重試；401 `驗證逾時，請重新登入`：challenge 超過 5 分鐘，回到第 1 步
   - 驗證碼錯誤也會累計失敗次數，10 次鎖 10 分鐘

### 帳號設定：兩步驟驗證

`GET /api/auth/me` 的 `two_factor_enabled` 判斷目前狀態。

開啟：
1. `POST /api/auth/2fa/setup` `{ password }` → `{ secret, otpauth_uri, qr_svg }`
   - `qr_svg` 是 SVG 字串，可用 `<img src={"data:image/svg+xml;utf8," + encodeURIComponent(qr_svg)} />` 顯示
   - `secret` 給無法掃描時手動輸入
2. 使用者用 App 掃描後，`POST /api/auth/2fa/enable` `{ code }` → 回傳更新後的使用者

關閉：`POST /api/auth/2fa/disable` `{ password, code }`

舊的 `PATCH /api/users/me/security` 傳 `two_factor_enabled` 會回 400，請拿掉那個開關。改密碼仍用 `/me/security`。

### 忘記密碼（`mail_enabled` 為 true 時才顯示）

1. 登入頁「忘記密碼」：`POST /api/auth/password/forgot` `{ email }`
   - 不論 email 是否存在都回一樣的訊息（避免被拿來猜帳號），直接顯示 `message` 即可
   - 503：寄信尚未設定
2. 信裡的連結：`{APP_PUBLIC_URL}/reset-password?token=...`，**前端需要新增這個頁面**
   - `POST /api/auth/password/reset` `{ token, new_password, new_password_confirm }`
   - 成功後所有裝置都要重新登入（2FA 仍然有效）

### email 驗證（`mail_enabled` 為 true 時才顯示）

- 帳號設定「驗證 email」：`POST /api/auth/email/verify-request`
- 信裡的連結：`{APP_PUBLIC_URL}/verify-email?token=...`，**前端需要新增這個頁面**，呼叫 `POST /api/auth/email/verify` `{ token }`
- `GET /api/auth/me` 的 `email_verified_at` 不是 null 就是已驗證；改 email 後會變回 null

### 頁面調整建議

| 頁面／元件 | 調整 |
| --- | --- |
| 首頁、地圖、測站列表、健康、事件紀錄、歷史、儀器 | 拿掉整頁的 AuthGuard |
| 事件紀錄的 IOP 區塊 | 只有管理員顯示（或顯示「管理員登入後可瀏覽」） |
| 測站列表「下載資料」按鈕 | 只有管理員顯示 |
| 文章 | 閱讀公開；編輯、審核按鈕只給 `role === 'admin'`（`canEditArticles` 拿掉 moderator） |
| `/register` | 移除 |
| `/notifications` | 移除 |
| `/settings` | 只給管理員；保留個人資料、改密碼、2FA；拿掉通知與健康設定 |
| 導覽列 | 「登入」改成不顯眼的「管理員登入」 |

## 寄信設定（`backend/.env`）

`SMTP_HOST`、`SMTP_FROM` 都有值才會啟用。Gmail 範例（要先開兩步驟驗證並產生「應用程式密碼」）：

```
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=寄件信箱
SMTP_PASSWORD=應用程式密碼
SMTP_FROM=寄件信箱
SMTP_STARTTLS=true
APP_PUBLIC_URL=https://<網域>/tyair
```

設定後 `pm2 restart` 後端。可以先確認 VM 連得到寄信伺服器：
`timeout 5 bash -c '</dev/tcp/smtp.gmail.com/587' && echo 通`

## 安全設計

- TOTP 密鑰用 Fernet 加密後存放；金鑰來自 `TOTP_ENCRYPTION_KEY`（未設定時由 `SECRET_KEY` 推導）
- 同一組驗證碼不能重複使用；允許手機時間前後誤差 30 秒
- 重設密碼、email 驗證的 token 只存 sha256，30 分鐘／24 小時過期，用過即失效
- 重設密碼會登出所有裝置，並讓進行中的 2FA 登入失效
- 登入、2FA、忘記密碼、重設都有每分鐘次數限制（slowapi）
