#!/usr/bin/env bash
set -e

echo "🔧 Setting up Tushakula..."

# Check prerequisites
command -v python3 >/dev/null || { echo "❌ python3 required"; exit 1; }
command -v cargo >/dev/null || { echo "❌ cargo required (install Rust: https://rustup.rs)"; exit 1; }
command -v poetry >/dev/null || { echo "📦 Installing poetry..."; curl -sSL https://install.python-poetry.org | python3 -; }

# Python brain
cd python-brain
poetry install
cd ..

# Rust core
cd rust-core
cargo build
cd ..

# Environment
if [ ! -f twilio-config/.env ]; then
  cp twilio-config/.env.example twilio-config/.env
  echo "⚠️  Fill in twilio-config/.env with your credentials"
fi

echo "✅ Setup complete. Run ./scripts/tunnel.sh next."
