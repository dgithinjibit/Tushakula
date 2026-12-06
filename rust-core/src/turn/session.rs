//! Per-call session state.
//!
//! Tracks everything about a single phone call: identity, transcript
//! history, DTMF input, and turn count. Provides immutable snapshots
//! that get handed to turn tasks.

use crate::ws::frames::SetupFrame;

// ---------------------------------------------------------------------------
// CallSession
// ---------------------------------------------------------------------------

#[derive(Debug, Clone)]
pub struct CallSession {
    /// Unique session ID assigned by Twilio on WebSocket connect.
    pub session_id: String,
    /// Twilio Call SID.
    pub call_sid: String,
    /// Caller's phone number.
    pub from: String,
    /// Destination (our Twilio number).
    pub to: String,
    /// How many completed turns so far.
    pub turn_count: usize,
    /// Full transcript history, one entry per completed turn.
    pub transcripts: Vec<String>,
    /// DTMF digits pressed during the call.
    pub dtmf: Vec<String>,
}

impl CallSession {
    pub fn new() -> Self {
        Self {
            session_id: uuid::Uuid::new_v4().to_string(),
            call_sid: String::new(),
            from: String::new(),
            to: String::new(),
            turn_count: 0,
            transcripts: Vec::new(),
            dtmf: Vec::new(),
        }
    }

    /// Populate identity fields from Twilio's setup frame.
    pub fn apply_setup(&mut self, setup: SetupFrame) {
        self.session_id = setup.session_id;
        self.call_sid = setup.call_sid;
        self.from = setup.from;
        self.to = setup.to;
    }

    /// Record a completed caller turn.
    pub fn record_turn(&mut self, transcript: &str) {
        self.turn_count += 1;
        self.transcripts.push(transcript.to_string());
    }

    /// Record a DTMF digit.
    pub fn record_dtmf(&mut self, digit: &str) {
        self.dtmf.push(digit.to_string());
    }

    /// Record the agent's reply (for future transcript logging).
    pub fn record_reply(&mut self, _reply: &str) {
        // Phase 2+: store agent replies alongside transcripts.
    }

    /// Build an immutable snapshot for the current turn.
    pub fn snapshot(&self) -> SessionSnapshot {
        SessionSnapshot {
            call_sid: self.call_sid.clone(),
            from_number: self.from.clone(),
            transcript: self.transcripts.last().cloned().unwrap_or_default(),
            lang: None,
            turn_index: self.turn_count,
        }
    }
}

impl Default for CallSession {
    fn default() -> Self {
        Self::new()
    }
}

// ---------------------------------------------------------------------------
// SessionSnapshot
// ---------------------------------------------------------------------------

/// Immutable copy of session state for one turn.
/// Serialized to JSON and sent to the Python brain.
#[derive(Debug, Clone, serde::Serialize, serde::Deserialize)]
pub struct SessionSnapshot {
    pub call_sid: String,
    pub from_number: String,
    pub transcript: String,
    pub lang: Option<String>,
    pub turn_index: usize,
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ws::frames::SetupFrame;
    use std::collections::BTreeMap;

    fn make_setup() -> SetupFrame {
        SetupFrame {
            session_id: "VXtest".to_string(),
            call_sid: "CAtest".to_string(),
            from: "+254700111222".to_string(),
            to: "+15550001111".to_string(),
            call_status: "in-progress".to_string(),
            custom_parameters: BTreeMap::new(),
        }
    }

    #[test]
    fn test_new_session_defaults() {
        let s = CallSession::new();
        assert!(!s.session_id.is_empty());
        assert_eq!(s.turn_count, 0);
        assert!(s.transcripts.is_empty());
        assert!(s.dtmf.is_empty());
    }

    #[test]
    fn test_apply_setup() {
        let mut s = CallSession::new();
        s.apply_setup(make_setup());
        assert_eq!(s.session_id, "VXtest");
        assert_eq!(s.call_sid, "CAtest");
        assert_eq!(s.from, "+254700111222");
    }

    #[test]
    fn test_record_turn_increments_count() {
        let mut s = CallSession::new();
        s.record_turn("first");
        s.record_turn("second");
        s.record_turn("third");
        assert_eq!(s.turn_count, 3);
        assert_eq!(s.transcripts.len(), 3);
        assert_eq!(s.transcripts[2], "third");
    }

    #[test]
    fn test_record_dtmf() {
        let mut s = CallSession::new();
        s.record_dtmf("4");
        s.record_dtmf("2");
        assert_eq!(s.dtmf, vec!["4", "2"]);
    }

    #[test]
    fn test_snapshot_carries_latest_turn() {
        let mut s = CallSession::new();
        s.apply_setup(make_setup());
        s.record_turn("refund please");
        let snap = s.snapshot();
        assert_eq!(snap.transcript, "refund please");
        assert_eq!(snap.turn_index, 1);
        assert_eq!(snap.from_number, "+254700111222");
        assert_eq!(snap.call_sid, "CAtest");
    }

    #[test]
    fn test_snapshot_empty_session() {
        let s = CallSession::new();
        let snap = s.snapshot();
        assert_eq!(snap.transcript, "");
        assert_eq!(snap.turn_index, 0);
    }

    #[test]
    fn test_snapshot_serializes_to_brain_contract() {
        let snap = SessionSnapshot {
            call_sid: "CA1".to_string(),
            from_number: "+1".to_string(),
            transcript: "hi".to_string(),
            lang: None,
            turn_index: 1,
        };
        let json = serde_json::to_value(&snap).unwrap();
        // Must match python-brain TurnRequest field names exactly.
        assert_eq!(json["call_sid"], "CA1");
        assert_eq!(json["from_number"], "+1");
        assert_eq!(json["transcript"], "hi");
        assert_eq!(json["turn_index"], 1);
        assert!(json.get("lang").is_some());
    }

    #[test]
    fn test_snapshot_roundtrip() {
        let snap = SessionSnapshot {
            call_sid: "CA99".to_string(),
            from_number: "+254".to_string(),
            transcript: "test".to_string(),
            lang: Some("sw-KE".to_string()),
            turn_index: 5,
        };
        let json = serde_json::to_string(&snap).unwrap();
        let back: SessionSnapshot = serde_json::from_str(&json).unwrap();
        assert_eq!(back.call_sid, snap.call_sid);
        assert_eq!(back.transcript, snap.transcript);
        assert_eq!(back.lang, snap.lang);
    }
}