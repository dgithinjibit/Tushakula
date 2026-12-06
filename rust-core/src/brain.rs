//! HTTP client for the Python brain.
//!
//! Contract (must match python-brain/tushakula/api/schemas.py):
//!   POST {base_url}/turn
//!   Request:  SessionSnapshot (call_sid, from_number, transcript, lang, turn_index)
//!   Response: BrainReply     (reply, action, trace)

use serde::{Deserialize, Serialize};
use thiserror::Error;
use tracing::{debug, error};

use crate::turn::session::SessionSnapshot;

// ---------------------------------------------------------------------------
// Error type
// ---------------------------------------------------------------------------

#[derive(Debug, Error)]
pub enum BrainError {
    #[error("http request failed: {0}")]
    Http(#[from] reqwest::Error),

    #[error("brain returned status {0}")]
    Status(u16),

    #[error("brain returned invalid json: {0}")]
    Parse(String),
}

// ---------------------------------------------------------------------------
// Wire types (must mirror Python schemas exactly)
// ---------------------------------------------------------------------------

/// Request body sent to the brain. Matches `TurnRequest` in Python.
#[derive(Debug, Clone, Serialize)]
pub struct TurnRequest {
    pub call_sid: String,
    pub from_number: String,
    pub transcript: String,
    pub lang: Option<String>,
    pub turn_index: usize,
}

impl From<SessionSnapshot> for TurnRequest {
    fn from(s: SessionSnapshot) -> Self {
        Self {
            call_sid: s.call_sid,
            from_number: s.from_number,
            transcript: s.transcript,
            lang: s.lang,
            turn_index: s.turn_index,
        }
    }
}

/// Response body from the brain. Matches `TurnResponse` in Python.
#[derive(Debug, Clone, Deserialize)]
pub struct BrainReply {
    pub reply: String,

    /// `"reply"` | `"escalate"` | `"end"`
    #[serde(default = "default_action")]
    pub action: String,

    /// MeTTa reasoning trace (Phase 2+). Empty in Phase 1.
    #[serde(default)]
    pub trace: Vec<String>,
}

fn default_action() -> String {
    "reply".to_string()
}

// ---------------------------------------------------------------------------
// Client
// ---------------------------------------------------------------------------

#[derive(Clone)]
pub struct BrainClient {
    http: reqwest::Client,
    base_url: String,
}

impl BrainClient {
    pub fn new(base_url: impl Into<String>) -> Self {
        Self {
            http: reqwest::Client::builder()
                .timeout(std::time::Duration::from_secs(15))
                .build()
                .expect("valid http client"),
            base_url: base_url.into(),
        }
    }

    /// Send one completed turn to the brain and get a reply.
    pub async fn turn(&self, snapshot: &SessionSnapshot) -> Result<BrainReply, BrainError> {
        let url = format!("{}/turn", self.base_url.trim_end_matches('/'));
        let req: TurnRequest = snapshot.clone().into();

        debug!(call = %req.call_sid, turn = req.turn_index, "calling brain");

        let res = self.http.post(&url).json(&req).send().await?;
        let status = res.status();

        if !status.is_success() {
            let body = res.text().await.unwrap_or_default();
            error!(status = %status, body, "brain error response");
            return Err(BrainError::Status(status.as_u16()));
        }

        let reply: BrainReply = res
            .json()
            .await
            .map_err(|e| BrainError::Parse(e.to_string()))?;

        debug!(action = %reply.action, "brain replied");
        Ok(reply)
    }

    /// Quick health check against the brain's /health endpoint.
    pub async fn health(&self) -> Result<bool, BrainError> {
        let url = format!("{}/health", self.base_url.trim_end_matches('/'));
        let res = self.http.get(&url).send().await?;
        Ok(res.status().is_success())
    }
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_brain_reply_deserialize_minimal() {
        let raw = r#"{"reply":"hello"}"#;
        let r: BrainReply = serde_json::from_str(raw).unwrap();
        assert_eq!(r.reply, "hello");
        assert_eq!(r.action, "reply", "action defaults to reply");
        assert!(r.trace.is_empty());
    }

    #[test]
    fn test_brain_reply_deserialize_full() {
        let raw = r#"{
            "reply": "Denied: window is 14 days.",
            "action": "reply",
            "trace": ["within-window(o123,false)", "rule:refund-window failed"]
        }"#;
        let r: BrainReply = serde_json::from_str(raw).unwrap();
        assert_eq!(r.trace.len(), 2);
        assert!(r.reply.contains("14 days"));
    }

    #[test]
    fn test_brain_reply_deserialize_escalate() {
        let raw = r#"{
            "reply": "Connecting you to a teammate now.",
            "action": "escalate",
            "trace": ["rule:explicit-human-request matched"]
        }"#;
        let r: BrainReply = serde_json::from_str(raw).unwrap();
        assert_eq!(r.action, "escalate");
        assert_eq!(r.trace.len(), 1);
    }

    #[test]
    fn test_turn_request_from_snapshot() {
        let snap = SessionSnapshot {
            call_sid: "CA123".to_string(),
            from_number: "+254700111222".to_string(),
            transcript: "I want a refund".to_string(),
            lang: Some("en-US".to_string()),
            turn_index: 2,
        };
        let req: TurnRequest = snap.into();
        assert_eq!(req.call_sid, "CA123");
        assert_eq!(req.transcript, "I want a refund");
        assert_eq!(req.turn_index, 2);
        assert_eq!(req.lang.as_deref(), Some("en-US"));
    }

    #[test]
    fn test_base_url_trailing_slash_normalized() {
        let c = BrainClient::new("http://localhost:8080/");
        assert_eq!(c.base_url, "http://localhost:8080/");
        // The URL is built with trim_end_matches, so it works either way.
        let url = format!("{}/turn", c.base_url.trim_end_matches('/'));
        assert_eq!(url, "http://localhost:8080/turn");
    }

    #[test]
    fn test_error_display() {
        let e = BrainError::Status(500);
        assert_eq!(e.to_string(), "brain returned status 500");
    }
}