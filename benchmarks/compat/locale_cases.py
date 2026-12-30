"""Local Intl locale identifiers and options, independent of the host locale."""
from web_api_cases import case


def cases():
    yield case("locale-casing", [["zh-Hant-TW"], ["sr-Latn-RS", "es-419", "fr-CA"], []], """
        const canonical = Intl.getCanonicalLocales;
        return [canonical("ZH-hAnt-tW"), canonical(["sR-lAtN-rs", "ES-419", "fr-cA"]), canonical()];
    """)
    yield case("locale-priority", [["en-GB", "fr", "pt-BR"], ["fallback"], 8, False], """
        const calls = [];
        const fallback = {toString() { calls.push("fallback"); return "PT-BR"; }};
        const preferred = ["EN-gb", , "en-GB", "fr", , fallback, "FR", "pt-br"];
        return [Intl.getCanonicalLocales(preferred), calls, preferred.length, 1 in preferred];
    """)
    yield case("locale-aliases", [["he-IL", "id-ID", "yi"], "he", "he-IL"], """
        const languages = ["iw-IL", "he-il", "in-ID", "id-id", "ji", "yi"];
        const preferred = new Intl.Locale(languages[0]);
        return [Intl.getCanonicalLocales(languages), preferred.language, preferred.baseName];
    """)
    yield case("locale-extensions", [
        "en-Latn-US-a-foo-u-ca-gregory-co-emoji-hc-h23-kf-upper-kn-nu-latn-x-pvt", "fr-u-kn"
    ], """
        const tag = "en-Latn-us-u-nu-latn-kn-true-kf-upper-hc-h23-co-emoji-ca-gregory-a-FOO-x-PVT";
        return Intl.getCanonicalLocales([tag, "fr-u-kn-true", "fr-u-kn"]);
    """)
    yield case("locale-properties", [
        "de-Latn-DE-u-ca-gregory-co-phonebk-hc-h23-kf-upper-kn-nu-latn",
        "de-Latn-DE", "de", "Latn", "DE", "gregory", "upper", "phonebk", "h23", "latn", True, True, False
    ], """
        const tag = new Intl.Locale("de-Latn-DE-u-nu-latn-kn-true-kf-upper-hc-h23-co-phonebk-ca-gregory");
        const plain = new Intl.Locale("fr");
        const absent = [plain.script, plain.region, plain.calendar, plain.caseFirst,
                        plain.collation, plain.hourCycle, plain.numberingSystem];
        return [tag.toString(), tag.baseName, tag.language, tag.script, tag.region, tag.calendar,
                tag.caseFirst, tag.collation, tag.hourCycle, tag.numberingSystem, tag.numeric,
                absent.every(value => value === undefined), plain.numeric];
    """)
    yield case("locale-overrides", [
        "en-Latn-US-u-ca-gregory-kn", "zh-Hant-TW-u-ca-buddhist-co-stroke-hc-h12-kf-lower-kn-false-nu-hanidec",
        "zh-Hant-TW", "zh", "Hant", "TW", "buddhist", "lower", "stroke", "h12", "hanidec", False, True
    ], """
        const original = new Intl.Locale("EN-latn-us-u-ca-gregory-kn");
        const local = new Intl.Locale(original, {
            language:"ZH", script:"hAnt", region:"tw", calendar:"buddhist", caseFirst:"lower",
            collation:"stroke", hourCycle:"h12", numberingSystem:"hanidec", numeric:false
        });
        return [original.toString(), local.toString(), local.baseName, local.language, local.script,
                local.region, local.calendar, local.caseFirst, local.collation, local.hourCycle,
                local.numberingSystem, local.numeric, original.numeric];
    """)
    yield case("locale-brand", [
        True, True, "[object Intl.Locale]", "pt-BR", ["pt-BR"], "pt", "TypeError", "TypeError", "TypeError"
    ], """
        const locale = new Intl.Locale("PT-br"), proto = Intl.Locale.prototype;
        const language = Object.getOwnPropertyDescriptor(proto, "language").get;
        return [locale instanceof Intl.Locale, Object.getPrototypeOf(locale) === proto,
                Object.prototype.toString.call(locale), String(locale), Intl.getCanonicalLocales(locale),
                language.call(locale), thrown(() => language.call({})), thrown(() => proto.toString.call({})),
                thrown(() => Intl.Locale("pt"))];
    """)
    yield case("locale-errors", [
        "RangeError", "RangeError", "TypeError", "TypeError", "TypeError", "RangeError", "RangeError", "RangeError"
    ], """
        const canonical = Intl.getCanonicalLocales;
        return [thrown(() => canonical("en_US")), thrown(() => canonical("fr-u-ca-buddhist-u-kn")),
                thrown(() => canonical(null)), thrown(() => canonical(["en", false])),
                thrown(() => new Intl.Locale()), thrown(() => new Intl.Locale("en", {region:"USA"})),
                thrown(() => new Intl.Locale("en", {hourCycle:"h14"})),
                thrown(() => new Intl.Locale("en", {caseFirst:"none"}))];
    """)
    yield case("locale-likely-subtags", [
        ["en-Latn-US", "en"], ["zh-Hant-TW", "zh-TW"], ["sr-Latn-RS", "sr-Latn"],
        ["hi-Deva-IN", "hi"], ["ar-Arab-EG", "ar"]
    ], """
        return ["en", "zh-TW", "sr-Latn", "hi", "ar"].map(tag => {
            const full = new Intl.Locale(tag).maximize();
            return [full.baseName, full.minimize().baseName];
        });
    """)
    yield case("locale-keyword-roundtrip", [
        "en-GB-u-ca-gregory-hc-h12-kf-upper-kn-nu-latn", "en-Latn-GB-u-ca-gregory-hc-h12-kf-upper-kn-nu-latn",
        True, True, True, "gregory", "h12", "upper", True, "latn"
    ], """
        const original = new Intl.Locale("en-Latn-GB-u-ca-gregory-hc-h12-kf-upper-kn-nu-latn");
        const compact = original.minimize(), restored = compact.maximize();
        return [compact.toString(), restored.toString(), compact instanceof Intl.Locale,
                restored instanceof Intl.Locale, original !== restored && String(original) === String(restored),
                compact.calendar, compact.hourCycle, compact.caseFirst, restored.numeric, restored.numberingSystem];
    """)
