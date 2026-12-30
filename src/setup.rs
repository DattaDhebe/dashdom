//! Project-local MCP configuration. Plan all files before writing any.
//! Only exact, byte-for-byte matches are treated as our own configuration.
use super::OriginArgs;
use clap::{Args, ValueEnum};
use dashdom::security::NetworkPolicy;
use serde_json::json;
use std::{
    fs::{self, OpenOptions},
    io::{self, Read, Write},
    path::{Path, PathBuf},
};

#[derive(Clone, Copy, Debug, PartialEq, ValueEnum)]
pub(super) enum Access {
    Reader,
    Browser,
}

impl Access {
    fn name(self) -> &'static str {
        match self {
            Self::Reader => "reader",
            Self::Browser => "browser",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, ValueEnum)]
enum Agent {
    Claude,
    Codex,
    Cursor,
    Gemini,
    /// GitHub Copilot in VS Code.
    Copilot,
    All,
}

const CLIENTS: [(Agent, &str, &str); 5] = [
    (Agent::Claude, "claude", ".mcp.json"),
    (Agent::Codex, "codex", ".codex/config.toml"),
    (Agent::Cursor, "cursor", ".cursor/mcp.json"),
    (Agent::Gemini, "gemini", ".gemini/settings.json"),
    (Agent::Copilot, "copilot", ".vscode/mcp.json"),
];

#[derive(Debug, Args)]
pub(super) struct Options {
    /// Pick one client or preview all supported project configurations.
    #[arg(long, value_enum)]
    agent: Agent,
    /// Reader allows a fresh static read per call. Browser exposes the full server.
    #[arg(long, value_enum, default_value_t = Access::Reader)]
    access: Access,
    /// Existing project directory. No user-wide configuration is changed.
    #[arg(long, default_value = ".", value_name = "DIR")]
    project: PathBuf,
    /// Write missing files after checking for conflicts. Never replace existing settings.
    #[arg(long)]
    apply: bool,
    /// Bind the server to this executable's absolute path instead of dashdom on PATH.
    #[arg(long)]
    current_exe: bool,
    #[command(flatten)]
    pub(super) origins: OriginArgs,
}

fn settings(agent: Agent, binary: &str, args: &[String]) -> String {
    if agent == Agent::Codex {
        // Only validated origins and fixed arguments reach this encoder.
        let command = json!(binary);
        let arguments = json!(args);
        return format!("[mcp_servers.dashdom]\ncommand = {command}\nargs = {arguments}\n");
    }
    let server = json!({"command":binary, "args":args, "type":"stdio"});
    let config = if agent == Agent::Copilot {
        json!({"servers":{"dashdom":server}})
    } else {
        json!({"mcpServers":{"dashdom":server}})
    };
    format!("{config:#}\n")
}

#[cfg(windows)]
fn linked(metadata: &fs::Metadata) -> bool {
    use std::os::windows::fs::MetadataExt;
    // Also decline directory junctions.
    metadata.file_attributes() & 0x400 != 0
}

#[cfg(not(windows))]
fn linked(metadata: &fs::Metadata) -> bool {
    metadata.is_symlink()
}

fn metadata(path: &Path) -> io::Result<Option<fs::Metadata>> {
    match fs::symlink_metadata(path) {
        Ok(m) => Ok(Some(m)),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(e) => Err(e),
    }
}

fn inspect(file: &Path, expected: &str) -> io::Result<&'static str> {
    let parent = file.parent().ok_or(io::ErrorKind::InvalidInput)?;
    if metadata(parent)?.is_some_and(|m| linked(&m) || !m.is_dir()) {
        return Ok("conflict");
    }
    let Some(info) = metadata(file)? else {
        return Ok("missing");
    };
    if linked(&info) || !info.is_file() || info.len() != expected.len() as u64 {
        return Ok("conflict");
    }
    let mut existing = Vec::new();
    fs::File::open(file)?
        .take(info.len() + 1)
        .read_to_end(&mut existing)?;
    if existing == expected.as_bytes() {
        Ok("unchanged")
    } else {
        Ok("conflict")
    }
}

fn create(file: &Path, expected: &str) -> io::Result<()> {
    let parent = file.parent().ok_or(io::ErrorKind::InvalidInput)?;
    if metadata(parent)?.is_none() {
        fs::create_dir(parent)?;
    }
    if inspect(file, expected)? != "missing" {
        return Err(io::ErrorKind::AlreadyExists.into());
    }
    let mut options = OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let mut output = options.open(file)?;
    output.write_all(expected.as_bytes())?;
    output.sync_all()
}

#[derive(serde::Serialize)]
struct Plan {
    agent: &'static str,
    path: &'static str,
    status: &'static str,
    configuration: String,
}

pub(super) fn configure(
    options: &Options,
    before: &OriginArgs,
    https_only: bool,
    policy: &NetworkPolicy,
) -> Result<(), Box<dyn std::error::Error>> {
    let root = &options.project;
    let info = fs::symlink_metadata(root)?;
    if linked(&info) || !info.is_dir() {
        return Err("expected a project directory".into());
    }
    let mut args = vec![
        "mcp".to_owned(),
        "--access".to_owned(),
        options.access.name().to_owned(),
    ];
    if https_only {
        args.push("--https-only".to_owned());
    }
    for item in before
        .allow_origin
        .iter()
        .chain(&options.origins.allow_origin)
    {
        let origin = policy.parse_url(item)?.origin().ascii_serialization();
        args.push(format!("--allow-origin={origin}"));
    }
    let binary = if options.current_exe {
        let path = std::env::current_exe()?
            .into_os_string()
            .into_string()
            .map_err(|_| "the executable path must be valid UTF-8")?;
        if path.chars().any(char::is_control) {
            return Err("unexpected control character in executable path".into());
        }
        path
    } else {
        "dashdom".to_owned()
    };
    let mut plans = Vec::new();
    let mut conflict = false;
    for (client, name, path) in CLIENTS {
        if options.agent != Agent::All && options.agent != client {
            continue;
        }
        let content = settings(client, &binary, &args);
        let status = inspect(&root.join(path), &content)?;
        conflict |= status == "conflict";
        plans.push(Plan {
            agent: name,
            path,
            status,
            configuration: content,
        });
    }
    if options.apply && !conflict {
        for plan in &mut plans {
            if plan.status == "missing" {
                create(&root.join(plan.path), &plan.configuration)?;
                plan.status = "created";
            }
        }
    }
    let report = json!({
        "scope":"project", "access":options.access.name(), "apply":options.apply,
        "conflict":conflict, "clients":plans,
    });
    println!("{report:#}");
    if options.apply && conflict {
        return Err("existing settings conflict with setup, no files created".into());
    }
    Ok(())
}
