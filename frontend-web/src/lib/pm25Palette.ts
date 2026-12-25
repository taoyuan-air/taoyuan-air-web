/** Global 2 µg/m³ steps follow one color ramp across concentration bands. */
export const PM25_COLOR_STEP = 2;
export const PM25_BANDS = [
  { lower: 0, upper: 12.5, range: '0–12.4', light: '#50a65b', dark: '#e4cb48' },
  { lower: 12.5, upper: 30.5, range: '12.5–30.4', light: '#e4cb48', dark: '#ed943e' },
  { lower: 30.5, upper: 50.5, range: '30.5–50.4', light: '#ed943e', dark: '#dc5b4e' },
  { lower: 50.5, upper: 125.5, range: '50.5–125.4', light: '#dc5b4e', dark: '#9454aa' },
  { lower: 125.5, upper: 225.5, range: '125.5–225.4', light: '#9454aa', dark: '#8e3459' },
  { lower: 225.5, upper: 325.5, range: '225.5–325.4', light: '#8e3459', dark: '#68213f' },
  { lower: 325.5, upper: 500.5, range: '325.5+', light: '#68213f', dark: '#3d1c32' },
] as const;

function shade(band: typeof PM25_BANDS[number], value: number): string {
  const fraction = Math.min(Math.max((value - band.lower) / (band.upper - band.lower), 0), 1);
  const channels = [1, 3, 5].map(offset => {
    const start = parseInt(band.light.slice(offset, offset + 2), 16);
    const end = parseInt(band.dark.slice(offset, offset + 2), 16);
    return Math.round(start + (end - start) * fraction).toString(16).padStart(2, '0');
  });
  return `#${channels.join('')}`;
}

/** Use the same half-up rounding for readings and concentration classification. */
export function roundPm25(value: number): number {
  return Math.floor(Math.max(0, value) * 10 + .5) / 10;
}

export function pm25Color(value: number): string {
  if (!Number.isFinite(value)) return '#9ca3af';
  const stepped = Math.floor(Math.max(0, value) / PM25_COLOR_STEP) * PM25_COLOR_STEP;
  const band = PM25_BANDS.find(item => stepped < item.upper) ?? PM25_BANDS[PM25_BANDS.length - 1];
  return shade(band, stepped);
}

/** Clip global color steps to each legend band so map and legend stay identical. */
export function pm25BandGradient(band: typeof PM25_BANDS[number], direction: 'to right' | 'to top' = 'to right'): string {
  const stops: string[] = [];
  for (let start: number = band.lower; start < band.upper;) {
    const end = Math.min((Math.floor(start / PM25_COLOR_STEP) + 1) * PM25_COLOR_STEP, band.upper);
    const from = (start - band.lower) / (band.upper - band.lower) * 100;
    const to = (end - band.lower) / (band.upper - band.lower) * 100;
    const color = pm25Color(start);
    stops.push(`${color} ${from}%, ${color} ${to}%`);
    start = end;
  }
  return `linear-gradient(${direction}, ${stops.join(', ')})`;
}
