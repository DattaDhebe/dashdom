// Extract Gregorian pattern order, literals and names from the installed ICU.
// The shipped worker reads one locale record on demand. No Node dependency at runtime.
// Data derived from Unicode CLDR 48. See src/script/CLDR-LICENSE.txt.
import { readFileSync, writeFileSync } from "node:fs";
import { strict as assert } from "node:assert";

const output = new URL("../src/script/date_patterns.tsv", import.meta.url);
const locales = [
  "en-US", "en-GB", "en-CA", "en-AU", "en-IN", "ja-JP", "fr-FR", "fr-CA",
  "es-ES", "es-MX", "pt-BR", "pt-PT", "de-DE", "it-IT", "nl-NL", "sv-SE",
  "pl-PL", "ru-RU", "tr-TR", "ar-EG", "hi-IN", "mr-IN", "bn-BD", "ko-KR",
  "zh-CN", "zh-TW", "id-ID", "vi-VN",
];
const widths = ["short", "long", "narrow"];
const styles = ["short", "medium", "long", "full"];
const sample = Date.UTC(2001, 1, 3, 5, 4, 6, 123);
const day = 86400000;
const map = (items, get) => Object.fromEntries(items.map((item, i) => [item, get(item, i)]));
function record(locale) {
  const fmt = opts => new Intl.DateTimeFormat(locale, {timeZone:"UTC", ...opts});
  const clock = fmt({hour:"numeric"}).resolvedOptions();
  assert.equal(clock.locale, locale);
  assert.equal(clock.calendar, "gregory");
  function values(options, field, instants) {
    const f = fmt(options);
    return instants.map(ms => f.formatToParts(ms).find(p => p.type === field).value);
  }
  const months = Array.from({length:12}, (_, i) => Date.UTC(2001, i, 3));
  const week = Array.from({length:7}, (_, i) => Date.UTC(2001, 1, 4+i));
  const zoneName = (timeZone, timeZoneName) => values(
    {hour:"numeric", numberingSystem:"latn", timeZone, timeZoneName}, "timeZoneName", [sample])[0];
  function offsetPattern(zone) {
    const label = zoneName(zone, "longOffset");
    assert(/05[^0-9]30/.test(label), label);
    return label.replace(/05[^0-9]30/, "~");
  }
  const names = {
    standalone:map(widths, month => values({month}, "month", months)),
    month:map(widths, month => values({month, day:"numeric"}, "month", months)),
    monthYear:map(widths, month => values({month, year:"numeric"}, "month", months)),
    weekday:map(widths, weekday => values({weekday, day:"numeric"}, "weekday", week)),
    weekdayAlone:map(widths, weekday => values({weekday}, "weekday", week)),
    era:map(widths, era => values({era, year:"numeric"}, "era", [Date.UTC(-1,1,3), sample])),
    period:values({hour:"numeric", hour12:true}, "dayPeriod", [sample, sample + day/2]),
    utc:values({hour:"numeric", timeZoneName:"short"}, "timeZoneName", [sample])[0],
    utcLong:values({hour:"numeric", timeZoneName:"long"}, "timeZoneName", [sample])[0],
    gmt:zoneName("+00:00", "short"),
    gmtLong:zoneName("+00:00", "long"),
    offsetSeparator:zoneName("+05:30", "longOffset").match(/05([^0-9])30/)[1],
    ahead:offsetPattern("+05:30"),
    behind:offsetPattern("-05:30"),
  };
  const stylePeriods = values({hourCycle:"h12", timeStyle:"short"}, "dayPeriod",
    Array.from({length:24}, (_, i) => Date.UTC(2001, 1, 3, i, 5)));
  if (stylePeriods.some((name, hour) => name !== names.period[hour < 12 ? 0 : 1])) names.stylePeriods = stylePeriods;
  if (JSON.stringify(names.weekdayAlone) === JSON.stringify(names.weekday)) delete names.weekdayAlone;
  if (JSON.stringify(names.monthYear) === JSON.stringify(names.month)) delete names.monthYear;
  if (JSON.stringify(names.standalone) === JSON.stringify(names.month)) delete names.standalone;
  // A one-character token represents the resolved width, independent of the
  // sample date. Literal text is preserved, including RTL and no-break spaces.
  function pattern(options) {
    const f = fmt({...options, numberingSystem:"latn"});
    const resolved = f.resolvedOptions();
    return f.formatToParts(sample).map(({type, value}) => {
      if (type === "literal") {
        assert(!value.includes("~"));
        return value;
      }
      const digit = /^[0-9]+$/.test(value);
      let token;
      if (type === "weekday") token = options.dateStyle === "full" ? "W" : "w";
      else if (type === "month" && !digit) {
        const keys = options.day || options.dateStyle ? names.month : names.standalone || names.month;
        const requested = resolved.month || options.month;
        const width = widths.includes(requested) ? requested :
          widths.find(k => keys[k][1] === value) || (options.dateStyle === "medium" ? "short" : "long");
        token = {long:"L", short:"S", narrow:"N"}[width];
      } else {
        const name = {year:"y",month:"m",day:"d",hour:"h",minute:"i",second:"r",
                      dayPeriod:"p",era:"e",timeZoneName:"z"}[type];
        assert(name, [locale,type,value].join(" "));
        token = digit && value.length === 2 ? name.toUpperCase() : name;
      }
      return "~" + token;
    }).join("");
  }
  function separator(date, time) {
    const combined = fmt({...date, ...time}).format(sample);
    const a = fmt(date).format(sample), b = fmt(time).format(sample);
    if (combined.includes(a) && combined.includes(b)) return combined.replace(a, "~a").replace(b, "~b");
    throw Error([locale, combined, a, b].join(" / "));
  }
  // ICU can switch patterns when just one field changes width (e.g.
  // Korean numeric timestamps). Keep only overrides of ordinary padding.
  function variants(set, key, options, fields) {
    const base = set[key] = pattern(options);
    for (let mask = 1; mask < 8; mask++) {
      const variant = {...options};
      let expected = base, valid = true;
      for (const [bit, [field, code]] of fields.entries()) {
        if (!(mask & (1 << bit))) continue;
        if (options[field] !== "numeric") { valid = false; break; }
        expected = expected.replace("~" + code, "~" + code.toUpperCase());
        variant[field] = "2-digit";
      }
      if (!valid) continue;
      const actual = pattern(variant);
      if (actual !== expected) set[key + mask] = actual;
    }
  }
  const dates = {}, times = {};
  for (const year of [undefined,"numeric"]) for (const month of [undefined,"numeric","short","long"])
    for (const d of [undefined,"numeric"]) for (const weekday of [undefined,"short"])
      for (const era of [undefined,"short"]) {
        if (!year && !month && !d && !weekday) continue;
        const key = (year?"y":"") + (month?month[0]:"") + (d?"d":"") + (weekday?"w":"") + (era?"e":"");
        const fields = [["year","y"],["month","m"],["day","d"]];
        variants(dates, key, {year,month,day:d,weekday,era}, fields);
        if (weekday && pattern({year,month,day:d,weekday:"long",era}) !== dates[key]) {
          variants(dates, key.replace("w","W"), {year,month,day:d,weekday:"long",era}, fields);
        }
      }
  for (const dateStyle of styles) dates[dateStyle] = pattern({dateStyle});
  for (const cycle of ["h12","h23"]) {
    for (const h of [false,true]) for (const m of [false,true]) for (const s of [false,true]) {
      if (!h && !m && !s) continue;
      const key = (h?"h":"") + (m?"m":"") + (s?"s":"");
      const fields = [["hour","h"],["minute","i"],["second","r"]];
      const clock = {hourCycle:cycle, hour:h?"numeric":undefined, minute:m?"numeric":undefined,
        second:s?"numeric":undefined};
      variants(times, cycle + key, clock, fields);
      if (h && m) {
        variants(times, cycle + "w" + key, {...clock, weekday:"short"}, fields);
        variants(times, cycle + "z" + key, {...clock, timeZoneName:"shortOffset"}, fields);
      }
    }
    for (const timeStyle of styles) times[cycle+timeStyle] = pattern({hourCycle:cycle,timeStyle});
  }
  const join = map(styles, dateStyle => separator({dateStyle}, {timeStyle:"short"}));
  join.fields = separator({year:"numeric",month:"numeric",day:"numeric"}, {hour:"numeric",minute:"numeric"});
  join.weekday = separator({weekday:"long"}, {hour:"numeric",minute:"numeric"});
  const decimal = new Intl.NumberFormat(locale, {numberingSystem:"latn"}).formatToParts(1.5)
    .find(p => p.type==="decimal").value;
  return {cycle:clock.hourCycle, digits:clock.numberingSystem, decimal, names, dates, times, join};
}

assert.equal(process.versions.icu, "78.3", "Regenerate using Node 24.22.3 with ICU 78.3");
assert.equal(process.versions.cldr, "48.0");
const data = locales.map(tag => tag + "\t" + JSON.stringify(record(tag)) + "\n").join("");
if (process.argv[2] === "--check") assert.equal(data, readFileSync(output, "utf8"));
else if (process.argv.length === 2) writeFileSync(output, data);
else throw Error("use --check or no arguments");
console.log(locales.length + " locales, " + Buffer.byteLength(data) + " bytes");
