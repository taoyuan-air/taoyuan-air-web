export type HistorySlot = { time: string; status: string; snapshot_id: string | null };
type RefreshDecision = { action: 'keep' | 'cancel' } | { action: 'load'; time: string; snapshotId: string | null };

/** Reconcile a catalog update with the displayed and in-flight grid versions. */
export function latestRefresh(time: string, snapshotId: string | null, displayed: string, pending: string): RefreshDecision {
  const key = `${time}|${snapshotId ?? ''}`;
  if (pending === key) return { action: 'keep' };
  if (displayed === key) return { action: pending ? 'cancel' : 'keep' };
  return { action: 'load', time, snapshotId };
}

/** Follow the requested hour while loading, otherwise update the displayed hour. */
export function historyRefresh(slots: HistorySlot[], displayed: string, pending: string): RefreshDecision {
  const active = pending || displayed;
  if (!active) return { action: 'keep' };
  const time = active.split('|')[0];
  const slot = slots.find(item => item.time.slice(0, 16) === time && item.status === 'ready' && item.snapshot_id);
  if (!slot?.snapshot_id || active === `${time}|${slot.snapshot_id}`) return { action: 'keep' };
  return { action: 'load', time, snapshotId: slot.snapshot_id };
}
