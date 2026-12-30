//! A fast, lightweight browser engine for automation, crawling and AI agents. JavaScript execution, no graphical rendering.
//!
//! For static text on a single approved HTTPS origin, use [`reader::StaticReader`].
//! The lower-level browser API also supports persistent tabs and scripts.
//!
//! ```no_run
//! use dashdom::{browser::{Browser, BrowserError, NavigationOptions}, security::NetworkPolicy};
//!
//! # async fn inspect() -> Result<(), BrowserError> {
//! let mut tab = Browser::new(NetworkPolicy::new(false));
//! let options = NavigationOptions { language: "fr".into(), javascript: true };
//! let page = tab.navigate_with_options("https://example.com/", options).await?;
//! let links = tab.extract("a[href]", 10)?;
//! println!("{} links at {}", links.len(), page.url);
//! let found = tab.read_text(Some("documentation"), 0, 160, Some(page.revision))?;
//! if let Some(position) = found.match_offset {
//!     println!("Found at character {position}: {}", found.text);
//! }
//! # Ok(())
//! # }
//! ```
pub mod browser;
mod content_policy;
pub mod crawl;
pub mod document;
pub mod mcp;
mod network;
pub mod reader;
mod script;
pub mod security;
