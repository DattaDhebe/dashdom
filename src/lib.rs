//! Headless HTTP(S) navigation with per-tab state and embedded JavaScript.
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
//! # Ok(())
//! # }
//! ```
pub mod browser;
pub mod document;
pub mod mcp;
mod network;
mod script;
pub mod security;
