# Architecture

## Overview

Tushakula splits responsibilities across three layers:

- **Rust core** — real-time voice loop (WebSocket, interrupts, token streaming) and MeTTa FFI bridge
- **Python brain** — triage LLM, policy orchestrator, tool layer, helpdesk sync, escalation manager
- **MeTTa knowledge** — version-controlled policy rules

## System diagram

~~~mermaid
flowchart TB
    subgraph Twilio["Twilio Cloud"]
        CR[ConversationRelay<br/>STT/TTS/Turn Detection]
        SMS[Twilio Messaging]
        Dial["&lt;Dial&gt; Human Handoff"]
    end

    subgraph Tushakula["Tushakula Voice Agent"]
        direction TB
        subgraph RustCore["Rust Core (tokio + axum)"]
            WS[WebSocket Handler]
            TM[Turn Manager]
            ME[MeTTa FFI Bridge]
        end
        subgraph PythonBrain["Python Brain (asyncio)"]
            TR[Triage Agent]
            PO[Policy Orchestrator]
            TL[Tool Layer]
            HS[Helpdesk Sync]
            ES[Escalation Manager]
        end
    end

    subgraph External["External Services"]
        STRIPE[Stripe]
        ZENDESK[Zendesk]
        LINEAR[Linear]
        LLM[LLM Provider]
    end

    Caller((Caller)) -->|PSTN| CR
    CR <-->|WSS| WS
    WS --> TM --> TR --> PO
    PO --> ME --> PO
    PO --> TL --> STRIPE
    PO --> TL --> ZENDESK
    PO --> TL --> LINEAR
    TL --> HS --> ZENDESK
    ES -->|handoffData| Dial
    HS -->|SMS| SMS
    TR -.-> LLM
    PO -.-> LLM
~~~

## Data flow for a refund request

1. Caller speaks → Twilio STT → `prompt` frame (last=true)
2. Rust WS handler forwards transcript to Python triage
3. Triage LLM returns `ActionProposal { type: "refund", order_id: "o-123" }`
4. Policy orchestrator asserts facts into MeTTa, runs `!(refund-allowed o-123)`
5. MeTTa returns verdict + trace (which facts matched/failed)
6. If approved: tool layer calls Stripe (idempotent), helpdesk sync writes ticket + internal note with trace
7. If denied: escalation manager speaks the trace, offers alternatives
8. If caller says "human": escalation manager sends `end` + `handoffData`, Twilio dials human

## Why Rust for the voice loop?

- No Python GIL contention during interrupts or token streaming
- Sub-millisecond frame handling
- Direct FFI to Hyperon's C++ core (no Python interpreter lock during policy eval)

## Why Python for everything else?

- Stripe/Zendesk/Linear SDKs are Python-first
- LLM provider libraries (OpenAI, Anthropic) are Python-first
- uAgents/Fetch.ai ecosystem is Python
- Business logic changes fast; Python iterates faster than Rust here
