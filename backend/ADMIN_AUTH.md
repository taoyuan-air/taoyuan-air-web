# 管理員登入與權限

一般民眾免登入即可瀏覽全站；僅 `users.role = 'admin'` 可登入管理（公開註冊已關閉，`POST /api/auth/register` 回 403）。非 admin 舊帳號登入/打 API 回 403，refresh 回 401。

## 權限對照

| 功能 | 未登入 | 管理員 |
| --- | --- | --- |
| 即時空品、地圖、測站列表、時序圖、健康、事件、ML 網格、已發布文章 | ✅ | ✅ |
| 測站下載（`/api/explorer/export`）、歷史資料（`/api/explorer/history`） | ❌ 401 | ✅ |
| IOP 與 CSV（`/api/iop/*`、`/api/uav/*`、`/api/wind-lidar/*`、`/api/mpl/*`） | ❌ 401 | ✅ |
| 文章編輯／審核／草稿、帳號設定（`/api/users/me/*`） | ❌ | ✅ |

## 管理員 CLI（`backend/manage_admin.py`）

於 `~/tyair/taoyuan-air/backend` 執行（帳密採互動輸入，不留 history）：

```bash
.venv/bin/python manage_admin.py <list | create | promote | demote | set-password | reset-2fa | unlock | deactivate | activate>
```
