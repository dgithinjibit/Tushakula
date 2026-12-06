#!/usr/bin/env bash
set -e

echo "🚇 Starting tunnel to port 8000..."
echo "   Point your Twilio webhook at the URL below."
echo ""
ngrok http 8000
