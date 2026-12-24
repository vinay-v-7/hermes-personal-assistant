const DAY_MS = 86400000;
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const WEEKDAYS_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// Formatters use the person's own zone, set from /api/state. The browser's zone is only a starting point.
let timeFmt = null;
let dateFmt = null;
export function setZone(name) {
  timeFmt = new Intl.DateTimeFormat("en-GB", { timeZone: name, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  dateFmt = new Intl.DateTimeFormat("en-CA", { timeZone: name, year: "numeric", month: "2-digit", day: "2-digit" });
}
setZone(Intl.DateTimeFormat().resolvedOptions().timeZone);

function parse(iso) {
  return new Date(`${iso}T00:00:00Z`);
}
export function addDays(iso, n) {
  return new Date(parse(iso).getTime() + n * DAY_MS).toISOString().slice(0, 10);
}
export function weekdayIndex(iso) {
  return (parse(iso).getUTCDay() + 6) % 7; // Monday = 0
}
export function mondayOf(iso) {
  return addDays(iso, -weekdayIndex(iso));
}
export function nextMonday(iso) {
  return addDays(mondayOf(iso), 7);
}
export function daysBetween(a, b) {
  return Math.round((parse(b).getTime() - parse(a).getTime()) / DAY_MS);
}
export function longDay(iso) {
  const d = parse(iso);
  return `${WEEKDAYS[weekdayIndex(iso)]} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
}
export function shortDay(iso) {
  const d = parse(iso);
  return `${WEEKDAYS_SHORT[weekdayIndex(iso)]} ${d.getUTCDate()} ${MONTHS_SHORT[d.getUTCMonth()]}`;
}
export function weekdayShort(iso) {
  return WEEKDAYS_SHORT[weekdayIndex(iso)];
}
export function dayNum(iso) {
  return parse(iso).getUTCDate();
}
export function zoneTime(isoDateTime) {
  return timeFmt.format(new Date(isoDateTime));
}
export function zoneDate(isoDateTime) {
  return dateFmt.format(new Date(isoDateTime));
}
export function zoneToday() {
  return dateFmt.format(new Date());
}
export function nowTime() {
  return timeFmt.format(new Date());
}
export function minutesOf(hhmm) {
  const [h, m] = String(hhmm || "0:0").split(":").map(Number);
  return (h || 0) * 60 + (m || 0);
}
export function relativeDay(iso, today) {
  const n = daysBetween(today, iso);
  if (n === 0) return "Today";
  if (n === 1) return "Tomorrow";
  if (n === -1) return "Yesterday";
  if (n > 1 && n < 7) return WEEKDAYS[weekdayIndex(iso)];
  return shortDay(iso);
}
export function lateLabel(iso, today) {
  const n = daysBetween(iso, today);
  return n === 1 ? "1 day late" : `${n} days late`;
}
export function ago(isoDateTime) {
  const mins = Math.round((Date.now() - Date.parse(isoDateTime)) / 60000);
  if (!Number.isFinite(mins) || mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.round(hours / 24)}d ago`;
}
