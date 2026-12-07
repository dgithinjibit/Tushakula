//! HTTP client for communicating with the Python brain service.

use reqwest::Client;
use serde::{Deserialize, Serialize};
use std::time::Duration;
use thiserror::Error;
use tracing::{debug, error, info};

use crate::turn::session::SessionSnapshot;

#[derive(Debug, Error)]
pub enum BrainError {
    #[error("HTTP request failed: {0}")]
    Http(#[from] reqwest::Error),

    #[error("Brain service returned status {0}: {1}")]
    BadStatus(u16, String),

    #[error("Failed to parse brain response: {0}")]
    Parse(String),
}

#[derive(Debug, Clone, Serialize)]
pub struct TurnRequest {
    pub ticket_id: String,
    pub user_id: String,
    pub transcript: String,
    pub turn_index: usize,
}

#[derive(Debug, Clone, Deserialize)]
pub struct TurnResponse {
    pub reply: String,
    pub action: String, // "continue", "escalate", "resolve", "block"
    pub confidence: f64,
    #[serde(default)]
    pub trace: Vec<String>,
}

#[derive(Clone)]
pub struct BrainClient {
    client: Client,
    base_url: String,
}

impl BrainClient {
    pub fn new(base_url: impl Into<String>) -> Self {
        let base_url = base_url.into().trim_end_matches('/').to_string();
        Self {
            client: Client::builder()
                .timeout(Duration::from_secs(15))
                .build()
                .expect("Failed to create HTTP client"),
            base_url,
        }
    }

    /// Called by the WebSocket handler with a session snapshot.
    pub async fn turn(&self, snapshot: &SessionSnapshot) -> Result<TurnResponse, BrainError> {
        let req = TurnRequest {
            ticket_id: snapshot.call_sid.clone(),
            user_id: snapshot.from_number.clone(),
            transcript: snapshot.transcript.clone(),
            turn_index: snapshot.turn_index,
        };
        self.process_turn(req).await
    }

    /// Core HTTP request logic.
    pub async fn process_turn(&self, req: TurnRequest) -> Result<TurnResponse, BrainError> {
        let url = format!("{}/api/turn", self.base_url);
        info!("Calling brain with transcript: {}", req.transcript);

        let response = self.client.post(&url).json(&req).send().await?;
        let status = response.status();

        if !status.is_success() {
            let body = response.text().await.unwrap_or_default();
            error!(status = %status, body = %body, "Brain service error");
            return Err(BrainError::BadStatus(status.as_u16(), body));
        }

        let turn_response: TurnResponse = response
            .json()
            .await
            .map_err(|e| BrainError::Parse(e.to_string()))?;

        debug!(action = %turn_response.action, "Brain responded");
        Ok(turn_response)
    }

    pub async fn health_check(&self) -> Result<bool, BrainError> {
        let url = format!("{}/api/health", self.base_url);
        let response = self.client.get(&url).send().await?;
        Ok(response.status().is_success())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_client_creation() {
        let client = BrainClient::new("http://localhost:8000");
        assert_eq!(client.base_url, "http://localhost:8000");
    }

    #[test]
    fn test_turn_request_serialization() {
        let req = TurnRequest {
            ticket_id: "T1".to_string(),
            user_id: "U1".to_string(),
            transcript: "I want a refund".to_string(),
            turn_index: 0,
        };
        let json = serde_json::to_string(&req).unwrap();
        assert!(json.contains("T1"));
        assert!(json.contains("refund"));
    }

    #[test]
    fn test_turn_response_deserialization() {
        let json = r#"{
            "reply": "I'll connect you with a human agent.",
            "action": "escalate",
            "confidence": 0.9,
            "trace": ["Rule 'human_request' matched"]
        }"#;
        let resp: TurnResponse = serde_json::from_str(json).unwrap();
        assert_eq!(resp.action, "escalate");
        assert_eq!(resp.trace.len(), 1);
    }

    #[tokio::test]
    async fn test_health_check_unavailable() {
        let client = BrainClient::new("http://localhost:9999");
        let result = client.health_check().await;
        assert!(result.is_err());
    }

    #[tokio::test]
    #[ignore = "requires Python brain running on port 8000"]
    async fn test_live_brain_connection() {
        // This test requires the Python brain to be running on port 8000
        let client = BrainClient::new("http://localhost:8000");
        
        // 1. Verify the Python brain is healthy
        let is_healthy = client.health_check().await.unwrap();
        assert!(is_healthy, "Python brain should be healthy at localhost:8000");

        // 2. Test a turn that should trigger the "human_request" policy
        let req = TurnRequest {
            ticket_id: "T-LIVE-001".to_string(),
            user_id: "U-LIVE-001".to_string(),
            transcript: "I need to speak to a human agent immediately".to_string(),
            turn_index: 0,
        };

        let resp = client.process_turn(req).await.unwrap();
        
        // Verify the response matches what we expect from the Python brain
        assert_eq!(resp.action, "escalate", "Expected escalation for human request");
        assert!(
            resp.reply.to_lowercase().contains("human"),
            "Reply should mention human agent, got: {}",
            resp.reply
        );
        
        // Verify the trace shows the policy rule fired
        let trace_str = resp.trace.join(" ").to_lowercase();
        assert!(
            trace_str.contains("human_request") || trace_str.contains("escalate"),
            "Trace should show policy rule matching, got: {:?}",
            resp.trace
        );
        
        println!("Live integration test passed!");
        println!("   Action: {}", resp.action);
        println!("   Reply: {}", resp.reply);
        println!("   Trace: {:?}", resp.trace);
    }
}