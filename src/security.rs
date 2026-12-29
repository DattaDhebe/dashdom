use std::{
    net::{IpAddr, Ipv4Addr, Ipv6Addr, SocketAddr},
    sync::Arc,
};

use thiserror::Error;
use url::{Host, Origin, Url};

const MAX_ALLOWED_ORIGINS: usize = 64;

#[derive(Debug, Error)]
pub enum UrlPolicyError {
    #[error("invalid URL: {0}")]
    Invalid(String),
    #[error("URL scheme must be http or https")]
    UnsupportedScheme,
    #[error("URLs containing user information are not allowed")]
    UserInformation,
    #[error("network access to this host is blocked by the default policy")]
    BlockedHost,
}

#[derive(Clone, Debug)]
pub struct NetworkPolicy {
    allow_private_network: bool,
    https_only: bool,
    pub(crate) allow_cross_origin_modules: bool,
    pub(crate) dns_recheck: Option<std::time::Duration>,
    allowed_origins: Option<Arc<[Origin]>>,
}

impl NetworkPolicy {
    pub(crate) fn public_addresses_only(&self) -> bool {
        !self.allow_private_network
    }

    pub fn new(allow_private_network: bool) -> Self {
        Self {
            allow_private_network,
            https_only: false,
            allow_cross_origin_modules: false,
            dns_recheck: None,
            allowed_origins: None,
        }
    }

    /// On the first request after this interval, require the system resolver
    /// to confirm the original address set. A changed set needs a new tab.
    pub fn with_dns_recheck(mut self, seconds: u32) -> Result<Self, UrlPolicyError> {
        if !(30..=86_400).contains(&seconds) {
            return Err(UrlPolicyError::Invalid(
                "expected a DNS recheck interval of 30 to 86400 seconds".into(),
            ));
        }
        self.dns_recheck = Some(std::time::Duration::from_secs(seconds.into()));
        Ok(self)
    }

    /// Require HTTPS for all outgoing requests, including redirect hops.
    /// Address restrictions still apply independently.
    #[must_use]
    pub fn with_https_only(mut self, required: bool) -> Self {
        self.https_only = required;
        self
    }

    /// Permit anonymous cross-origin JavaScript module GETs with a valid CORS response.
    /// This does not grant access to private addresses or other cross-origin resources.
    #[must_use]
    pub fn with_cross_origin_modules(mut self, allow: bool) -> Self {
        self.allow_cross_origin_modules = allow;
        self
    }

    /// Limit requests to 1–64 exact HTTP(S) origins, including their effective ports.
    /// Every entry must pass the current policy. Reapplying this option can only
    /// narrow the set. Omit it to retain the default destination policy.
    pub fn with_allowed_origins(
        mut self,
        origins: impl IntoIterator<Item = impl AsRef<str>>,
    ) -> Result<Self, UrlPolicyError> {
        let invalid = || {
            UrlPolicyError::Invalid("expected 1–64 exact HTTP(S) origins for the allowlist".into())
        };
        let mut allowed = Vec::new();
        for (i, item) in origins.into_iter().enumerate() {
            let raw = item.as_ref();
            if i >= MAX_ALLOWED_ORIGINS || raw.len() > 2048 {
                return Err(invalid());
            }
            // URL parsing can discard empty userinfo, dot segments and whitespace.
            // Reject non-origin syntax before allowing the parser to canonicalize.
            let (scheme, rest) = raw.split_once("://").ok_or_else(invalid)?;
            let authority = rest.strip_suffix('/').unwrap_or(rest);
            if !(scheme.eq_ignore_ascii_case("http") || scheme.eq_ignore_ascii_case("https"))
                || authority.is_empty()
                || authority.ends_with(':')
                || authority.contains(['/', '\\', '@', '?', '#', '*', '%', ','])
                || raw.chars().any(|c| c.is_whitespace() || c.is_control())
            {
                return Err(invalid());
            }
            let url = self.parse_url(raw)?;
            if url.host_str().is_some_and(|host| host.contains(['*', ','])) {
                return Err(invalid());
            }
            let origin = url.origin();
            if !allowed.contains(&origin) {
                allowed.push(origin);
            }
        }
        if allowed.is_empty() {
            return Err(invalid());
        }
        self.allowed_origins = Some(allowed.into());
        Ok(self)
    }

    pub fn parse_url(&self, input: &str) -> Result<Url, UrlPolicyError> {
        let url = Url::parse(input).map_err(|error| UrlPolicyError::Invalid(error.to_string()))?;
        if !matches!(url.scheme(), "http" | "https") {
            return Err(UrlPolicyError::UnsupportedScheme);
        }
        if self.https_only && url.scheme() != "https" {
            return Err(UrlPolicyError::Invalid(
                "this process requires HTTPS".into(),
            ));
        }
        if !url.username().is_empty() || url.password().is_some() {
            return Err(UrlPolicyError::UserInformation);
        }
        let host = url
            .host()
            .ok_or_else(|| UrlPolicyError::Invalid("URL must contain a host".to_owned()))?;
        if !self.allow_private_network && is_blocked_host(host) {
            return Err(UrlPolicyError::BlockedHost);
        }
        if self
            .allowed_origins
            .as_ref()
            .is_some_and(|origins| !origins.contains(&url.origin()))
        {
            return Err(UrlPolicyError::Invalid(
                "destination origin is outside the configured allowlist".into(),
            ));
        }
        Ok(url)
    }

    pub(crate) fn check_resolved_addresses(
        &self,
        addresses: &[SocketAddr],
    ) -> Result<(), UrlPolicyError> {
        if !self.allow_private_network
            && addresses
                .iter()
                .any(|address| is_non_public_ip(address.ip()))
        {
            return Err(UrlPolicyError::BlockedHost);
        }
        Ok(())
    }
}

pub fn redact_url(url: &Url) -> String {
    let mut redacted = url.clone();
    let _ = redacted.set_password(None);
    let _ = redacted.set_username("");
    if redacted.fragment().is_some_and(|s| s.contains('=')) {
        redacted.set_fragment(None);
    }
    let pairs: Vec<(String, String)> = redacted
        .query_pairs()
        .map(|(key, value)| {
            let value = if is_sensitive(&key) {
                "[REDACTED]".to_owned()
            } else {
                value.into_owned()
            };
            (key.into_owned(), value)
        })
        .collect();
    if !pairs.is_empty() {
        redacted.set_query(None);
        let mut query = redacted.query_pairs_mut();
        for (key, value) in pairs {
            query.append_pair(&key, &value);
        }
    }
    redacted.to_string()
}

pub(crate) fn is_sensitive(name: &str) -> bool {
    let name = name.to_ascii_lowercase();
    name.split(['-', '_', '.', '[', ']']).any(|part| {
        matches!(
            part,
            "apikey"
                | "auth"
                | "authorization"
                | "code"
                | "key"
                | "password"
                | "pass"
                | "passwd"
                | "secret"
                | "session"
                | "signature"
                | "sig"
                | "token"
                | "csrf"
                | "otp"
                | "accesskey"
                | "accesstoken"
                | "refreshtoken"
        )
    })
}

fn is_blocked_host(host: Host<&str>) -> bool {
    match host {
        Host::Ipv4(address) => is_non_public_ipv4(address),
        Host::Ipv6(address) => is_non_public_ipv6(address),
        Host::Domain(domain) => {
            let domain = domain.trim_end_matches('.').to_ascii_lowercase();
            ["localhost", "local", "internal", "test", "invalid"]
                .iter()
                .any(|suffix| domain == *suffix || domain.ends_with(&format!(".{suffix}")))
        }
    }
}

fn is_non_public_ip(address: IpAddr) -> bool {
    match address {
        IpAddr::V4(address) => is_non_public_ipv4(address),
        IpAddr::V6(address) => is_non_public_ipv6(address),
    }
}

fn is_non_public_ipv4(address: Ipv4Addr) -> bool {
    let octets = address.octets();
    address.is_private()
        || address.is_loopback()
        || address.is_link_local()
        || address.is_broadcast()
        || address.is_unspecified()
        || address.is_multicast()
        || octets[0] == 0
        || octets[0] >= 240
        || (octets[0] == 100 && (64..=127).contains(&octets[1]))
        || (octets[0] == 192 && octets[1] == 0)
        || (octets[0] == 192 && octets[1] == 0 && octets[2] == 2)
        || (octets[0] == 192 && octets[1] == 88 && octets[2] == 99)
        || (octets[0] == 192 && octets[1] == 168)
        || (octets[0] == 198 && (octets[1] == 18 || octets[1] == 19))
        || (octets[0] == 198 && octets[1] == 51 && octets[2] == 100)
        || (octets[0] == 203 && octets[1] == 0 && octets[2] == 113)
}

fn is_non_public_ipv6(address: Ipv6Addr) -> bool {
    let segments = address.segments();
    address.is_unspecified()
        || address.is_loopback()
        || address.is_unique_local()
        || address.is_unicast_link_local()
        || address.is_multicast()
        || (segments[0] & 0xe000 != 0x2000)
        || (segments[0] == 0x2001 && segments[1] <= 0x01ff)
        || (segments[0] == 0x2001 && segments[1] == 0x0db8)
        || segments[0] == 0x2002
        || address.to_ipv4_mapped().is_some_and(is_non_public_ipv4)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn allows_http_and_https_public_hosts() {
        let policy = NetworkPolicy::new(false);
        assert!(policy.parse_url("https://example.com/").is_ok());
        assert!(policy.parse_url("http://93.184.216.34/").is_ok());
    }

    #[test]
    fn origin_allowlist_compares_canonical_scheme_host_and_effective_port() {
        let policy = NetworkPolicy::new(false)
            .with_allowed_origins([
                "HTTPS://Example.org:443/",
                "https://example.org",
                "https://bücher.example:8443",
                "http://[2606:4700:4700::1111]:80",
            ])
            .unwrap();
        assert_eq!(policy.allowed_origins.as_ref().unwrap().len(), 3);
        for url in [
            "https://EXAMPLE.org/path?query=yes#section",
            "https://xn--bcher-kva.example:8443/a.js",
            "http://[2606:4700:4700:0:0:0:0:1111]/",
        ] {
            assert!(policy.parse_url(url).is_ok());
        }
        for url in [
            "http://example.org:443/",
            "https://example.org:8443/",
            "https://api.example.org/",
            "https://example.org.example.com/",
            "https://bücher.example/",
        ] {
            let error = policy.parse_url(url).unwrap_err().to_string();
            assert!(error.contains("allowlist") && !error.contains(url));
        }
        assert!(policy
            .with_allowed_origins(["https://other.example.org"])
            .is_err());
    }

    #[test]
    fn origin_allowlist_rejects_invalid_lists_in_full() {
        let policy = || NetworkPolicy::new(true);
        assert!(policy().with_allowed_origins(Vec::<String>::new()).is_err());
        assert!(policy()
            .with_allowed_origins(["https://example.org"; MAX_ALLOWED_ORIGINS + 1])
            .is_err());
        for invalid in [
            "",
            "*",
            "example.org",
            "ftp://example.org",
            "https://*.example.org",
            "https://example.org:",
            "https://example.org:65536",
            "https://example.org,example.net",
            "https://example.org/..",
            "https://example.org//",
            "https://example.org?",
            "https://example.org/#",
            "https://example.org\\",
            "https://@example.org",
            "https://user:secret@example.org",
            "https://%2a.example.org",
            "https://example.\norg",
            "https:///example.org",
        ] {
            let err = policy()
                .with_allowed_origins(["https://example.com", invalid])
                .unwrap_err();
            assert!(!err.to_string().contains("secret"));
        }
    }

    #[test]
    fn origin_allowlist_never_grants_private_or_insecure_transport() {
        assert!(NetworkPolicy::new(false)
            .with_allowed_origins(["http://127.0.0.1"])
            .is_err());
        let policy = NetworkPolicy::new(false)
            .with_allowed_origins(["https://example.org", "http://example.org"])
            .unwrap()
            .with_https_only(true);
        assert!(policy.parse_url("http://example.org").is_err());
        assert!(policy.parse_url("https://user@example.org").is_err());
        assert!(policy
            .check_resolved_addresses(&["127.0.0.1:443".parse().unwrap()])
            .is_err());
    }

    #[test]
    fn https_only_rechecks_redirects_and_preserves_host_policy() {
        let policy = NetworkPolicy::new(false)
            .with_https_only(true)
            .with_cross_origin_modules(true);
        let from = policy.parse_url("https://example.org/").unwrap();
        assert!(policy
            .parse_url(from.join("/more").unwrap().as_str())
            .is_ok());
        for location in ["http://example.org:443/next", "//127.0.0.1/", "file:///tmp"] {
            let target = from.join(location).unwrap();
            assert!(policy.parse_url(target.as_str()).is_err());
        }
        assert!(NetworkPolicy::new(true)
            .with_https_only(true)
            .parse_url("http://localhost/")
            .is_err());
    }

    #[test]
    fn blocks_local_addresses_and_local_names_by_default() {
        let policy = NetworkPolicy::new(false);
        for url in [
            "http://127.0.0.1/",
            "http://10.1.2.3/",
            "http://[::1]/",
            "http://printer.local/",
            "http://metadata.internal/",
            "http://service.test/",
        ] {
            assert!(matches!(
                policy.parse_url(url),
                Err(UrlPolicyError::BlockedHost)
            ));
        }
    }

    #[test]
    fn rejects_non_http_schemes_and_user_information() {
        let policy = NetworkPolicy::new(false);
        assert!(matches!(
            policy.parse_url("file:///etc/passwd"),
            Err(UrlPolicyError::UnsupportedScheme)
        ));
        assert!(matches!(
            policy.parse_url("https://user:pass@example.com/"),
            Err(UrlPolicyError::UserInformation)
        ));
    }

    #[test]
    fn rejects_private_dns_answers() {
        let policy = NetworkPolicy::new(false);
        let addresses = ["93.184.216.34:443", "169.254.169.254:443"]
            .map(|address| address.parse().expect("socket address"));
        assert!(matches!(
            policy.check_resolved_addresses(&addresses),
            Err(UrlPolicyError::BlockedHost)
        ));
    }

    #[test]
    fn blocks_ipv6_special_purpose_ranges() {
        let policy = NetworkPolicy::new(false);
        for address in ["2001:db8::1", "2001:1::1", "2002:a00:1::1"] {
            let address = format!("[{address}]:443").parse().expect("socket address");
            assert!(matches!(
                policy.check_resolved_addresses(&[address]),
                Err(UrlPolicyError::BlockedHost)
            ));
        }
    }

    #[test]
    fn explicit_private_network_opt_in_allows_local_hosts() {
        let policy = NetworkPolicy::new(true);
        assert!(policy.parse_url("http://127.0.0.1/").is_ok());
    }

    #[test]
    fn redacts_sensitive_query_parameters() {
        let url = Url::parse("https://example.com/path?token=secret&view=full&API_KEY=hidden")
            .expect("valid URL");
        let safe = redact_url(&url);
        assert!(safe.contains("token=%5BREDACTED%5D"));
        assert!(safe.contains("view=full"));
        assert!(!safe.contains("secret"));
        assert!(!safe.contains("hidden"));
    }

    #[test]
    fn credentials_and_oauth_fragments_are_never_returned_in_urls() {
        let url = Url::parse(
            "https://name:secret@example.com/?refresh_token=secret&view=full#access_token=secret",
        )
        .unwrap();
        assert_eq!(
            redact_url(&url),
            "https://example.com/?refresh_token=%5BREDACTED%5D&view=full"
        );
    }
}
