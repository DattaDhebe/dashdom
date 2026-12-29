use std::net::{IpAddr, Ipv4Addr, Ipv6Addr, SocketAddr};

use thiserror::Error;
use url::{Host, Url};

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

#[derive(Clone, Copy, Debug)]
pub struct NetworkPolicy {
    allow_private_network: bool,
    https_only: bool,
    pub(crate) allow_cross_origin_modules: bool,
}

impl NetworkPolicy {
    pub fn new(allow_private_network: bool) -> Self {
        Self {
            allow_private_network,
            https_only: false,
            allow_cross_origin_modules: false,
        }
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
