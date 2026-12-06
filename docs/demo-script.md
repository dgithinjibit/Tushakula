# Demo Script

## Video structure (target: 2:50)

### 0:00–0:12 — Already mid-call
- Speaker on phone: "…I can refund the $49 to your original card — say yes to confirm."
- Caller: "Yes."
- Agent: "Done — you'll see it in 5–10 days. Texting you the receipt."
- *(No logos, no setup.)*

### 0:12–0:35 — The problem
- One stat, one face: "Automated systems wrongly penalize people. Appeals rarely get human review. Tushakula is the hotline that can prove its decisions."

### 0:35–1:20 — Call #2: out-of-policy
- Caller asks for refund on 21-day-old purchase.
- Agent speaks MeTTa proof: "Denied — purchase was 21 days ago, window is 14."
- Cut to Zendesk internal note showing the trace.

### 1:20–1:55 — Call #3: escalation
- Caller: "I want a human."
- Instant warm transfer with context.
- Show the assigned ticket.

### 1:55–2:35 — Architecture overlay
- Twilio number → Agent Connect/ConversationRelay (STT/TTS/turn-taking) → LLM + MeTTa policy engine → Stripe/Zendesk → SMS + `<Dial>` handoff.

### 2:35–2:50 — CTA
- "Call it yourself: +1-XXX-XXX-XXXX"

## Recording tips

- Record the actual phone audio (screen-record the Twilio call leg or mic the speaker).
- If you enable call recording, announce it in-call per consent norms.
- Cut setup, loading screens, and dead air.
