//! Twilio Conversation Relay WebSocket frame types.
//!
//! Inbound frames (Twilio → us):
//!   - setup, prompt, interrupt, dtmf, error, info
//!
//! Outbound frames (us → Twilio):
//!   - text, end, hints
//!
//! Wire format uses camelCase per Twilio's protocol.

use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

// ============================================================================
// INCOMING FRAMES (Twilio → Us)
// ============================================================================

/// All frames Twilio can send us over the WebSocket.
#[derive(Debug, Clone, Deserialize)]
#[serde(tag = "type", rename_all = "camelCase")]
pub enum Incoming {
    /// Sent immediately after WebSocket connection is established.
    Setup(SetupFrame),
    /// Sent when the caller speaks. `last: true` means the turn is complete.
    Prompt(PromptFrame),
    /// Sent when the caller interrupts our speech.
    Interrupt(InterruptFrame),
    /// Sent when the caller presses a DTMF key (if enabled).
    Dtmf(DtmfFrame),
    /// Sent when Twilio encounters an error during the session.
    Error(ErrorFrame),
    /// Sent for configuration updates and other informational messages.
    Info(InfoFrame),
}

/// Initial call setup frame from Twilio.
#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SetupFrame {
    /// Unique session identifier for this WebSocket connection.
    pub session_id: String,
    /// Twilio Call SID for the underlying phone call.
    #[serde(default)]
    pub call_sid: String,
    /// Caller's phone number (e.g., "+254700111222").
    #[serde(default)]
    pub from: String,
    /// Destination phone number (our Twilio number).
    #[serde(default)]
    pub to: String,
    /// Current call status (e.g., "in-progress", "ringing").
    #[serde(default)]
    pub call_status: String,
    /// Custom parameters passed via TwiML <Parameter> elements.
    #[serde(default)]
    pub custom_parameters: BTreeMap<String, String>,
}

/// Speech transcription frame from Twilio.
#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PromptFrame {
    /// The transcribed speech from the caller.
    #[serde(default)]
    pub voice_prompt: String,
    /// Detected or configured language (BCP-47 tag, e.g., "en-US").
    #[serde(default)]
    pub lang: Option<String>,
    /// True when the caller has finished speaking (turn is complete).
    #[serde(default)]
    pub last: bool,
    /// Optional turn state: "start", "interim", or "end".
    #[serde(default)]
    pub turn_state: Option<String>,
}

/// Caller interrupted our speech.
#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct InterruptFrame {
    /// What we were saying when interrupted.
    #[serde(default)]
    pub utterance_until_interrupt: String,
    /// How long we had been speaking before interruption (milliseconds).
    #[serde(default)]
    pub duration_until_interrupt_ms: Option<u64>,
}

/// DTMF (keypad) input from the caller.
#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DtmfFrame {
    /// The digit pressed: "0"-"9", "*", or "#".
    pub digit: String,
}

/// Error message from Twilio.
#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ErrorFrame {
    /// Human-readable error description.
    #[serde(default)]
    pub description: String,
}

/// Informational message (e.g., config updates).
#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct InfoFrame {
    /// Event name (e.g., "configUpdated").
    #[serde(default)]
    pub name: String,
    /// Event payload.
    #[serde(default)]
    pub value: serde_json::Value,
}

// ============================================================================
// OUTGOING FRAMES (Us → Twilio)
// ============================================================================

/// All frames we can send back to Twilio over the WebSocket.
#[derive(Debug, Clone, Serialize)]
#[serde(tag = "type", rename_all = "camelCase")]
pub enum Outgoing {
    /// A chunk of text for Twilio to speak via TTS.
    Text(TextFrame),
    /// End the WebSocket session and return control to TwiML.
    End(EndFrame),
    /// Update ASR hints for better speech recognition.
    Hints(HintsFrame),
}

/// Text-to-speech frame. Stream these for low-latency speech.
#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TextFrame {
    /// The text to speak. Keep chunks short (~120 chars) for low latency.
    pub token: String,
    /// True if this is the final chunk in the current utterance.
    pub last: bool,
    /// True if the caller can interrupt this speech (barge-in).
    pub interruptible: bool,
}

impl TextFrame {
    /// Create a new text frame.
    pub fn new(token: impl Into<String>, last: bool) -> Self {
        Self {
            token: token.into(),
            last,
            interruptible: true,
        }
    }

    /// Create a text frame (alias for `new` — used in chunking logic).
    pub fn chunk(token: impl Into<String>, last: bool) -> Self {
        Self::new(token, last)
    }
}

/// End the WebSocket session and hand off to TwiML action callback.
#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct EndFrame {
    /// JSON-encoded data passed to the TwiML <Connect action> callback.
    /// Use this to signal why the agent ended (e.g., escalation request).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub handoff_data: Option<String>,
}

/// Update speech recognition hints for the current language.
#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct HintsFrame {
    /// Comma-separated list of words/phrases to boost in ASR.
    pub hints: String,
}

// ============================================================================
// PARSING
// ============================================================================

/// Parse a raw WebSocket text message into an Incoming frame.
///
/// Returns `Err` if the JSON is malformed or has an unknown `type`.
pub fn parse_incoming(raw: &str) -> Result<Incoming, serde_json::Error> {
    serde_json::from_str(raw)
}

// ============================================================================
// TESTS
// ============================================================================

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_parse_setup_frame() {
        let raw = r#"{
            "type": "setup",
            "sessionId": "VXabc123",
            "callSid": "CAdef456",
            "from": "+254700111222",
            "to": "+15551234567",
            "callStatus": "in-progress",
            "customParameters": {"key1": "value1"}
        }"#;
        let parsed = parse_incoming(raw).unwrap();
        match parsed {
            Incoming::Setup(s) => {
                assert_eq!(s.session_id, "VXabc123");
                assert_eq!(s.call_sid, "CAdef456");
                assert_eq!(s.from, "+254700111222");
                assert_eq!(s.custom_parameters.get("key1").unwrap(), "value1");
            }
            _ => panic!("Expected Setup frame"),
        }
    }

    #[test]
    fn test_parse_prompt_frame() {
        let raw = r#"{
            "type": "prompt",
            "voicePrompt": "Hello, can you help me?",
            "lang": "en-US",
            "last": true,
            "turnState": "end"
        }"#;
        let parsed = parse_incoming(raw).unwrap();
        match parsed {
            Incoming::Prompt(p) => {
                assert_eq!(p.voice_prompt, "Hello, can you help me?");
                assert_eq!(p.lang.as_deref(), Some("en-US"));
                assert!(p.last);
                assert_eq!(p.turn_state.as_deref(), Some("end"));
            }
            _ => panic!("Expected Prompt frame"),
        }
    }

    #[test]
    fn test_parse_interrupt_frame() {
        let raw = r#"{
            "type": "interrupt",
            "utteranceUntilInterrupt": "I was saying...",
            "durationUntilInterruptMs": 1234
        }"#;
        let parsed = parse_incoming(raw).unwrap();
        match parsed {
            Incoming::Interrupt(i) => {
                assert_eq!(i.utterance_until_interrupt, "I was saying...");
                assert_eq!(i.duration_until_interrupt_ms, Some(1234));
            }
            _ => panic!("Expected Interrupt frame"),
        }
    }

    #[test]
    fn test_parse_dtmf_frame() {
        let raw = r#"{"type": "dtmf", "digit": "5"}"#;
        let parsed = parse_incoming(raw).unwrap();
        match parsed {
            Incoming::Dtmf(d) => assert_eq!(d.digit, "5"),
            _ => panic!("Expected Dtmf frame"),
        }
    }

    #[test]
    fn test_parse_error_frame() {
        let raw = r#"{"type": "error", "description": "Something went wrong"}"#;
        let parsed = parse_incoming(raw).unwrap();
        match parsed {
            Incoming::Error(e) => assert_eq!(e.description, "Something went wrong"),
            _ => panic!("Expected Error frame"),
        }
    }

    #[test]
    fn test_parse_info_frame() {
        let raw = r#"{"type": "info", "name": "configUpdated", "value": {"foo": "bar"}}"#;
        let parsed = parse_incoming(raw).unwrap();
        match parsed {
            Incoming::Info(i) => {
                assert_eq!(i.name, "configUpdated");
                assert_eq!(i.value["foo"], "bar");
            }
            _ => panic!("Expected Info frame"),
        }
    }

    #[test]
    fn test_text_frame_serialization() {
        let frame = Outgoing::Text(TextFrame::new("Hello world", true));
        let json = serde_json::to_string(&frame).unwrap();
        assert!(json.contains(r#""type":"text""#));
        assert!(json.contains(r#""token":"Hello world""#));
        assert!(json.contains(r#""last":true"#));
        assert!(json.contains(r#""interruptible":true"#));
    }

    #[test]
    fn test_text_frame_chunk_alias() {
        let frame1 = TextFrame::new("test", false);
        let frame2 = TextFrame::chunk("test", false);
        assert_eq!(frame1.token, frame2.token);
        assert_eq!(frame1.last, frame2.last);
    }

    #[test]
    fn test_end_frame_serialization() {
        let frame = Outgoing::End(EndFrame {
            handoff_data: Some(r#"{"reason":"escalation"}"#.to_string()),
        });
        let json = serde_json::to_string(&frame).unwrap();
        assert!(json.contains(r#""type":"end""#));
        assert!(json.contains(r#""handoffData":""#));
    }

    #[test]
    fn test_end_frame_no_handoff_data() {
        let frame = Outgoing::End(EndFrame { handoff_data: None });
        let json = serde_json::to_string(&frame).unwrap();
        assert!(json.contains(r#""type":"end""#));
        assert!(!json.contains("handoffData"));
    }

    #[test]
    fn test_hints_frame_serialization() {
        let frame = Outgoing::Hints(HintsFrame {
            hints: "refund,order,account".to_string(),
        });
        let json = serde_json::to_string(&frame).unwrap();
        assert!(json.contains(r#""type":"hints""#));
        assert!(json.contains(r#""hints":"refund,order,account""#));
    }

    #[test]
    fn test_parse_malformed_json() {
        let raw = r#"not valid json"#;
        assert!(parse_incoming(raw).is_err());
    }

    #[test]
    fn test_parse_unknown_type() {
        let raw = r#"{"type": "unknown_type", "foo": "bar"}"#;
        assert!(parse_incoming(raw).is_err());
    }

    #[test]
    fn test_prompt_frame_optional_fields() {
        let raw = r#"{"type": "prompt", "voicePrompt": "hi", "last": false}"#;
        let parsed = parse_incoming(raw).unwrap();
        match parsed {
            Incoming::Prompt(p) => {
                assert_eq!(p.voice_prompt, "hi");
                assert!(!p.last);
                assert_eq!(p.lang, None);
                assert_eq!(p.turn_state, None);
            }
            _ => panic!("Expected Prompt frame"),
        }
    }

    #[test]
    fn test_setup_frame_minimal() {
        let raw = r#"{"type": "setup", "sessionId": "VX123"}"#;
        let parsed = parse_incoming(raw).unwrap();
        match parsed {
            Incoming::Setup(s) => {
                assert_eq!(s.session_id, "VX123");
                assert_eq!(s.call_sid, "");
                assert_eq!(s.from, "");
                assert!(s.custom_parameters.is_empty());
            }
            _ => panic!("Expected Setup frame"),
        }
    }
}