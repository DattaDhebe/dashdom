mod setup;

use clap::{Args, Parser, Subcommand};
use dashdom::{
    browser::{Browser, BrowserError, NavigationOptions, StorageProfile},
    crawl::{
        crawl_with, crawl_with_button, CrawlExtraction, CrawlOptions, CrawlSettings, ExportFormat,
        ScriptOptions, StructuredOptions,
    },
    mcp,
    security::NetworkPolicy,
};
use setup::Access;

#[derive(Debug, Parser)]
#[command(
    name = "dashdom",
    version,
    about = env!("CARGO_PKG_DESCRIPTION")
)]
struct Cli {
    #[arg(
        long,
        global = true,
        help = "Allow access to private, loopback, and local network addresses"
    )]
    allow_private_network: bool,
    /// Require HTTPS for navigation, redirects, crawls and subrequests.
    #[arg(long, global = true)]
    https_only: bool,
    /// Recheck the original DNS address set on demand every 30 to 86400 seconds.
    #[arg(long, global = true, value_name = "SECONDS", value_parser = clap::value_parser!(u32).range(30..=86400))]
    dns_recheck_seconds: Option<u32>,
    #[command(flatten)]
    origins: OriginArgs,
    /// Allow anonymous cross-origin JavaScript module requests subject to CORS.
    #[arg(long, global = true)]
    allow_cross_origin_modules: bool,
    /// Emit a bounded machine-readable diagnostic on stderr for runtime errors.
    #[arg(long, global = true)]
    json_errors: bool,
    /// Private directory for selected Web Storage preferences. Requires an origin and keys.
    #[arg(long, global = true)]
    profile_dir: Option<std::path::PathBuf>,
    /// Exact HTTP(S) origin for the selected preferences.
    #[arg(long, global = true)]
    profile_origin: Option<String>,
    /// Non-sensitive localStorage and sessionStorage key to retain. Repeat for multiple keys.
    #[arg(long, global = true)]
    persist_key: Vec<String>,
    #[command(subcommand)]
    command: Command,
}

// Keep the parent and subcommand occurrences separate. A clap global Vec
// can discard the parent's values when the flag appears in both positions.
#[derive(Debug, Args)]
struct OriginArgs {
    /// Restrict requests to this exact HTTP(S) origin. Repeat for up to 64 origins.
    #[arg(long, value_name = "ORIGIN")]
    allow_origin: Vec<String>,
}

#[derive(Debug, Subcommand)]
enum Command {
    /// Run the MCP server over standard input and output.
    Mcp(McpArgs),
    /// Preview or create project MCP configuration files for AI clients.
    Setup(setup::Options),
    /// Load a page and print its JSON snapshot or matching elements.
    Navigate(NavigateArgs),
    /// Crawl one origin under robots rules and request limits. Static by default.
    Crawl(Box<CrawlArgs>),
}

#[derive(Debug, Args)]
struct McpArgs {
    #[command(flatten)]
    origins: OriginArgs,
    /// Expose the full browser or only static reads in fresh sessions.
    #[arg(long, value_enum, default_value_t = Access::Browser)]
    access: Access,
}

#[derive(Debug, Args)]
struct CrawlArgs {
    #[command(flatten)]
    origins: OriginArgs,
    url: String,
    /// Keep requests under this same-origin path except the initial /robots.txt.
    #[arg(long, value_name = "PATH")]
    path_prefix: Option<String>,
    /// Maximum page requests including redirects (1–100).
    #[arg(long, default_value_t = 10)]
    max_pages: usize,
    /// Additional attempts per document for transient GET failures (0–3).
    #[arg(long, default_value_t = 0, value_parser = clap::value_parser!(u8).range(0..=3))]
    retries: u8,
    /// Maximum link hops from the starting page (0–10).
    #[arg(long, default_value_t = 2)]
    max_depth: usize,
    /// Apply robots.txt rules, including on redirects and scripts (always on).
    #[arg(long)]
    respect_robots: bool,
    /// Deduplicate eligible URLs after fragment removal (always on).
    #[arg(long)]
    deduplicate: bool,
    /// Stop even for a missing robots.txt (HTTP 404 or 410).
    #[arg(long)]
    require_robots: bool,
    /// Increase origin-wide spacing after 429 or 503, recover on success.
    #[arg(long)]
    adaptive: bool,
    /// Discover pages from robots.txt sitemaps at depth one. Up to 8 extra GETs.
    #[arg(long)]
    sitemaps: bool,
    /// Prioritize explicit rel=next destinations on HTML links and anchors.
    #[arg(long)]
    pagination: bool,
    /// Add an unambiguous same-origin canonical link after the ordinary links.
    #[arg(long)]
    canonical: bool,
    /// Maximum simultaneous requests (1–8).
    #[arg(long, default_value_t = 2)]
    concurrency: usize,
    /// Minimum time between request starts in milliseconds (0–60000).
    #[arg(long, default_value_t = 500)]
    delay_ms: u64,
    /// Run page scripts in fresh tabs. Only anonymous same-origin GETs are allowed.
    #[arg(long)]
    javascript: bool,
    /// Include a structured overview for each HTML page.
    #[arg(long)]
    overview: bool,
    /// Read bounded articles, tables, inline JSON and JSON-LD, and JSON responses.
    #[arg(long)]
    structured: bool,
    /// Check the structured result against a local, bounded schema.
    #[arg(long, requires = "structured", value_name = "FILE")]
    schema: Option<std::path::PathBuf>,
    /// Set Accept-Language and navigator.language for all pages in this crawl.
    #[arg(long, value_name = "TAG")]
    language: Option<String>,
    /// Collect ordered element texts from each HTML page.
    #[arg(long, value_name = "CSS")]
    extract: Option<String>,
    /// Maximum extracted texts per page (1–100, default 100).
    #[arg(long, requires = "extract", value_parser = clap::value_parser!(u8).range(1..=100))]
    limit: Option<u8>,
    /// Also extract before scripts run, from the same document response.
    #[arg(long, requires_all = ["javascript", "extract"])]
    compare_static: bool,
    /// Observe one reviewed type=button by exact accessible name with networking sealed.
    #[arg(long, requires_all = ["compare_static", "max_subrequests"], value_name = "NAME")]
    observe_button: Option<String>,
    /// Require one exact target text before activation.
    #[arg(
        long,
        requires = "observe_button",
        conflicts_with = "expect_absent",
        value_name = "TEXT"
    )]
    expect_before: Option<String>,
    /// Require the observation target to be absent before activation.
    #[arg(long, requires = "observe_button")]
    expect_absent: bool,
    /// Continue after recoverable script or startup listener failures and report partial reads.
    #[arg(long, requires = "javascript")]
    recover_scripts: bool,
    /// Script slots per page, including import maps and module dependencies (1–256, default 64).
    #[arg(long, requires = "javascript", conflicts_with = "observe_button",
          value_parser = clap::value_parser!(u16).range(1..=256))]
    max_scripts: Option<u16>,
    /// Maximum script GETs across this invocation (0–128, default 32).
    #[arg(long, requires = "javascript")]
    max_subrequests: Option<usize>,
    /// DOM and network quiet interval per page (1–5000 ms, default 150).
    #[arg(long, requires = "javascript")]
    idle_ms: Option<u64>,
    /// Require this CSS selector on each HTML page before collecting links.
    #[arg(long, requires = "javascript", value_name = "CSS")]
    wait_for: Option<String>,
    /// Save a query-free queue after each document attempt.
    #[arg(long, value_name = "NEW_DIR")]
    checkpoint: Option<std::path::PathBuf>,
    /// Write pages and immutable checkpoints into a new directory.
    #[arg(long, conflicts_with = "checkpoint", value_name = "NEW_DIR")]
    output: Option<std::path::PathBuf>,
    /// Compare successful pages and save a fingerprint manifest on completion.
    #[arg(long, requires = "output", conflicts_with = "checkpoint")]
    fingerprints: bool,
    /// Compare against a trusted fingerprints.json from an earlier complete crawl.
    #[arg(
        long,
        requires = "output",
        conflicts_with = "checkpoint",
        value_name = "PREVIOUS"
    )]
    incremental: Option<std::path::PathBuf>,
    /// Omit unchanged pages from the export. They are still fetched and followed.
    #[arg(long, requires = "incremental", conflicts_with = "checkpoint")]
    changed_only: bool,
    /// Output record format. Defaults to jsonl when --output is set.
    #[arg(long, requires = "output", conflicts_with = "checkpoint", value_parser = ["jsonl", "csv", "markdown"])]
    format: Option<String>,
    /// Resume a trusted queue with the same seed, depth, JavaScript mode and retries.
    #[arg(long, value_name = "FILE")]
    resume: Option<std::path::PathBuf>,
}

#[derive(Debug, Args)]
struct NavigateArgs {
    #[command(flatten)]
    origins: OriginArgs,
    url: String,
    /// Language for Accept-Language and navigator.language, such as ja-JP.
    #[arg(long, value_name = "TAG", default_value = "en")]
    language: String,
    /// Skip loading and running page scripts.
    #[arg(long)]
    no_js: bool,
    /// Wait for this CSS selector after loading the page.
    #[arg(long)]
    wait_for: Option<String>,
    /// Require DOM and network quiet after load, in milliseconds (1–5000).
    #[arg(long, value_parser = clap::value_parser!(u64).range(1..=5000))]
    idle_ms: Option<u64>,
    /// Deadline for selector and idle waits combined, in milliseconds.
    #[arg(long, default_value_t = 5000, value_parser = clap::value_parser!(u64).range(1..=30000))]
    timeout_ms: u64,
    /// Return matching elements with the source URL.
    #[arg(long, conflicts_with = "reading")]
    extract: Option<String>,
    /// Return a bounded preview with article blocks, controls, products and a table.
    #[arg(long, group = "preview", conflicts_with_all = ["extract", "reading"])]
    overview: bool,
    /// Print a Markdown preview with additional text and visible page results.
    #[arg(long, group = "preview", conflicts_with_all = ["extract", "reading"])]
    markdown: bool,
    /// Read normalized body text with character offsets, including beyond the snapshot.
    #[arg(long, group = "reading")]
    text: bool,
    /// Find the first literal, case-sensitive phrase and return its surrounding text.
    #[arg(long, group = "reading", value_name = "PHRASE")]
    find: Option<String>,
    /// Read article blocks with headings and source links.
    #[arg(long, group = "reading")]
    article: bool,
    /// Read an HTML table with its columns. The first visible table is 0.
    #[arg(long, group = "reading", value_name = "INDEX")]
    table: Option<usize>,
    /// Start at this zero-based character, article block or data row.
    #[arg(long, requires = "reading")]
    offset: Option<usize>,
    /// Characters (1–4000, default 4000) or blocks/rows (1–20, default 10).
    #[arg(long, requires = "reading", value_parser = clap::value_parser!(u16).range(1..=4000))]
    limit: Option<u16>,
}

async fn navigate(
    policy: NetworkPolicy,
    args: NavigateArgs,
    profile: Option<StorageProfile>,
) -> Result<(), Box<dyn std::error::Error>> {
    if (args.article || args.table.is_some()) && args.limit.is_some_and(|n| n > 20) {
        return Err("article and table limits must be between 1 and 20".into());
    }
    if args.idle_ms.is_some_and(|ms| ms >= args.timeout_ms) {
        return Err("--idle-ms must be shorter than --timeout-ms".into());
    }
    let offset = args.offset.unwrap_or(0);
    let limit = usize::from(args.limit.unwrap_or(10));
    let mut browser = match &profile {
        Some(p) => p.browser(policy, "default")?,
        None => Browser::new(policy),
    };
    let options = NavigationOptions {
        language: args.language,
        javascript: !args.no_js,
    };
    let mut page = browser.navigate_with_options(&args.url, options).await?;
    if args.wait_for.is_some() || args.idle_ms.is_some() {
        page = browser
            .wait_for(
                args.wait_for.as_deref(),
                None,
                args.idle_ms.map(std::time::Duration::from_millis),
                std::time::Duration::from_millis(args.timeout_ms),
            )
            .await?;
    }
    if let Some(p) = profile {
        p.save("default", Some(&browser))?;
    }
    if args.markdown {
        print!("{}", browser.markdown(Some(page.revision))?);
        return Ok(());
    }
    let result = match args.extract {
        Some(css) => serde_json::json!({"url":page.url,"elements":browser.extract(&css,100)?}),
        None if args.overview => serde_json::to_value(browser.overview(Some(page.revision))?)?,
        None if args.text || args.find.is_some() => serde_json::to_value(browser.read_text(
            args.find.as_deref(),
            offset,
            usize::from(args.limit.unwrap_or(4000)),
            Some(page.revision),
        )?)?,
        None if args.article => {
            serde_json::to_value(browser.article(offset, limit, Some(page.revision))?)?
        }
        None => match args.table {
            Some(index) => {
                serde_json::to_value(browser.table(index, offset, limit, Some(page.revision))?)?
            }
            None => serde_json::to_value(page)?,
        },
    };
    println!("{}", serde_json::to_string_pretty(&result)?);
    Ok(())
}

impl Cli {
    fn network_policy(&self) -> Result<NetworkPolicy, BrowserError> {
        let mut policy = NetworkPolicy::new(self.allow_private_network)
            .with_https_only(self.https_only)
            .with_cross_origin_modules(self.allow_cross_origin_modules);
        if let Some(seconds) = self.dns_recheck_seconds {
            policy = policy.with_dns_recheck(seconds)?;
        }
        let command = match &self.command {
            Command::Mcp(args) => &args.origins,
            Command::Setup(args) => &args.origins,
            Command::Crawl(args) => &args.origins,
            Command::Navigate(args) => &args.origins,
        };
        let before = &self.origins.allow_origin;
        let after = &command.allow_origin;
        if !before.is_empty() || !after.is_empty() {
            policy = policy.with_allowed_origins(before.iter().chain(after))?;
        }
        Ok(policy)
    }
}

fn browser_runtime(command: &Command) -> std::io::Result<tokio::runtime::Runtime> {
    let mut builder = tokio::runtime::Builder::new_multi_thread();
    // Each scripted document has its own JS thread. Avoid starting a full
    // per-CPU I/O pool in every agent process. Leave explicit choices and
    // the parallel crawler's scheduling to Tokio.
    let limit = match command {
        Command::Navigate(_) => Some(2),
        Command::Mcp(_) => Some(8),
        Command::Crawl(_) | Command::Setup(_) => None,
    };
    if let Some(cap) = limit.filter(|_| std::env::var_os("TOKIO_WORKER_THREADS").is_none()) {
        let cpus = std::thread::available_parallelism().map_or(1, usize::from);
        builder.worker_threads(cpus.min(cap));
    }
    builder.enable_all().build()
}

fn run(cli: Cli) -> Result<(), Box<dyn std::error::Error>> {
    let policy = cli.network_policy()?;
    let storage =
        cli.profile_dir.is_some() || cli.profile_origin.is_some() || !cli.persist_key.is_empty();
    if let Command::Setup(options) = &cli.command {
        if storage
            || cli.allow_private_network
            || cli.allow_cross_origin_modules
            || cli.dns_recheck_seconds.is_some()
        {
            return Err(
                "setup accepts only --https-only and --allow-origin as network settings".into(),
            );
        }
        return setup::configure(options, &cli.origins, cli.https_only, &policy);
    }
    let runtime = browser_runtime(&cli.command)?;
    if matches!(&cli.command, Command::Mcp(args) if args.access == Access::Reader) {
        if storage || cli.allow_cross_origin_modules {
            return Err("reader access excludes storage profiles and cross-origin modules".into());
        }
        return runtime.block_on(mcp::reader::serve_stdio(policy));
    }
    let profile = match (&cli.profile_dir, &cli.profile_origin, &cli.persist_key) {
        (None, None, keys) if keys.is_empty() => None,
        (Some(path), Some(origin), keys) if !matches!(cli.command, Command::Crawl(_)) => {
            Some(StorageProfile::open(path, origin, keys, policy.clone())?)
        }
        _ => return Err(BrowserError::Profile.into()),
    };
    match cli.command {
        Command::Setup(_) => unreachable!("setup was handled before opening a profile"),
        Command::Mcp(_) => runtime.block_on(mcp::serve_with_profile(policy, profile)),
        Command::Navigate(args) => runtime.block_on(navigate(policy, args, profile)),
        Command::Crawl(args) => {
            let args = *args;
            let options = CrawlOptions {
                max_pages: args.max_pages,
                max_depth: args.max_depth,
                concurrency: args.concurrency,
                delay_ms: args.delay_ms,
            };
            let settings = CrawlSettings {
                path_prefix: args.path_prefix,
                require_robots: args.require_robots,
                adaptive: args.adaptive,
                fingerprints: args.fingerprints,
                incremental: args.incremental,
                changed_only: args.changed_only,
                sitemaps: args.sitemaps,
                pagination: args.pagination,
                canonical: args.canonical,
                overview: args.overview,
                structured: match args.schema {
                    Some(path) => Some(StructuredOptions::with_schema(&path)?),
                    None => args.structured.then(StructuredOptions::default),
                },
                language: args.language,
                recover_scripts: args.recover_scripts,
                max_scripts: args.max_scripts.map(usize::from),
                extract: args.extract.map(|selector| CrawlExtraction {
                    selector,
                    limit: args.limit.unwrap_or(100).into(),
                    compare_static: args.compare_static,
                }),
                retries: args.retries,
                javascript: args.javascript.then(|| {
                    let defaults = ScriptOptions::default();
                    ScriptOptions {
                        idle_ms: args.idle_ms.unwrap_or(defaults.idle_ms),
                        max_subrequests: args.max_subrequests.unwrap_or(defaults.max_subrequests),
                        wait_for: args.wait_for,
                    }
                }),
                export: args.output.as_ref().map(|_| match args.format.as_deref() {
                    Some("csv") => ExportFormat::Csv,
                    Some("markdown") => ExportFormat::Markdown,
                    _ => ExportFormat::Jsonl,
                }),
                checkpoint: args.output.or(args.checkpoint),
                resume: args.resume,
            };
            let output = if let Some(name) = args.observe_button {
                if args.expect_before.is_none() && !args.expect_absent {
                    return Err(BrowserError::Document(
                        "provide --expect-before TEXT or --expect-absent".into(),
                    )
                    .into());
                }
                let report = runtime.block_on(crawl_with_button(
                    &args.url,
                    policy,
                    options,
                    settings,
                    name,
                    args.expect_before,
                ))?;
                serde_json::to_string_pretty(&report)?
            } else {
                let report = runtime.block_on(crawl_with(&args.url, policy, options, settings))?;
                serde_json::to_string_pretty(&report)?
            };
            println!("{output}");
            Ok(())
        }
    }
}

fn main() {
    let cli = Cli::parse();
    let json_errors = cli.json_errors;
    if let Err(error) = run(cli) {
        if json_errors {
            let diagnostic = error.downcast_ref::<BrowserError>()
                .map(BrowserError::diagnostic)
                .unwrap_or_else(|| serde_json::json!({"code":"command","stage":"cli","hint":"Check the command arguments."}));
            eprintln!("{}", serde_json::json!({"diagnostic":diagnostic}));
        } else {
            eprintln!("dashdom: {error}");
        }
        std::process::exit(1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn browser_pool_defaults_and_operator_override() {
        // Keep environment changes out of the shared test process.
        const CHILD: &str = "DASHDOM_TEST_POOL_CHILD";
        if std::env::var_os(CHILD).is_none() {
            for count in [None, Some("1"), Some("12")] {
                let mut child = std::process::Command::new(std::env::current_exe().unwrap());
                child
                    .arg("--exact")
                    .arg(std::thread::current().name().unwrap())
                    .env(CHILD, "1")
                    .env_remove("TOKIO_WORKER_THREADS");
                if let Some(count) = count {
                    child.env("TOKIO_WORKER_THREADS", count);
                }
                let result = child.output().unwrap();
                assert!(
                    result.status.success()
                        && String::from_utf8_lossy(&result.stdout).contains("1 passed"),
                    "{}{}",
                    String::from_utf8_lossy(&result.stdout),
                    String::from_utf8_lossy(&result.stderr),
                );
            }
            return;
        }
        let cpus = std::thread::available_parallelism().map_or(1, usize::from);
        let requested = std::env::var("TOKIO_WORKER_THREADS")
            .ok()
            .map(|n| n.parse::<usize>().unwrap());
        let count = |args: &[&str]| {
            let cli = Cli::try_parse_from(["dashdom"].iter().chain(args)).unwrap();
            browser_runtime(&cli.command)
                .unwrap()
                .metrics()
                .num_workers()
        };
        let expected = requested.unwrap_or(cpus.min(8));
        assert_eq!(count(&["mcp"]), expected);
        assert_eq!(count(&["mcp", "--access", "reader"]), expected);
        assert_eq!(
            count(&["navigate", "https://example.org"]),
            requested.unwrap_or(cpus.min(2))
        );
        assert_eq!(
            count(&["crawl", "https://example.org"]),
            requested.unwrap_or(cpus)
        );
    }

    #[test]
    fn crawl_schema_requires_structured_output() {
        let parse = |flags: &[&str]| {
            Cli::try_parse_from(
                ["dashdom", "crawl", "https://example.org"]
                    .iter()
                    .chain(flags),
            )
        };
        assert!(parse(&["--schema", "schema.json"]).is_err());
        for flags in [
            &[][..],
            &["--structured"],
            &["--structured", "--schema", "rules.json"],
        ] {
            let Command::Crawl(args) = parse(flags).unwrap().command else {
                unreachable!()
            };
            assert_eq!(args.structured, !flags.is_empty());
            assert_eq!(args.schema.is_some(), flags.len() == 3);
        }
    }

    #[test]
    fn crawl_relations_are_independent_opt_ins() {
        for flags in [
            vec![],
            vec!["--pagination"],
            vec!["--canonical"],
            vec!["--pagination", "--canonical"],
        ] {
            let args = ["dashdom", "crawl", "https://example.org"]
                .into_iter()
                .chain(flags.iter().copied());
            let Command::Crawl(options) = Cli::try_parse_from(args).unwrap().command else {
                panic!("expected crawl");
            };
            assert_eq!(options.pagination, flags.contains(&"--pagination"));
            assert_eq!(options.canonical, flags.contains(&"--canonical"));
        }
    }

    #[test]
    fn crawl_incremental_requires_output_and_changed_only_requires_a_baseline() {
        let accepts = |flags: &[&str]| {
            Cli::try_parse_from(
                ["dashdom", "crawl", "https://example.org"]
                    .into_iter()
                    .chain(flags.iter().copied()),
            )
            .is_ok()
        };
        assert!(accepts(&["--output", "a", "--fingerprints"]));
        assert!(accepts(&[
            "--output",
            "a",
            "--incremental",
            "old.json",
            "--changed-only"
        ]));
        assert!(!accepts(&["--checkpoint", "a", "--fingerprints"]));
        assert!(!accepts(&[
            "--checkpoint",
            "a",
            "--incremental",
            "old.json"
        ]));
        assert!(!accepts(&["--fingerprints"]));
        assert!(!accepts(&["--incremental", "old.json"]));
        assert!(!accepts(&[
            "--output",
            "a",
            "--fingerprints",
            "--changed-only"
        ]));
        assert!(!accepts(&["--checkpoint", "a", "--format", "csv"]));
    }

    #[test]
    fn crawl_path_prefix_is_an_explicit_option() {
        let args = [
            "dashdom",
            "crawl",
            "https://example.org/docs",
            "--path-prefix",
            "/docs",
        ];
        let Command::Crawl(crawl) = Cli::try_parse_from(args).unwrap().command else {
            panic!("expected crawl");
        };
        assert_eq!(crawl.path_prefix.as_deref(), Some("/docs"));
        assert!(Cli::try_parse_from(["dashdom", "mcp", "--path-prefix", "/docs"]).is_err());
    }

    #[test]
    fn sitemaps_are_an_explicit_crawl_option() {
        for enabled in [false, true] {
            let mut args = vec!["dashdom", "crawl", "https://example.org"];
            if enabled {
                args.push("--sitemaps");
            }
            let Command::Crawl(options) = Cli::try_parse_from(args).unwrap().command else {
                panic!("expected crawl");
            };
            assert_eq!(options.sitemaps, enabled);
        }
        assert!(Cli::try_parse_from(["dashdom", "mcp", "--sitemaps"]).is_err());
    }

    #[test]
    fn origin_allowlist_is_optional_repeatable_and_global() {
        let default = Cli::try_parse_from(["dashdom", "mcp"]).unwrap();
        assert!(default.origins.allow_origin.is_empty());
        for command in [
            &["mcp"][..],
            &["navigate", "https://example.org"],
            &["crawl", "https://example.org"],
        ] {
            let cli = Cli::try_parse_from(
                ["dashdom", "--allow-origin", "https://example.org"]
                    .iter()
                    .chain(command)
                    .chain(&["--allow-origin", "https://assets.example.org"]),
            )
            .unwrap();
            let policy = cli.network_policy().unwrap();
            assert!(policy.parse_url("https://example.org/path").is_ok());
            assert!(policy
                .parse_url("https://assets.example.org/app.js")
                .is_ok());
            assert!(policy.parse_url("https://example.com/").is_err());
        }
        for invalid in [
            "",
            "https://example.org/path?token=secret",
            "http://127.0.0.1",
        ] {
            let cli = Cli::try_parse_from([
                "dashdom",
                "--allow-origin",
                invalid,
                "mcp",
                "--allow-origin",
                "https://example.org",
            ])
            .unwrap();
            let error = cli.network_policy().unwrap_err();
            assert_eq!(error.diagnostic()["code"], "policy");
            assert!(!error.to_string().contains("secret"));
        }
    }

    #[test]
    fn dns_recheck_requires_an_explicit_bounded_interval() {
        let flag = "--dns-recheck-seconds";
        let cli = Cli::try_parse_from(["dashdom", "mcp"]).unwrap();
        assert_eq!(cli.dns_recheck_seconds, None);
        for value in ["0", "29", "-1", "86401", "1.5"] {
            assert!(Cli::try_parse_from(["dashdom", "mcp", flag, value]).is_err());
        }
        for args in [
            ["dashdom", flag, "30", "mcp"],
            ["dashdom", "mcp", flag, "86400"],
        ] {
            let cli = Cli::try_parse_from(args).unwrap();
            assert!(cli.dns_recheck_seconds.is_some());
            assert!(!cli.allow_private_network);
            cli.network_policy().unwrap();
        }
    }

    #[test]
    fn cross_origin_modules_are_an_independent_opt_in() {
        let cli = Cli::try_parse_from(["dashdom", "--allow-private-network", "mcp"]).unwrap();
        assert!(!cli.allow_cross_origin_modules);
        for args in [
            &["dashdom", "--allow-cross-origin-modules", "mcp"][..],
            &[
                "dashdom",
                "navigate",
                "https://example.com",
                "--allow-cross-origin-modules",
            ],
        ] {
            let cli = Cli::try_parse_from(args).unwrap();
            assert!(cli.allow_cross_origin_modules);
            assert!(!cli.allow_private_network);
        }
    }

    #[test]
    fn text_flags_require_one_output_mode_and_a_bounded_limit() {
        let parse = |flags: &[&str]| {
            Cli::try_parse_from(
                ["dashdom", "navigate", "https://example.com"]
                    .iter()
                    .chain(flags),
            )
        };
        assert!(parse(&["--text", "--offset", "4000"]).is_ok());
        assert!(parse(&["--article", "--offset", "2"]).is_ok());
        assert!(parse(&["--table", "0", "--limit", "2"]).is_ok());
        assert!(parse(&["--find", "東京", "--limit", "40"]).is_ok());
        for flags in [
            &["--offset", "0"][..],
            &["--text", "--limit", "4001"],
            &["--find", "東京", "--limit", "0"],
            &["--find", "東京", "--text"],
            &["--text", "--extract", "body"],
            &["--table", "1", "--article"],
            &["--article", "--find", "Paris"],
            &["--table", "0", "--extract", "td"],
        ] {
            assert!(parse(flags).is_err(), "{flags:?}");
        }
    }

    #[test]
    fn overview_and_markdown_are_standalone_output_modes() {
        for mode in ["--overview", "--markdown"] {
            let mut args = vec![
                "dashdom",
                "navigate",
                "https://example.org",
                mode,
                "--idle-ms",
                "25",
            ];
            assert!(Cli::try_parse_from(&args).is_ok());
            args.extend(["--extract", "a"]);
            assert!(Cli::try_parse_from(&args).is_err());
        }
        assert!(Cli::try_parse_from([
            "dashdom",
            "navigate",
            "https://example.org",
            "--overview",
            "--markdown"
        ])
        .is_err());
        assert!(Cli::try_parse_from([
            "dashdom",
            "crawl",
            "https://example.org",
            "--max-depth",
            "0"
        ])
        .is_ok());
    }

    #[test]
    fn navigation_flags_default_to_english_with_scripts() {
        let cli = Cli::try_parse_from(["dashdom", "navigate", "https://example.com"]).unwrap();
        let Command::Navigate(args) = cli.command else {
            panic!("expected navigate")
        };
        assert_eq!(args.language, "en");
        assert!(!args.no_js);
        let cli = Cli::try_parse_from([
            "dashdom",
            "navigate",
            "--language",
            "ja-JP",
            "--no-js",
            "https://example.com",
        ])
        .unwrap();
        let Command::Navigate(args) = cli.command else {
            panic!("expected navigate")
        };
        assert_eq!(args.language, "ja-JP");
        assert!(args.no_js);
    }
}
