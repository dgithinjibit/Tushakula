//! Router assembly: health, TwiML webhooks, and the WebSocket endpoint.

use axum::{
    extract::State,
    http::header,
    response::IntoResponse,
    routing::{get, post},
    Router,
};

use crate::twiml::{handoff_twiml, voice_twiml, VoiceTwiMLOpts};
use crate::AppState;

pub fn build_router(state: AppState) -> Router {
    Router::new()
        .route("/health", get(health))
        .route("/voice", get(voice))
        .route("/handoff", post(handoff))
        .route("/ws", get(crate::ws::ws_handler))
        .with_state(state)
}

async fn health() -> &'static str {
    "ok"
}

async fn voice(State(state): State<AppState>) -> impl IntoResponse {
    let xml = voice_twiml(&VoiceTwiMLOpts {
        ws_url: state.config.public_ws_url().to_string(),
        welcome_greeting: state.config.welcome_greeting.clone(),
        handoff_path: "/handoff".into(),
    });
    (
        [(header::CONTENT_TYPE, "application/xml")],
        xml,
    )
}

async fn handoff(State(state): State<AppState>) -> impl IntoResponse {
    let xml = handoff_twiml(&state.config.handoff_number);
    ([(header::CONTENT_TYPE, "application/xml")], xml)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::AppConfig;
    use axum::body::Body;
    use axum::http::Request;
    use tower::ServiceExt;

    fn test_state() -> AppState {
        AppState::new(AppConfig {
            bind_addr: "127.0.0.1:0".into(),
            brain_url: "http://127.0.0.1:8080".into(),
            public_ws_url: "wss://test.example.com/ws".into(),
            twilio_auth_token: None,
            skip_signature: true,
            welcome_greeting: "Karibu Tushakula!".into(),
            handoff_number: "+254700000000".into(),
            asr_hints: "refund".into(),
        })
    }

    #[tokio::test]
    async fn health_returns_ok() {
        let app = build_router(test_state());
        let res = app
            .oneshot(Request::builder().uri("/health").body(Body::empty()).unwrap())
            .await
            .unwrap();
        assert_eq!(res.status(), 200);
        let body = axum::body::to_bytes(res.into_body(), usize::MAX).await.unwrap();
        assert_eq!(&body[..], b"ok");
    }

    #[tokio::test]
    async fn voice_returns_twiml_xml() {
        let app = build_router(test_state());
        let res = app
            .oneshot(Request::builder().uri("/voice").body(Body::empty()).unwrap())
            .await
            .unwrap();
        assert_eq!(res.status(), 200);
        assert_eq!(
            res.headers().get(header::CONTENT_TYPE).unwrap(),
            "application/xml"
        );
        let body = axum::body::to_bytes(res.into_body(), usize::MAX).await.unwrap();
        let xml = String::from_utf8(body.to_vec()).unwrap();
        assert!(xml.contains("ConversationRelay"));
        assert!(xml.contains("wss://test.example.com/ws"));
        assert!(xml.contains("Karibu Tushakula!"));
    }

    #[tokio::test]
    async fn handoff_returns_dial_twiml() {
        let app = build_router(test_state());
        let res = app
            .oneshot(
                Request::builder()
                    .method("POST")
                    .uri("/handoff")
                    .body(Body::empty())
                    .unwrap(),
            )
            .await
            .unwrap();
        assert_eq!(res.status(), 200);
        let body = axum::body::to_bytes(res.into_body(), usize::MAX).await.unwrap();
        let xml = String::from_utf8(body.to_vec()).unwrap();
        assert!(xml.contains("<Dial>+254700000000</Dial>"));
    }
}