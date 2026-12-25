export type ParticipatingStation = { station_id: string; latitude: number; longitude: number };
export type StationStatus = 'participating' | 'idle' | 'unknown';

// Snapshot coordinates come from the same station metadata as the reference list,
// so a ~100 m tolerance only absorbs float rounding, not different stations.
const MATCH_DEGREES = 0.001;

/**
 * Match reference station positions against the stations a snapshot recorded.
 * Without snapshot metadata (legacy on-demand grids) every status is 'unknown'.
 */
export function stationParticipation(reference: [number, number][], participating: ParticipatingStation[] | undefined):
  { statuses: StationStatus[]; extras: ParticipatingStation[] } {
  if (!Array.isArray(participating)) return { statuses: reference.map(() => 'unknown'), extras: [] };
  const used = new Set<number>();
  const statuses = reference.map(([lon, lat]) => {
    const index = participating.findIndex((station, i) => !used.has(i)
      && Math.abs(station.longitude - lon) <= MATCH_DEGREES && Math.abs(station.latitude - lat) <= MATCH_DEGREES);
    if (index < 0) return 'idle' as const;
    used.add(index);
    return 'participating' as const;
  });
  return { statuses, extras: participating.filter((_, i) => !used.has(i)) };
}
