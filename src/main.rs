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
    #[arg(long)]
    extract: Option<String>,
}

async fn navigate(
    policy: NetworkPolicy,
    args: NavigateArgs,
) -> Result<(), Box<dyn std::error::Error>> {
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
        None => serde_json::to_value(page)?,
    };
    println!("{}", serde_json::to_string_pretty(&result)?);
    Ok(())
}

#[tokio::main]
async fn main() {
    let cli = Cli::parse();
    let policy = NetworkPolicy::new(cli.allow_private_network);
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
