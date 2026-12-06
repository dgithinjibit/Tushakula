//! X-Twilio-Signature validation (HMAC-SHA1, base64).
//!
//! Twilio signs `url + sorted(param_key + param_value)` with the auth token.
//! For the WebSocket handshake there are no POST params, so the payload is
//! the URL itself (plus any query parameters, sorted).
//!
//! Reference: https://www.twilio.com/docs/usage/security#validating-requests

use base64::Engine;
use hmac::{Hmac, Mac};
use sha1::Sha1;
use std::collections::BTreeMap;

type HmacSha1 = Hmac<Sha1>;

/// Compute the expected signature for a URL + params.
pub fn compute_signature(auth_token: &str, url: &str, params: &BTreeMap<String, String>) -> String {
    let mut payload = String::from(url);
    for (k, v) in params {
        payload.push_str(k);
        payload.push_str(v);
    }
    let mut mac = HmacSha1::new_from_slice(auth_token.as_bytes())
        .expect("HMAC accepts any key length");
    mac.update(payload.as_bytes());
    base64::engine::general_purpose::STANDARD.encode(mac.finalize().into_bytes())
}

/// Constant-time comparison of the provided header against the computed value.
pub fn validate_signature(
    auth_token: &str,
    url: &str,
    params: &BTreeMap<String, String>,
    provided: &str,
) -> bool {
    let expected = compute_signature(auth_token, url, params);
    constant_time_eq(expected.as_bytes(), provided.as_bytes())
}

fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    a.iter().zip(b).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn roundtrip_signature_validates() {
        let token = "test-auth-token";
        let url = "wss://tushakula.example.com/ws";
        let params = BTreeMap::new();
        let sig = compute_signature(token, url, &params);
        assert!(validate_signature(token, url, &params, &sig));
    }

    #[test]
    fn wrong_token_fails_validation() {
        let url = "wss://tushakula.example.com/ws";
        let params = BTreeMap::new();
        let sig = compute_signature("right-token", url, &params);
        assert!(!validate_signature("wrong-token", url, &params, &sig));
    }

    #[test]
    fn tampered_url_fails_validation() {
        let token = "tok";
        let params = BTreeMap::new();
        let sig = compute_signature(token, "wss://a.example.com/ws", &params);
        assert!(!validate_signature(token, "wss://evil.example.com/ws", &params, &sig));
    }

    #[test]
    fn params_are_order_independent() {
        // BTreeMap sorts keys, so insertion order must not matter.
        let token = "tok";
        let url = "https://mycompany.com/myapp.php?foo=1&bar=2";
        let mut p1 = BTreeMap::new();
        p1.insert("CallSid".into(), "CA1234567890ABCDE".into());
        p1.insert("From".into(), "+14158675309".into());
        let mut p2 = BTreeMap::new();
        p2.insert("From".into(), "+14158675309".into());
        p2.insert("CallSid".into(), "CA1234567890ABCDE".into());
        assert_eq!(
            compute_signature(token, url, &p1),
            compute_signature(token, url, &p2)
        );
    }

    #[test]
    fn twilio_docs_example_vector() {
        // Canonical example from Twilio's "Validate incoming requests" docs:
        // auth token "12345", URL with query string, sorted POST params.
        let token = "12345";
        let url = "https://mycompany.com/myapp.php?foo=1&bar=2";
        let mut params = BTreeMap::new();
        params.insert("CallSid".to_string(), "CA1234567890ABCDE".to_string());
        params.insert("Caller".to_string(), "+14158675309".to_string());
        params.insert("Digits".to_string(), "1234".to_string());
        params.insert("From".to_string(), "+14158675309".to_string());
        params.insert("To".to_string(), "+18005551212".to_string());
        let sig = compute_signature(token, url, &params);
        assert_eq!(sig, "RSOYDt4T1cUTdK1PDd93/VVr8B8=");
    }

    #[test]
    fn constant_time_eq_behaves() {
        assert!(super::constant_time_eq(b"abc", b"abc"));
        assert!(!super::constant_time_eq(b"abc", b"abd"));
        assert!(!super::constant_time_eq(b"abc", b"ab"));
    }
}