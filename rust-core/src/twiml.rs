//! TwiML rendering for the voice webhook and handoff action.

use serde::Serialize;

#[derive(Debug, Serialize)]
pub struct VoiceTwiMLOpts {
    pub ws_url: String,
    pub welcome_greeting: String,
    pub handoff_path: String,
}

/// Primary TwiML: `<Connect><ConversationRelay .../></Connect>`.
pub fn voice_twiml(opts: &VoiceTwiMLOpts) -> String {
    format!(
        r#"<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Connect action="{handoff}">
    <ConversationRelay
      url="{ws}"
      welcomeGreeting="{greeting}"
      transcriptionProvider="Deepgram"
      speechModel="nova-3-general"
      ttsProvider="ElevenLabs"
      interruptible="speech"
      dtmfDetection="true"
      turnDetection="true"
    />
  </Connect>
</Response>"#,
        handoff = opts.handoff_path,
        ws = opts.ws_url,
        greeting = escape_xml(&opts.welcome_greeting),
    )
}

/// Handoff TwiML: warm transfer to a human after the agent sends `end`.
pub fn handoff_twiml(number: &str) -> String {
    if number.trim().is_empty() {
        return r#"<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Say>I could not reach a teammate right now. Please try again shortly.</Say>
</Response>"#
            .to_string();
    }
    format!(
        r#"<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Say>Connecting you to a teammate now.</Say>
  <Dial>{number}</Dial>
</Response>"#,
        number = escape_xml(number)
    )
}

fn escape_xml(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn voice_twiml_contains_relay_config() {
        let xml = voice_twiml(&VoiceTwiMLOpts {
            ws_url: "wss://demo.example.com/ws".into(),
            welcome_greeting: "Hi, this is Tushakula.".into(),
            handoff_path: "/handoff".into(),
        });
        assert!(xml.contains("<ConversationRelay"));
        assert!(xml.contains(r#"url="wss://demo.example.com/ws""#));
        assert!(xml.contains(r#"action="/handoff""#));
        assert!(xml.contains("welcomeGreeting=\"Hi, this is Tushakula.\""));
        assert!(xml.contains(r#"interruptible="speech""#));
        assert!(xml.contains(r#"turnDetection="true""#));
    }

    #[test]
    fn voice_twiml_escapes_greeting() {
        let xml = voice_twiml(&VoiceTwiMLOpts {
            ws_url: "wss://x/ws".into(),
            welcome_greeting: "Tom & Jerry <show>".into(),
            handoff_path: "/handoff".into(),
        });
        assert!(xml.contains("Tom &amp; Jerry &lt;show&gt;"));
        assert!(!xml.contains("<show>"));
    }

    #[test]
    fn handoff_twiml_dials_number() {
        let xml = handoff_twiml("+254700111222");
        assert!(xml.contains("<Dial>+254700111222</Dial>"));
        assert!(xml.contains("Connecting you to a teammate now."));
    }

    #[test]
    fn handoff_twiml_graceful_without_number() {
        let xml = handoff_twiml("");
        assert!(xml.contains("could not reach a teammate"));
        assert!(!xml.contains("<Dial>"));
    }
}