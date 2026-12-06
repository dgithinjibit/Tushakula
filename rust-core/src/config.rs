use std::env;

#[derive(Debug, Clone)]
pub struct AppConfig {
    pub bind_addr: String,
    pub brain_url: String,
    pub public_ws_url: String,
    pub twilio_auth_token: Option<String>,
    pub skip_signature: bool,
    pub welcome_greeting: String,
    pub handoff_number: String,
    pub asr_hints: String,
}

impl AppConfig {
    pub fn from_env() -> Self {
        Self {
            bind_addr: env_or("BIND_ADDR", "0.0.0.0:8000"),
            brain_url: env_or("BRAIN_URL", "http://127.0.0.1:8080"),
            public_ws_url: env_or("TWILIO_PUBLIC_WS_URL", "wss://localhost:8000/ws"),
            twilio_auth_token: env::var("TWILIO_AUTH_TOKEN").ok().filter(|s| !s.is_empty()),
            skip_signature: env_or("TWILIO_SKIP_SIGNATURE", "true") == "true",
            welcome_greeting: env_or("WELCOME_GREETING", "Hi, this is Tushakula. How can I help?"),
            handoff_number: env_or("HANDOFF_PHONE_NUMBER", ""),
            asr_hints: env_or("ASR_HINTS", "refund,order,account,banned,appeal,help,human,agent"),
        }
    }

    pub fn signature_required(&self) -> bool {
        self.twilio_auth_token.is_some() && !self.skip_signature
    }

    pub fn auth_token(&self) -> Option<&str> {
        self.twilio_auth_token.as_deref()
    }

    pub fn public_ws_url(&self) -> &str {
        &self.public_ws_url
    }
}

fn env_or(key: &str, default: &str) -> String {
    env::var(key).unwrap_or_else(|_| default.to_string())
}