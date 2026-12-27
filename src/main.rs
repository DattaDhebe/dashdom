use clap::{Parser, Subcommand};
use dashdom::{browser::Browser, mcp, security::NetworkPolicy};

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
    /// Fetch a page and print a compact JSON snapshot.
    Navigate { url: String },
}

#[tokio::main]
async fn main() {
    let cli = Cli::parse();
    let policy = NetworkPolicy::new(cli.allow_private_network);
    let result = match cli.command {
        Command::Mcp => mcp::serve_stdio(policy).await,
        Command::Navigate { url } => {
            let mut browser = Browser::new(policy);
            match browser.navigate(&url).await {
                Ok(snapshot) => match serde_json::to_string_pretty(&snapshot) {
                    Ok(json) => {
                        println!("{json}");
                        Ok(())
                    }
                    Err(error) => Err(Box::new(error) as Box<dyn std::error::Error>),
                },
                Err(error) => Err(Box::new(error) as Box<dyn std::error::Error>),
            }
        }
    };
    if let Err(error) = result {
        eprintln!("dashdom: {error}");
        std::process::exit(1);
    }
}

