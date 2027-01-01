//! Page-visible date formatting over MCP, with fixed instants and explicit time zones.
use super::{mutation_observers::check, Client};
use serde_json::json;
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn first_date_read_in_a_promise_keeps_page_order_and_original_time_inputs() {
    check(
        r#"
        const order = [], instant = new Date(0);
        Promise.resolve().then(() => {
            order.push("enter");
            const parse = JSON.parse, names = Intl.getCanonicalLocales, read = Date.prototype.getTime;
            let calls = 0;
            JSON.parse = (...args) => { calls++; return parse(...args); };
            Intl.getCanonicalLocales = (...args) => { calls++; return names(...args); };
            Date.prototype.getTime = function() { calls++; return read.call(this); };
            const DateTime = Intl.DateTimeFormat;
            JSON.parse = parse;
            Intl.getCanonicalLocales = names;
            Date.prototype.getTime = read;
            const formatter = new DateTime("en-GB", {timeZone:"UTC"});
            order.push(formatter.format(instant), DateTime === Intl.DateTimeFormat,
                formatter instanceof DateTime, calls);
        });
        queueMicrotask(() => { order.push("next"); done(order); });
        "#,
        json!(["enter", "01/01/1970", true, true, 0, "next"]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn date_methods_are_independent_of_public_constructor_overrides() {
    check(
        r#"
        const original = Date.prototype.toLocaleDateString;
        const replacement = function PageFormatter() {};
        Intl.DateTimeFormat = replacement;
        const first = original.call(new Date(0), "en-GB", {timeZone:"UTC"});
        const preserved = Intl.DateTimeFormat === replacement;
        delete Intl.DateTimeFormat;
        const second = new Date(0).toLocaleTimeString("en-GB", {timeZone:"UTC", hour12:false});
        done([first, preserved, second, "DateTimeFormat" in Intl, Date.prototype.toLocaleDateString === original]);
        "#,
        json!(["01/01/1970", true, "00:00:00", false, true]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn tokyo_rollover_updates_the_weekday_and_numeric_clock() {
    check(
        r#"
        const formatter = Intl.DateTimeFormat("ja-JP", {
            timeZone:"Asia/Tokyo", weekday:"short", year:"numeric", month:"numeric",
            day:"numeric", hour:"numeric", minute:"numeric", second:"numeric"
        });
        const format = formatter.format;
        const early = Date.UTC(2026, 3, 5, 14, 59, 59);
        const late = new Date(Date.UTC(2026, 3, 5, 15, 5, 9));
        const clock = late.toLocaleTimeString("ja-JP", {
            timeZone:"Asia/Tokyo", hour12:false, hour:"2-digit", minute:"2-digit", second:"2-digit"
        });
        done([formatter instanceof Intl.DateTimeFormat, format === formatter.format,
            format(early), format(late), clock, clock.split(":").map(Number)]);
        "#,
        json!([
            true,
            true,
            "2026/4/5(日) 23:59:59",
            "2026/4/6(月) 0:05:09",
            "00:05:09",
            [0, 5, 9]
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn fixed_offsets_can_cross_leap_day_without_changing_the_instant() {
    check(
        r#"
        const date = new Date(Date.UTC(2024, 1, 29, 20, 30));
        const clock = timeZone => new Intl.DateTimeFormat("en-GB", {
            timeZone, hour:"2-digit", minute:"2-digit"
        });
        const east = clock("+05:30"), west = clock("-03:30");
        done([date.toLocaleDateString("en-GB", {timeZone:"UTC"}),
            date.toLocaleDateString("en-GB", {timeZone:"+05:30"}),
            east.resolvedOptions().timeZone, east.format(date),
            west.resolvedOptions().timeZone, west.format(date), date.toISOString()]);
        "#,
        json!([
            "29/02/2024",
            "01/03/2024",
            "+05:30",
            "02:00",
            "-03:30",
            "17:00",
            "2024-02-29T20:30:00.000Z"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn parts_follow_spring_daylight_saving_and_preserve_fractional_seconds() {
    check(
        r#"
        const f = new Intl.DateTimeFormat("en-GB", {
            timeZone:"America/New_York", hour:"2-digit", minute:"2-digit",
            second:"2-digit", fractionalSecondDigits:3
        });
        const before = Date.UTC(2025, 2, 9, 6, 59, 59, 123);
        const after = Date.UTC(2025, 2, 9, 7, 0, 0, 35);
        const parts = f.formatToParts(after);
        done([f.format(before), f.format(after), parts.map(p => p.value).join(""),
            parts.map(p => [p.type, p.value])]);
        "#,
        json!([
            "01:59:59.123",
            "03:00:00.035",
            "03:00:00.035",
            [
                ["hour", "03"],
                ["literal", ":"],
                ["minute", "00"],
                ["literal", ":"],
                ["second", "00"],
                ["literal", "."],
                ["fractionalSecond", "035"]
            ]
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn locale_matching_and_hour_cycle_are_visible_to_scripts() {
    check(
        r#"
        const DTF = Intl.DateTimeFormat;
        const supported = DTF.supportedLocalesOf(["en-us", "fr", "ja-JP", "zz", "FR"]);
        const f = new DTF(["zz", "ja-JP"], {timeZone:"Asia/Tokyo", hour:"numeric", minute:"numeric"});
        const options = f.resolvedOptions();
        options.timeZone = "UTC";
        const fresh = f.resolvedOptions();
        done([supported, fresh.locale, fresh.calendar, fresh.numberingSystem, fresh.timeZone,
            fresh.hourCycle, fresh.hour12, fresh.hour, fresh.minute]);
        "#,
        json!([["en-US","fr","ja-JP"], "ja-JP", "gregory", "latn", "Asia/Tokyo",
            "h23", false, "numeric", "2-digit"]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn invalid_options_receivers_and_dates_report_distinct_errors() {
    check(
        r#"
        const DTF = Intl.DateTimeFormat, invalid = new Date(NaN);
        const reject = options => failure(() => new DTF("en-US", options));
        done([failure(() => DTF.supportedLocalesOf("en_US")), failure(() => DTF("en_US")),
            reject({timeZone:"Invalid/Zone"}), reject({timeZone:"+24:00"}),
            reject({month:"incorrect"}), reject({fractionalSecondDigits:4}),
            failure(() => DTF("en-US").format(invalid)), failure(() => DTF("en-US").formatToParts(NaN)),
            failure(() => DTF.prototype.resolvedOptions.call({})),
            failure(() => Date.prototype.toLocaleTimeString.call(0, "en-GB")),
            failure(() => new Date(0).toLocaleDateString("en-GB", {timeStyle:"short"})),
            invalid.toLocaleTimeString("ja-JP")]);
        "#,
        json!(["RangeError", "RangeError", "RangeError", "RangeError", "RangeError", "RangeError",
            "RangeError", "RangeError", "TypeError", "TypeError", "TypeError", "Invalid Date"]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn style_names_padding_and_digits_come_from_the_requested_locale() {
    check(
        r#"
        const at = Date.UTC(2026, 3, 6, 0, 5, 9);
        const read = (locale, opts) => Intl.DateTimeFormat(locale, {timeZone:"UTC",...opts}).format(at);
        done([
            read("pl-PL", {month:"long", year:"numeric"}),
            read("pl-PL", {day:"numeric", month:"long"}),
            read("de-DE", {weekday:"short",day:"numeric",month:"long",year:"numeric"}),
            read("ko-KR", {hour12:false,hour:"2-digit",minute:"2-digit",second:"2-digit"}),
            read("mr-IN", {day:"2-digit",month:"2-digit",year:"numeric"}),
            read("en-US-u-nu-arab", {hourCycle:"h23",hour:"2-digit",minute:"2-digit"}),
            read("fr-FR", {dateStyle:"full",timeStyle:"short"}),
            read("zh-TW", {timeStyle:"short"})
        ]);
        "#,
        json!([
            "kwiecień 2026",
            "6 kwietnia",
            "Mo., 6. April 2026",
            "00:05:09",
            "०६/०४/२०२६",
            "٠٠:٠٥",
            "lundi 6 avril 2026 à 00:05",
            "凌晨12:05"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn offset_labels_hour_cycles_and_fractional_minutes_use_local_patterns() {
    check(
        r#"
        const at = Date.UTC(2026, 0, 2, 23, 18, 9, 45);
        function label(locale, timeZone, timeZoneName) {
            return Intl.DateTimeFormat(locale, {hour:"numeric",timeZone,timeZoneName}).format(at);
        }
        done([
            label("en", "America/New_York", "short"),
            label("en-US", "Europe/London", "short"),
            label("en-US", "+05:30", "longOffset"),
            label("fr-FR", "-03:00", "shortOffset"),
            Intl.DateTimeFormat("en-US-u-nu-arab", {
                timeZone:"UTC", minute:"numeric", fractionalSecondDigits:3
            }).format(at),
            Intl.DateTimeFormat("ja-JP", {
                timeZone:"UTC", weekday:"long", year:"numeric", month:"numeric", day:"numeric"
            }).format(at)
        ]);
        "#,
        json!([
            "6 PM EST",
            "11 PM GMT",
            "4 AM GMT+05:30",
            "20 h UTC−3",
            "١٨:٠٩٫٠٤٥",
            "2026/1/2金曜日"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn each_navigation_uses_its_language_and_a_fresh_formatter_prototype() {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let origin = format!("http://{}", listener.local_addr().unwrap());
    let server = tokio::spawn(async move {
        let response = b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nConnection: close\r\n\r\n\
            <!doctype html><output></output><script>
            const f = new Intl.DateTimeFormat(undefined, {timeZone:'UTC'});
            document.querySelector('output').textContent = [
                navigator.language, f.resolvedOptions().locale, f.format(Date.UTC(2026, 3, 5)),
                f.previousLanguage || 'fresh'
            ].join('|');
            Intl.DateTimeFormat.prototype.previousLanguage = navigator.language;
            </script>";
        for _ in 0..2 {
            let mut stream = BufReader::new(listener.accept().await.unwrap().0);
            let mut headers = String::new();
            while !headers.ends_with("\r\n\r\n") {
                assert_ne!(stream.read_line(&mut headers).await.unwrap(), 0);
            }
            stream.into_inner().write_all(response).await.unwrap();
        }
    });
    let mut client = Client::start(true);
    for (language, expected) in [("ja-JP", "2026/4/5"), ("en-GB", "05/04/2026")] {
        let page = client.call(
            "dashdom_navigate",
            json!({"url":format!("{origin}/{language}"),"language":language}),
        );
        assert_eq!(
            page["text"],
            format!("{language}|{language}|{expected}|fresh")
        );
    }
    client.finish();
    server.await.unwrap();
}
