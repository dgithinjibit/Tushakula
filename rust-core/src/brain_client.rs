//! HTTP client for communicating with the Python brain service.
//!
//! The brain service runs on Python and handles:
//! - Intent classification
//! - Policy evaluation via MeTTa
//! - Tool orchestration
//! - Reply generation
//!
//! This client sends turn data and receives structured responses.

use reqwest::Client;
use serde::{Deserialize, Serialize};
use std::time::Duration;
use thiserror::Error;
use tracing::{debug, error, info, warn};

// ---------------------------------------------------------------------------
// Error types
// ---------------------------------------------------------------------------

#[derive(Debug, Error)]
pub enum BrainClientError {
    #[error("HTTP request failed: {0}")]
    HttpError(#[from] reqwest::Error),

    #[error("Brain service returned status {0}: {1}")]
    BadStatus(u16, String),

    #[error("Failed to serialize request: {0}")]
    SerializationError(#[from] serde_json::Error),

    #[error("Brain service timeout after {0}s")]
    Timeout(u64),

    #[error("Brain service unavailable: {0}")]
    Unavailable(String),
}

// ---------------------------------------------------------------------------
// Request/Response types
// ---------------------------------------------------------------------------

/// Request sent to the brain for each completed turn.
#[derive(Debug, Clone, Serialize)]
pub struct TurnRequest {
    /// Unique call session ID
    pub call_sid: String,
    /// Caller's phone number
    pub from_number: String,
    /// The transcribed user speech
    pub transcript: String,
    /// Turn number in the conversation (0-indexed)
    pub turn_index: usize,
    /// Detected language code (e.g., "en-US")
    #[serde(skip_serializing_if = "Option::is_none")]
    pub lang: Option<String>,
    /// DTMF digits pressed during this turn, if any
    #[serde(skip_serializing_if = "Option::is_none")]
    pub dtmf_digits: Option<Vec<String>>,
}

/// Action the brain wants the voice agent to take.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum ActionType {
    /// Continue the conversation with the reply
    Continue,
    /// Escalate to a human agent
    Escalate,
    /// Mark the ticket as resolved and end
    Resolve,
    /// Block the action (policy violation)
    Block,
}

/// Response from the brain service.
#[derive(Debug, Clone, Deserialize)]
pub struct TurnResponse {
    /// The text to speak to the caller
    pub reply: String,
    /// The action to take
    pub action: ActionType,
    /// MeTTa policy reasoning trace (list of rule evaluations)
    #[serde(default)]
    pub trace: Vec<String>,
    /// Ticket ID if one was created/updated
    #[serde(skip_serializing_if = "Option::is_none")]
    pub ticket_id: Option<String>,
    /// Additional metadata
    #[serde(default)]
    pub metadata: serde_json::Value,
}

// ---------------------------------------------------------------------------
// Client implementation
// ---------------------------------------------------------------------------

/// Client for the Tushakula Python brain service.
#[derive(Clone)]
pub struct BrainClient {
    client: Client,
    base_url: String,
    timeout_secs: u64,
}

impl BrainClient {
    /// Create a new brain client.
    ///
    /// # Arguments
    /// * `base_url` - The base URL of the brain service (e.g., "http://localhost:8080")
    /// * `timeout_secs` - Request timeout in seconds
    pub fn new(base_url: impl Into<String>, timeout_secs: u64) -> Self {
        let base_url = base_url.into();
        let base_url = base_url.trim_end_matches('/').to_string();

        Self {
            client: Client::builder()
                .timeout(Duration::from_secs(timeout_secs))
                .connect_timeout(Duration::from_secs(5))
                .build()
                .expect("Failed to create HTTP client"),
            base_url,
            timeout_secs,
        }
    }

    /// Send a turn to the brain and get a response.
    pub async fn send_turn(&self, request: TurnRequest) -> Result<TurnResponse, BrainClientError> {
        let url = format!("{}/turn", self.base_url);
        debug!(call_sid = %request.call_sid, turn = request.turn_index, "Sending turn to brain");

        let response = self
            .client
            .post(&url)
            .json(&request)
            .send()
            .await
            .map_err(|e| {
                if e.is_timeout() {
                    BrainClientError::Timeout(self.timeout_secs)
                } else if e.is_connect() {
                    BrainClientError::Unavailable(format!("Cannot connect to {}", self.base_url))
                } else {
                    BrainClientError::HttpError(e)
                }
            })?;

        let status = response.status();
        if !status.is_success() {
            let body = response.text().await.unwrap_or_default();
            error!(status = %status, body = %body, "Brain service error");
            return Err(BrainClientError::BadStatus(status.as_u16(), body));
        }

        let turn_response: TurnResponse = response.json().await?;
        debug!(
            call_sid = %request.call_sid,
            action = ?turn_response.action,
            "Brain responded"
        );

        Ok(turn_response)
    }

    /// Health check the brain service.
    pub async fn health_check(&self) -> Result<bool, BrainClientError> {
        let url = format!("{}/health", self.base_url);

        let response = self
            .client
            .get(&url)
            .send()
            .await
            .map_err(|e| {
                if e.is_connect() {
                    BrainClientError::Unavailable(format!("Cannot connect to {}", self.base_url))
                } else {
                    BrainClientError::HttpError(e)
                }
            })?;

        Ok(response.status().is_success())
    }

    /// Get the base URL this client is configured with.
    pub fn base_url(&self) -> &str {
        &self.base_url
    }
}

impl std::fmt::Debug for BrainClient {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("BrainClient")
            .field("base_url", &self.base_url)
            .field("timeout_secs", &self.timeout_secs)
            .finish()
    }
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_client_creation() {
        let client = BrainClient::new("http://localhost:8080", 10);
        assert_eq!(client.base_url(), "http://localhost:8080");
        assert_eq!(client.timeout_secs, 10);
    }

    #[test]
    fn test_client_strips_trailing_slash() {
        let client = BrainClient::new("http://localhost:8080/", 10);
        assert_eq!(client.base_url(), "http://localhost:8080");
    }

    #[test]
    fn test_turn_request_serialization() {
        let request = TurnRequest {
            call_sid: "CA123".to_string(),
            from_number: "+254700111222".to_string(),
            transcript: "I want a refund".to_string(),
            turn_index: 0,
            lang: Some("en-US".to_string()),
            dtmf_digits: None,
        };

        let json = serde_json::to_string(&request).unwrap();
        assert!(json.contains("CA123"));
        assert!(json.contains("refund"));
        assert!(!json.contains("dtmf_digits")); // Should be skipped when None
    }

    #[test]
    fn test_turn_request_with_dtmf() {
        let request = TurnRequest {
            call_sid: "CA123".to_string(),
            from_number: "+254700111222".to_string(),
            transcript: "".to_string(),
            turn_index: 1,
            lang: None,
            dtmf_digits: Some(vec!["1".to_string(), "2".to_string(), "3".to_string()]),
        };

        let json = serde_json::to_string(&request).unwrap();
        assert!(json.contains("dtmf_digits"));
        assert!(json.contains("1"));
    }

    #[test]
    fn test_turn_response_deserialization() {
        let json = r#"{
            "reply": "I can help you with that refund.",
            "action": "continue",
            "trace": ["Rule 1: refund window check passed"],
            "ticket_id": "TK-001",
            "metadata": {"confidence": 0.95}
        }"#;

        let response: TurnResponse = serde_json::from_str(json).unwrap();
        assert_eq!(response.reply, "I can help you with that refund.");
        assert_eq!(response.action, ActionType::Continue);
        assert_eq!(response.trace.len(), 1);
        assert_eq!(response.ticket_id, Some("TK-001".to_string()));
    }

    #[test]
    fn test_turn_response_minimal() {
        let json = r#"{
            "reply": "Escalating to human agent.",
            "action": "escalate",
            "trace": []
        }"#;

        let response: TurnResponse = serde_json::from_str(json).unwrap();
        assert_eq!(response.action, ActionType::Escalate);
        assert!(response.ticket_id.is_none());
        assert!(response.metadata.is_null() || response.metadata == serde_json::Value::Null);
    }

    #[test]
    fn test_action_type_variants() {
        let continue_json = r#""continue""#;
        let escalate_json = r#""escalate""#;
        let resolve_json = r#""resolve""#;
        let block_json = r#""block""#;

        assert_eq!(
            serde_json::from_str::<ActionType>(continue_json).unwrap(),
            ActionType::Continue
        );
        assert_eq!(
            serde_json::from_str::<ActionType>(escalate_json).unwrap(),
            ActionType::Escalate
        );
        assert_eq!(
            serde_json::from_str::<ActionType>(resolve_json).unwrap(),
            ActionType::Resolve
        );
        assert_eq!(
            serde_json::from_str::<ActionType>(block_json).unwrap(),
            ActionType::Block
        );
    }

    #[test]
    fn test_error_display() {
        let err = BrainClientError::Timeout(30);
        assert_eq!(err.to_string(), "Brain service timeout after 30s");

        let err = BrainClientError::BadStatus(500, "Internal error".to_string());
        assert_eq!(err.to_string(), "Brain service returned status 500: Internal error");

        let err = BrainClientError::Unavailable("Cannot connect".to_string());
        assert_eq!(err.to_string(), "Brain service unavailable: Cannot connect");
    }

    #[tokio::test]
    async fn test_health_check_unavailable() {
        let client = BrainClient::new("http://localhost:9999", 2);
        let result = client.health_check().await;
        assert!(result.is_err());
        match result.unwrap_err() {
            BrainClientError::Unavailable(_) => {} // Expected
            other => panic!("Expected Unavailable, got: {:?}", other),
        }
    }

    #[tokio::test]
    async fn test_send_turn_unavailable() {
        let client = BrainClient::new("http://localhost:9999", 2);
        let request = TurnRequest {
            call_sid: "CA123".to_string(),
            from_number: "+254700111222".to_string(),
            transcript: "test".to_string(),
            turn_index: 0,
            lang: None,
            dtmf_digits: None,
        };

        let result = client.send_turn(request).await;
        assert!(result.is_err());
    }
}