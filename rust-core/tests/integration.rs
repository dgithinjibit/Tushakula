use futures::{SinkExt, StreamExt};
use serde_json::{json, Value};
use tokio_tungstenite::tungstenite::Message;
use rust_core::app::build_router;
use rust_core::config::AppConfig;
use rust_core::AppState;

async fn start_mock_brain(reply: &'static str, delay_ms: u64) -> String {
    use axum::{extract::Query, routing::post, Json, Router};
    use serde::Deserialize;

    #[derive(Deserialize)]
    struct Q {
        #[serde(default)]
        delay_ms: u64,
    }

    let app = Router::new()
        .route(
            "/api/turn",
            post(move |Query(q): Query<Q>, Json(body): Json<Value>| {
                let reply = reply.to_string();
                async move {
                    let d = q.delay_ms.max(delay_ms);
                    if d > 0 {
                        tokio::time::sleep(std::time::Duration::from_millis(d)).await;
                    }
                    let transcript = body["transcript"].as_str().unwrap_or("").to_string();
                    Json(json!({
                        "reply": format!("{reply} | heard: {transcript}"),
                        "action": "reply",
                        "confidence": 0.9,
                        "trace": ["mock-trace-entry"]
                    }))
                }
            }),
        )
        .route("/api/health", axum::routing::get(|| async { "ok" }));

    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    format!("http://{addr}")
}

async fn start_core(brain_url: String) -> String {
    let config = AppConfig {
        bind_addr: "127.0.0.1:0".into(),
        brain_url,
        public_ws_url: "wss://test.local/ws".into(),
        twilio_auth_token: None,
        skip_signature: true,
        welcome_greeting: "test".into(),
        handoff_number: String::new(),
        asr_hints: "refund".into(),
    };
    let app = build_router(AppState::new(config));
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    format!("ws://{addr}/ws")
}

async fn connect(ws_url: &str) -> tokio_tungstenite::WebSocketStream<
    tokio_tungstenite::MaybeTlsStream<tokio::net::TcpStream>,
> {
    let url: tokio_tungstenite::tungstenite::http::Uri = ws_url.parse().unwrap();
    let (sock, _) = tokio_tungstenite::connect_async(url).await.unwrap();
    sock
}

async fn collect_reply(
    sock: &mut tokio_tungstenite::WebSocketStream<
        tokio_tungstenite::MaybeTlsStream<tokio::net::TcpStream>,
    >,
) -> Vec<Value> {
    let mut frames = Vec::new();
    let deadline = tokio::time::Instant::now() + std::time::Duration::from_secs(5);
    loop {
        let next = tokio::time::timeout_at(deadline, sock.next()).await;
        let Ok(Some(Ok(Message::Text(raw)))) = next else { break };
        let v: Value = serde_json::from_str(&raw).unwrap();
        if v["type"] == "text" {
            let is_last = v["last"].as_bool().unwrap_or(false);
            frames.push(v);
            if is_last {
                break;
            }
        }
    }
    frames
}

#[tokio::test]
async fn full_happy_path_call() {
    let brain_url = start_mock_brain("Refund approved", 0).await;
    let ws_url = start_core(brain_url).await;
    let mut sock = connect(&ws_url).await;

    sock.send(Message::Text(json!({
        "type": "setup",
        "sessionId": "VXTEST",
        "callSid": "CATEST",
        "from": "+254700111222",
        "to": "+15550001111",
        "callStatus": "in-progress",
        "customParameters": {}
    }).to_string()))
    .await
    .unwrap();

    let hints = tokio::time::timeout(std::time::Duration::from_secs(2), sock.next())
        .await
        .unwrap()
        .unwrap()
        .unwrap();
    let hints_v: Value = serde_json::from_str(&hints.into_text().unwrap()).unwrap();
    assert_eq!(hints_v["type"], "hints");
    assert!(hints_v["hints"].as_str().unwrap().contains("refund"));

    sock.send(Message::Text(json!({
        "type": "prompt",
        "voicePrompt": "I want a refund",
        "lang": "en-US",
        "last": true
    }).to_string()))
    .await
    .unwrap();

    let frames = collect_reply(&mut sock).await;
    assert!(!frames.is_empty(), "agent must speak");
    assert_eq!(frames.iter().filter(|f| f["last"] == json!(true)).count(), 1);

    let spoken: String = frames
        .iter()
        .map(|f| f["token"].as_str().unwrap_or("").to_string())
        .collect::<Vec<_>>()
        .join(" ");
    assert!(spoken.contains("Refund approved"), "spoken was: {spoken}");
    assert!(spoken.contains("heard: I want a refund"), "contract echo; spoken was: {spoken}");
}

#[tokio::test]
async fn interrupt_cancels_inflight_turn() {
    let brain_url = start_mock_brain("Too slow", 800).await;
    let ws_url = start_core(brain_url).await;
    let mut sock = connect(&ws_url).await;

    sock.send(Message::Text(json!({"type":"setup","sessionId":"V","callSid":"C","from":"+1","to":"+2","callStatus":"in-progress","customParameters":{}}).to_string())).await.unwrap();
    let _ = tokio::time::timeout(std::time::Duration::from_secs(2), sock.next()).await;

    sock.send(Message::Text(json!({"type":"prompt","voicePrompt":"hello","last":true}).to_string())).await.unwrap();
    sock.send(Message::Text(json!({"type":"interrupt","utteranceUntilInterrupt":"","durationUntilInterruptMs":10}).to_string())).await.unwrap();

    let quiet = tokio::time::timeout(std::time::Duration::from_millis(500), async {
        while let Some(Ok(msg)) = sock.next().await {
            if let Message::Text(raw) = msg {
                let v: Value = serde_json::from_str(&raw).unwrap();
                if v["type"] == "text" {
                    return v;
                }
            }
        }
        Value::Null
    })
    .await;
    assert!(quiet.is_err(), "interrupted turn must not speak");
}

#[tokio::test]
async fn unknown_frames_do_not_kill_the_call() {
    let brain_url = start_mock_brain("still alive", 0).await;
    let ws_url = start_core(brain_url).await;
    let mut sock = connect(&ws_url).await;

    sock.send(Message::Text(r#"{"type":"quantum-flux","weird":true}"#.to_string()))
        .await
        .unwrap();
    sock.send(Message::Text("this is not json".to_string()))
        .await
        .unwrap();
    sock.send(Message::Text(json!({"type":"setup","sessionId":"V","callSid":"C","from":"+1","to":"+2","callStatus":"in-progress","customParameters":{}}).to_string())).await.unwrap();
    let _ = tokio::time::timeout(std::time::Duration::from_secs(2), sock.next()).await;

    sock.send(Message::Text(json!({"type":"prompt","voicePrompt":"ping","last":true}).to_string())).await.unwrap();
    let frames = collect_reply(&mut sock).await;
    assert!(!frames.is_empty(), "call survives garbage frames");
}