Tushakula

Voice AI that can prove why it said no — and never leaves you trapped.

License: MITPython 3.12Rust stable

Tushakula (Swahili: "to converse") is a voice AI hotline that helps users appeal automated account penalties. It verifies account status via APIs, evaluates the written policy using an explainable symbolic reasoner (OpenCog MeTTa), speaks the exact reasoning behind every decision, executes real remedies when eligible, and guarantees a warm human handoff when the policy is silent or the user requests it.

The Problem

Automated systems wrongly penalize people every day:

A non-speaking YouTube creator with ALS had his channel demonetized because his assistive AI voice was flagged as "unsatisfying content" (case)

Only ~7.3% of YouTube appeal decisions are reinstated after review (Transparency Report)

64% of customers prefer companies didn't use AI for customer service (Gartner 2024)

More than half of bad IVR experiences never route callers to a live agent (Verint 2024)

Tushakula flips this: every action carries a machine-checkable policy trace, and silence-of-policy forces human escalation.

Architecture

See docs/architecture.md for the full system diagram.

Rust core owns the real-time voice loop (WebSocket, interrupts, token streaming) and the MeTTa FFI bridge — sub-millisecond latency where it counts.

Python brain owns the triage LLM, policy orchestrator, tool layer (Stripe, Zendesk, Linear), helpdesk sync, and escalation manager — where ecosystem velocity matters.

MeTTa knowledge lives in version-controlled .metta files — policy rules are reviewable, not buried in code.

Tech Stack

Layer

Technology

Voice transport

Twilio Conversation Relay / Agent Connect

Real-time runtime

Rust (tokio + axum)

Agent logic

Python 3.12 (asyncio)

Symbolic reasoning

OpenCog Hyperon / MeTTa

LLM

OpenAI / Anthropic / ASI:One (swappable)

Actions

Stripe (test), Zendesk, Linear

Agent mesh

Fetch.ai uAgents (in-process Bureau)

Quickstart

Option 1: GitHub Codespaces (recommended)

Open in GitHub Codespaces

# After Codespace starts:
./scripts/setup.sh
./scripts/tunnel.sh
# Then point your Twilio webhook at the ngrok URL

Option 2: Local development

Requires: Python 3.12, Rust stable, Twilio CLI, ngrok.

git clone https://github.com/YOUR_ORG/tushakula.git
cd tushakula
./scripts/setup.sh

# Terminal 1: Rust core
cd rust-core && cargo run

# Terminal 2: Python brain
cd python-brain && poetry run python -m tushakula.main

Project Structure

tushakula/
├── rust-core/          # Real-time voice loop + MeTTa FFI
├── python-brain/       # Triage, policy, tools, escalation
├── metta-knowledge/    # Version-controlled policy rules
├── twilio-config/      # TwiML templates + webhook configs
├── docs/               # Architecture, demo script, judging access
├── scripts/            # Setup, tunnel, keepalive
└── docker-compose.yml  # Local dev orchestration

Demo Scenarios

Eligible refund — caller asks → Stripe + RevenueCat lookups → MeTTa approved → spoken confirm → refund issued → Zendesk ticket solved with trace note

Out-of-policy refund — MeTTa denied with spoken reason ("21 days > 14-day window") → offers alternative → Linear issue created with transcript

Escalation — caller says "human" → warm <Dial> handoff + ticket assigned with full context

Judging Access

Dial-in number: +1-XXX-XXX-XXXX (fill in before submission)

Try: "I want a refund", "I want to talk to a human", "My account was wrongly banned"

Test credentials: see docs/judging-access.md

Development

Running tests

# Rust
cd rust-core && cargo test

# Python
cd python-brain && poetry run pytest

# MeTTa policy rules
cd metta-knowledge && metta --test policies.metta

Environment variables

Copy twilio-config/.env.example to .env and fill in your credentials. See scripts/setup.sh for the full list.

Built For

Twilio Voice AI Hackathon — Track 1: The Voice AI Agent

License

MIT — see LICENSE.

After each codespace reload,
"""
cd /workspaces/Tushakula/python-brain && docker compose up -d
ngrok http --domain=microcosmical-nonlugubriously-xiomara.ngrok-free.dev 8000cd /workspaces/Tushakula/python-brain && docker compose up -d
ngrok http --domain=microcosmical-nonlugubriously-xiomara.ngrok-free.dev 8000
"""