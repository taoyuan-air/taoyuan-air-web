import { NextRequest, NextResponse } from 'next/server';

// 已移除的頁面：舊書籤導到新的位置（註冊已關閉、通知頁已移除）
const REMOVED: Record<string, string> = {
  '/register': '/login',
  '/notifications': '/dashboard',
};

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;

  // 用 nextUrl.clone() 而非 new URL(...)，確保 basePath（例如 /tyair）不會在 redirect 時被丟掉
  if (REMOVED[pathname]) {
    const url = request.nextUrl.clone();
    url.pathname = REMOVED[pathname];
    url.search = '';
    return NextResponse.redirect(url);
  }

  // 已登入的管理員造訪登入頁，由登入頁自己判斷後導回（cookie 存在不代表是管理員）
  return NextResponse.next();
}

export const config = {
  matcher: ['/((?!api|_next/static|_next/image|favicon.ico).*)'],
};
