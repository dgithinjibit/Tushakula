//! The WebSocket socket loop. One task per call.
//!
//! Design:
//!   * A receive loop parses incoming Twilio frames.
//!   * All outbound frames flow through a single mpsc channel to one
//!     writer task — no shared socket ownership, no races.
//!   * Each completed prompt spawns a turn task holding a CancellationToken;
//!     an `interrupt` frame cancels it.

use axum::{
    extract::{
        ws::{Message, WebSocket, WebSocketUpgrade},
        State,
    },
    response::IntoResponse,
};
use futures::{SinkExt, StreamExt};
use std::sync::Arc;
use tokio::sync::mpsc;
use tokio_util::sync::CancellationToken;
use tracing::{error, info, warn};

use crate::turn::controller::TurnController;
use crate::turn::session::CallSession;
use crate::ws::chunker::chunk_text;
use crate::ws::frames::{parse_incoming, Incoming, Outgoing, TextFrame};
use crate::AppState;

// ---------------------------------------------------------------------------
// Axum upgrade handler
// ---------------------------------------------------------------------------

/// Axum handler for `/ws`. Upgrades HTTP → WebSocket.
pub async fn ws_handler(
    ws: WebSocketUpgrade,
    State(state): State<AppState>,
) -> impl IntoResponse {
    ws.on_upgrade(move |socket| handle_socket(socket, state))
}

// ---------------------------------------------------------------------------
// Socket loop
// ---------------------------------------------------------------------------

async fn handle_socket(socket: WebSocket, state: AppState) {
    let (mut sink, mut stream) = socket.split();

    // Single-writer pattern: everything to Twilio goes through this channel.
    let (out_tx, mut out_rx) = mpsc::channel::<Message>(64);

    let writer = tokio::spawn(async move {
        while let Some(msg) = out_rx.recv().await {
            if let Err(e) = sink.send(msg).await {
                error!("WS send failed: {e}");
                break;
            }
        }
    });

    let mut session = CallSession::new();
    let controller = TurnController::new();

    while let Some(Ok(msg)) = stream.next().await {
        let Message::Text(raw) = msg else { continue };

        match parse_incoming(&raw) {
            // ---- SETUP ------------------------------------------------
            Ok(Incoming::Setup(setup)) => {
                session.apply_setup(setup);
                info!(call = %session.call_sid, from = %session.from, "call connected");

                // Push ASR hints for domain vocabulary.
                let hints = Outgoing::Hints(crate::ws::frames::HintsFrame {
                    hints: "refund, order, account, banned, appeal, help, human, agent"
                        .to_string(),
                });
                let json = serde_json::to_string(&hints).unwrap();
                let _ = out_tx.send(Message::Text(json)).await;
            }

            // ---- PROMPT -----------------------------------------------
            Ok(Incoming::Prompt(prompt)) => {
                if prompt.last {
                    session.record_turn(&prompt.voice_prompt);
                    info!(
                        turn = session.turn_count,
                        text = %prompt.voice_prompt,
                        "turn complete"
                    );

                    let cancel = controller.start_turn();
                    let brain = state.brain.clone();
                    let out = out_tx.clone();
                    let snapshot = session.snapshot();

                    tokio::spawn(async move {
                        run_turn(brain, out, cancel, snapshot).await;
                    });
                }
                // Partial prompts (last=false) are ignored in Phase 1.
            }

            // ---- INTERRUPT --------------------------------------------
            Ok(Incoming::Interrupt(int)) => {
                info!(
                    after = %int.utterance_until_interrupt,
                    "caller interrupted"
                );
                controller.cancel_active();
            }

            // ---- DTMF -------------------------------------------------
            Ok(Incoming::Dtmf(d)) => {
                info!(digit = %d.digit, "DTMF received");
                session.record_dtmf(&d.digit);
            }

            // ---- ERROR ------------------------------------------------
            Ok(Incoming::Error(e)) => {
                error!("Twilio error: {}", e.description);
            }

            // ---- INFO (config updates, etc.) --------------------------
            Ok(Incoming::Info(_)) => {
                // Ignored in Phase 1.
            }

            // ---- UNPARSEABLE ------------------------------------------
            Err(e) => {
                warn!("unparseable frame ignored: {e}");
            }
        }
    }

    controller.cancel_active();
    drop(out_tx);
    let _ = writer.await;
    info!(call = %session.call_sid, "call ended");
}

// ---------------------------------------------------------------------------
// Turn execution
// ---------------------------------------------------------------------------

/// One caller turn: ask the brain, stream reply tokens, honor cancellation.
async fn run_turn(
    brain: crate::brain::BrainClient,
    out: mpsc::Sender<Message>,
    cancel: CancellationToken,
    snapshot: crate::turn::session::SessionSnapshot,
) {
    let reply = tokio::select! {
        _ = cancel.cancelled() => {
            info!("turn cancelled before brain replied");
            return;
        }
        res = brain.turn(&snapshot) => match res {
            Ok(r) => r,
            Err(e) => {
                error!("brain call failed: {e}");
                let _ = speak(&out, "Sorry, I hit a problem. Please try again.", &cancel).await;
                return;
            }
        },
    };

    if cancel.is_cancelled() {
        return;
    }

    // Phase 4 hook: brain can request escalation.
    if reply.action == "escalate" {
        info!("brain requested escalation");
        let _ = speak(&out, &reply.reply, &cancel).await;

        if !cancel.is_cancelled() {
            let end = Outgoing::End(crate::ws::frames::EndFrame {
                handoff_data: Some(r#"{"reasonCode":"live-agent-handoff"}"#.to_string()),
            });
            let json = serde_json::to_string(&end).unwrap();
            let _ = out.send(Message::Text(json)).await;
        }
        return;
    }

    let _ = speak(&out, &reply.reply, &cancel).await;
}

/// Chunk a reply and stream tokens; aborts cleanly on cancellation.
async fn speak(
    out: &mpsc::Sender<Message>,
    text: &str,
    cancel: &CancellationToken,
) -> Result<(), ()> {
    let chunks = chunk_text(text);
    if chunks.is_empty() {
        return Ok(());
    }

    let n = chunks.len();
    for (i, chunk) in chunks.into_iter().enumerate() {
        if cancel.is_cancelled() {
            info!("speech aborted by interrupt");
            return Err(());
        }

        let frame = Outgoing::Text(TextFrame::chunk(chunk, i == n - 1));
        let json = serde_json::to_string(&frame).unwrap();
        if out.send(Message::Text(json)).await.is_err() {
            return Err(());
        }
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ws::chunker::chunk_text;
    use crate::ws::frames::TextFrame;

    #[test]
    fn test_speak_produces_exactly_one_last_token() {
        let chunks = chunk_text("a b c d e f g h i j k l m n o p q r s t u v w x y z");
        let n = chunks.len();
        let frames: Vec<TextFrame> = chunks
            .into_iter()
            .enumerate()
            .map(|(i, c)| TextFrame::chunk(c, i == n - 1))
            .collect();
        assert_eq!(frames.iter().filter(|f| f.last).count(), 1);
        assert!(frames.last().unwrap().last);
    }

    #[tokio::test]
    async fn test_speak_respects_cancellation() {
        let (tx, mut rx) = mpsc::channel::<Message>(16);
        let cancel = CancellationToken::new();
        cancel.cancel(); // cancel before speaking
        let res = speak(&tx, "hello there friend", &cancel).await;
        assert!(res.is_err(), "cancelled speak must abort");
        drop(tx);
        assert!(rx.recv().await.is_none(), "no frames should be sent");
    }

    #[tokio::test]
    async fn test_speak_streams_all_chunks() {
        let (tx, mut rx) = mpsc::channel::<Message>(64);
        let cancel = CancellationToken::new();

        let text = "Hello world, this is a test of the chunking system.";
        let expected_chunks = chunk_text(text);
        let expected_count = expected_chunks.len();

        speak(&tx, text, &cancel).await.unwrap();
        drop(tx);

        let mut received = 0;
        while rx.recv().await.is_some() {
            received += 1;
        }
        assert_eq!(received, expected_count);
    }
}