'use client';

import React, { createContext, useContext, useEffect, useState, useCallback } from 'react';
import { authApi, readApiError } from './api-client';
import { isAdmin as isAdminUser, type AuthFeatures, type UserProfile } from './auth-utils';

/** 登入結果：完成、需要輸入 2FA 驗證碼、或失敗 */
export type LoginResult =
  | { status: 'ok' }
  | { status: 'two_factor'; challengeToken: string }
  | { status: 'error'; error: string };

interface AuthContextValue {
  user: UserProfile | null;
  /** 目前登入者是不是管理員（只有管理員有帳號，所以登入即是管理員） */
  isAdmin: boolean;
  loading: boolean;
  features: AuthFeatures | null;
  login: (email: string, password: string) => Promise<LoginResult>;
  verifyTwoFactor: (challengeToken: string, code: string) => Promise<LoginResult>;
  logout: () => Promise<void>;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [features, setFeatures] = useState<AuthFeatures | null>(null);
  const [loading, setLoading] = useState(true);

  const refreshUser = useCallback(async () => {
    try {
      const res = await authApi.me();
      setUser(res.ok ? await res.json() : null);
    } catch {
      setUser(null);
    }
  }, []);

  useEffect(() => {
    let isMounted = true;
    (async () => {
      try {
        const [, featRes] = await Promise.all([refreshUser(), authApi.features().catch(() => null)]);
        if (isMounted && featRes?.ok) setFeatures(await featRes.json());
      } finally {
        if (isMounted) setLoading(false);
      }
    })();
    return () => {
      isMounted = false;
    };
  }, [refreshUser]);

  const login = useCallback(
    async (email: string, password: string): Promise<LoginResult> => {
      const res = await authApi.login({ email, password });
      if (!res.ok) return { status: 'error', error: await readApiError(res, '登入失敗') };
      const data = await res.json();
      if (data.two_factor_required && data.challenge_token) {
        return { status: 'two_factor', challengeToken: data.challenge_token };
      }
      await refreshUser();
      return { status: 'ok' };
    },
    [refreshUser],
  );

  const verifyTwoFactor = useCallback(
    async (challengeToken: string, code: string): Promise<LoginResult> => {
      const res = await authApi.loginTwoFactor({ challenge_token: challengeToken, code });
      if (!res.ok) return { status: 'error', error: await readApiError(res, '驗證失敗') };
      await refreshUser();
      return { status: 'ok' };
    },
    [refreshUser],
  );

  const logout = useCallback(async () => {
    await authApi.logout();
    setUser(null);
  }, []);

  return (
    <AuthContext.Provider
      value={{ user, isAdmin: isAdminUser(user), loading, features, login, verifyTwoFactor, logout, refreshUser }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
