use clap::Parser;

#[derive(Debug, Parser)]
#[command(
    name = "dashdom",
    version,
    about = "A fast, AI-oriented browser runtime with MCP support"
)]
struct Cli {}

fn main() {
    let _cli = Cli::parse();
    println!("Dashdom is an early-stage scaffold; browser features are not implemented yet.");
}

