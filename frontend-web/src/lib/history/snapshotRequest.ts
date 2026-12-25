import type { HistorySlot } from './refresh';

type SnapshotCatalog = { slots?: HistorySlot[]; latest_ready?: string | null; latest_snapshot_id?: string | null };

export async function readHistoryResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.detail === 'string' ? body.detail : `服務暫時無法使用（${response.status}）`);
  }
  return response.json() as Promise<T>;
}

/** Retry a revision conflict once, and only for the same requested hour. */
export async function loadSnapshotGrid<T>(base: string, time: string, snapshotId: string,
  signal: AbortSignal, fetcher: typeof fetch = fetch): Promise<{ grid: T; snapshotId: string }> {
  const gridUrl = (id: string) => `${base}/grid?${new URLSearchParams({ time, snapshot_id: id })}`;
  const options: RequestInit = { signal, cache: 'no-store' };
  const first = await fetcher(gridUrl(snapshotId), options);
  if (first.status !== 409) return { grid: await readHistoryResponse<T>(first), snapshotId };
  const catalog = await readHistoryResponse<SnapshotCatalog>(await fetcher(`${base}/catalog`, options));
  const slot = catalog.slots?.find(item => item.time.slice(0, 16) === time && item.status === 'ready');
  const updated = slot?.snapshot_id ??
    (catalog.latest_ready?.slice(0, 16) === time ? catalog.latest_snapshot_id : null);
  if (!updated || updated === snapshotId) {
    await readHistoryResponse(first);
    throw new Error('無法取得更新後的網格版本。');
  }
  const grid = await readHistoryResponse<T>(await fetcher(gridUrl(updated), options));
  return { grid, snapshotId: updated };
}
