use clap::{Args, Parser, Subcommand};
use dashdom::{
    browser::{Browser, NavigationOptions},
    mcp,
    security::NetworkPolicy,
};

#[derive(Debug, Parser)]
#[command(
    name = "dashdom",
    version,
    about = "A headless browser runtime for AI agents"
)]
struct Cli {
    #[arg(
        long,
        global = true,
        help = "Allow access to private, loopback, and local network addresses"
    )]
    allow_private_network: bool,
    /// Allow anonymous cross-origin JavaScript module requests subject to CORS.
    #[arg(long, global = true)]
    allow_cross_origin_modules: bool,
    #[command(subcommand)]
    command: Command,
}

#[derive(Debug, Subcommand)]
enum Command {
    /// Run the MCP server over standard input and output.
    Mcp,
    /// Load a page and print its JSON snapshot or matching elements.
    Navigate(NavigateArgs),
}

#[derive(Debug, Args)]
struct NavigateArgs {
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
    /// Maximum time to wait for the selector, in milliseconds.
    #[arg(long, default_value_t = 5000, value_parser = clap::value_parser!(u64).range(1..=30000))]
    timeout_ms: u64,
    /// Return matching elements with the source URL.
    #[arg(long, conflicts_with = "reading")]
    extract: Option<String>,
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
) -> Result<(), Box<dyn std::error::Error>> {
    if (args.article || args.table.is_some()) && args.limit.is_some_and(|n| n > 20) {
        return Err("article and table limits must be between 1 and 20".into());
    }
    let offset = args.offset.unwrap_or(0);
    let limit = usize::from(args.limit.unwrap_or(10));
    let mut browser = Browser::new(policy);
    let options = NavigationOptions {
        language: args.language,
        javascript: !args.no_js,
    };
    let mut page = browser.navigate_with_options(&args.url, options).await?;
    if let Some(selector) = args.wait_for {
        page = browser
            .wait(
                &selector,
                None,
                std::time::Duration::from_millis(args.timeout_ms),
            )
            .await?;
    }
    let result = match args.extract {
        Some(css) => serde_json::json!({"url":page.url,"elements":browser.extract(&css,100)?}),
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

#[tokio::main]
async fn main() {
    let cli = Cli::parse();
    let policy = NetworkPolicy::new(cli.allow_private_network)
        .with_cross_origin_modules(cli.allow_cross_origin_modules);
    let result = match cli.command {
        Command::Mcp => mcp::serve_stdio(policy).await,
        Command::Navigate(args) => navigate(policy, args).await,
    };
    if let Err(error) = result {
        eprintln!("dashdom: {error}");
        std::process::exit(1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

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
