//! Run `cargo run --offline --locked --example static_reader -- --live` to
//! read DashDOM's public install page. Without the flag no request is sent.

use dashdom::reader::{ReadError, StaticReader};
use std::{env, process::ExitCode};

const ORIGIN: &str = "https://dattadhebe.github.io";
const PAGE: &str = "https://dattadhebe.github.io/dashdom/install.html";
const EXPECTED_TITLE: &str =
    "Install DashDOM · Browser engine for automation, crawling and AI agents";

async fn inspect() -> Result<(), ReadError> {
    let reader = StaticReader::new(ORIGIN)?;
    let window = reader.read_window(PAGE, 0, 500).await?;
    // Log only counts and a comparison. Keep untrusted page text out of logs.
    println!(
        "status={} title_chars={} title_matches={} text_chars={} total_chars={} more={}",
        window.status,
        window.title.chars().count(),
        window.title == EXPECTED_TITLE,
        window.text.chars().count(),
        window.total,
        window.next_offset.is_some(),
    );
    Ok(())
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> ExitCode {
    if !env::args_os().skip(1).eq(["--live"]) {
        eprintln!("Pass --live to read the public DashDOM install page.");
        return ExitCode::SUCCESS;
    }
    match inspect().await {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("read_error={}", error.code());
            ExitCode::FAILURE
        }
    }
}
