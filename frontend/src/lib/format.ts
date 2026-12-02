const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;

export function duration(seconds: number): string {
  const mins = Math.round(Math.abs(seconds) / 60);
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  if (h && m) return `${h} h ${m} min`;
  return h ? `${h} h` : `${m} min`;
}

export function shortDuration(seconds: number): string {
  const mins = Math.round(Math.abs(seconds) / 60);
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}` : `${m}m`;
}

const dayTime = new Intl.DateTimeFormat(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" });
const dayTimeZone = new Intl.DateTimeFormat(undefined, {
  weekday: "short",
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
  timeZoneName: "short",
});
const timeOnly = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });

export const when = (iso: string | number | Date) => dayTime.format(new Date(iso));
export const whenFull = (iso: string | number | Date) => dayTimeZone.format(new Date(iso));
export const clock = (iso: string | number | Date) => timeOnly.format(new Date(iso));
export const timezoneName = tz;

export const miles = (n: number) => `${Math.round(n).toLocaleString()} mi`;
export const lb = (n: number) => `${Math.round(n).toLocaleString()} lb`;

/** Value for an <input type="datetime-local"> in the browser's zone. */
export function toLocalInput(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}
