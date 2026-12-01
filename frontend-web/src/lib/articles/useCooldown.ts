'use client';

import { useState, useEffect, useRef } from 'react';
import { articlesApi } from './index';

interface CooldownState {
  remaining: number;   // 秒數，0 表示可送審
  active: boolean;
  refresh: () => void;
}

export function useCooldown(): CooldownState {
  const [remaining, setRemaining] = useState(0);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const startCountdown = (seconds: number) => {
    if (intervalRef.current) clearInterval(intervalRef.current);
    if (seconds <= 0) {
      setRemaining(0);
      return;
    }
    setRemaining(seconds);
    intervalRef.current = setInterval(() => {
      setRemaining(prev => {
        if (prev <= 1) {
          clearInterval(intervalRef.current!);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
  };

  const refresh = async () => {
    try {
      const { retryAfterSeconds } = await articlesApi.getSubmitCooldown();
      startCountdown(retryAfterSeconds);
    } catch {
      // 忽略錯誤，保持現有狀態
    }
  };

  useEffect(() => {
    refresh();
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return { remaining, active: remaining > 0, refresh };
}

export function formatCountdown(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}
