#!/usr/bin/env python3
"""Ping the Tushakula endpoint every 5 minutes to prevent Codespace sleep."""
import time
import httpx

URL = "http://localhost:8000/health"

while True:
    try:
        r = httpx.get(URL, timeout=5)
        print(f"[{time.strftime('%H:%M:%S')}] {r.status_code}")
    except Exception as e:
        print(f"[{time.strftime('%H:%M:%S')}] error: {e}")
    time.sleep(300)
