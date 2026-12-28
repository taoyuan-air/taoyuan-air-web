"""
管理員帳號工具（在 VM 上執行；一般民眾不需要帳號，也已關閉公開註冊）

用法（在 backend 資料夾）：
    .venv/bin/python manage_admin.py list
    .venv/bin/python manage_admin.py create          # 建立新管理員（會問 email、名稱、密碼）
    .venv/bin/python manage_admin.py promote         # 把既有帳號設為管理員
    .venv/bin/python manage_admin.py demote          # 拿掉管理員權限（並登出所有裝置）
    .venv/bin/python manage_admin.py set-password    # 幫忙重設密碼（寄信功能還沒設定時用）
    .venv/bin/python manage_admin.py reset-2fa       # 關閉某帳號的兩步驟驗證（手機遺失時用）
    .venv/bin/python manage_admin.py unlock          # 解除登入失敗鎖定
    .venv/bin/python manage_admin.py deactivate      # 停用帳號（並登出所有裝置）
    .venv/bin/python manage_admin.py activate        # 重新啟用帳號

email 一律用輸入的方式，不要寫在指令後面，避免留在 shell 歷史紀錄。
密碼用 getpass 輸入，畫面不會顯示。
"""
import asyncio
import getpass
import sys
from datetime import datetime, timezone

from sqlalchemy import delete, select

from app.core.security import hash_password
from app.database import AsyncSessionLocal, engine
from app.models.user import RefreshToken, User

ADMIN = "admin"


def ask_email() -> str:
    email = input("email: ").strip().lower()
    if "@" not in email:
        sys.exit("email 格式不正確")
    return email


def ask_password() -> str:
    pw = getpass.getpass("新密碼（至少 8 個字元，畫面不會顯示）: ")
    if len(pw) < 8:
        sys.exit("密碼至少需要 8 個字元")
    if getpass.getpass("再輸入一次: ") != pw:
        sys.exit("兩次密碼輸入不一致")
    return pw


async def get_user(db, email: str) -> User:
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if not user:
        sys.exit("找不到這個 email 的帳號")
    return user


async def logout_everywhere(db, user: User) -> None:
    await db.execute(delete(RefreshToken).where(RefreshToken.user_id == user.id))


async def cmd_list(db) -> None:
    rows = (await db.execute(select(User).order_by(User.role, User.created_at))).scalars().all()
    print(f"{'username':20} {'role':8} {'啟用':4} {'2FA':4} {'email 已驗證':10}")
    for u in rows:
        print(f"{u.username[:20]:20} {u.role:8} {'是' if u.is_active else '否':4} "
              f"{'是' if (u.two_factor_enabled and u.totp_secret_enc) else '否':4} "
              f"{'是' if u.email_verified_at else '否'}")


async def cmd_create(db) -> None:
    email = ask_email()
    if (await db.execute(select(User).where(User.email == email))).scalar_one_or_none():
        sys.exit("這個 email 已經有帳號了，要設為管理員請用 promote")
    username = input("顯示名稱: ").strip()
    if not username:
        sys.exit("顯示名稱不能空白")
    db.add(User(username=username[:50], email=email, hashed_password=hash_password(ask_password()), role=ADMIN))
    print("已建立管理員帳號。登入後建議到帳號設定開啟兩步驟驗證。")


async def cmd_promote(db) -> None:
    user = await get_user(db, ask_email())
    user.role = ADMIN
    print(f"{user.username} 已設為管理員")


async def cmd_demote(db) -> None:
    user = await get_user(db, ask_email())
    user.role = "user"
    await logout_everywhere(db, user)
    print(f"{user.username} 已拿掉管理員權限，並登出所有裝置")


async def cmd_set_password(db) -> None:
    user = await get_user(db, ask_email())
    user.hashed_password = hash_password(ask_password())
    user.password_changed_at = datetime.now(timezone.utc)
    user.failed_login_count = 0
    user.locked_until = None
    await logout_everywhere(db, user)
    print(f"{user.username} 的密碼已重設，所有裝置都需要重新登入")


async def cmd_reset_2fa(db) -> None:
    user = await get_user(db, ask_email())
    user.two_factor_enabled = False
    user.totp_secret_enc = None
    user.totp_pending_enc = None
    user.totp_last_counter = None
    await logout_everywhere(db, user)
    print(f"{user.username} 的兩步驟驗證已關閉，請對方登入後重新設定")


async def cmd_unlock(db) -> None:
    user = await get_user(db, ask_email())
    user.failed_login_count = 0
    user.locked_until = None
    print(f"{user.username} 已解除鎖定")


async def cmd_deactivate(db) -> None:
    user = await get_user(db, ask_email())
    user.is_active = False
    await logout_everywhere(db, user)
    print(f"{user.username} 已停用，並登出所有裝置")


async def cmd_activate(db) -> None:
    user = await get_user(db, ask_email())
    user.is_active = True
    print(f"{user.username} 已重新啟用")


COMMANDS = {
    "list": cmd_list,
    "create": cmd_create,
    "promote": cmd_promote,
    "demote": cmd_demote,
    "set-password": cmd_set_password,
    "reset-2fa": cmd_reset_2fa,
    "unlock": cmd_unlock,
    "deactivate": cmd_deactivate,
    "activate": cmd_activate,
}


async def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in COMMANDS:
        print(__doc__)
        sys.exit(1)
    async with AsyncSessionLocal() as db:
        await COMMANDS[sys.argv[1]](db)
        await db.commit()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
