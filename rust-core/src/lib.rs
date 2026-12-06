//! Tushakula core library.
//!
//! Real-time voice gateway for Twilio Conversation Relay.
//! Rust owns: WebSocket frames, interrupts, token streaming, TwiML.
//! Python owns: triage, policy (MeTTa), tools, helpdesk.

pub mod app;
pub mod brain;
pub mod config;
pub mod twiml;
pub mod turn;
pub mod ws;

use std::sync::Arc;

use crate::app::build_router;
use crate::brain::BrainClient;
use crate::config::AppConfig;

/// Shared application state passed to all handlers.
#[derive(Clone)]
pub struct AppState {
    pub config: Arc<AppConfig>,
    pub brain: BrainClient,
}

impl AppState {
    pub fn new(config: AppConfig) -> Self {
        let brain = BrainClient::new(config.brain_url.clone());
        Self {
            config: Arc::new(config),
            brain,
        }
    }
}

/// Run the server until interrupted. Used by the binary.
pub async fn run(config: AppConfig) -> Result<(), Box<dyn std::error::Error>> {
    let bind = config.bind_addr.clone();
    let state = AppState::new(config);
    let app = build_router(state);

    tracing::info!("🌱 Tushakula core listening on {bind}");
    let listener = tokio::net::TcpListener::bind(&bind).await?;
    axum::serve(listener, app).await?;
    Ok(())
}