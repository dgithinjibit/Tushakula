"""HTTP client for calling the Python brain from Rust."""
import httpx
from typing import Dict, Any


class BrainClient:
    """Client for making requests to the Python brain API."""
    
    def __init__(self, base_url: str = "http://localhost:8000"):
        self.base_url = base_url.rstrip("/")
        self.client = httpx.Client(timeout=10.0)
    
    def evaluate_turn(
        self,
        ticket_id: str,
        user_id: str,
        transcript: str,
        turn_index: int = 0
    ) -> Dict[str, Any]:
        """Call the /api/turn endpoint."""
        response = self.client.post(
            f"{self.base_url}/api/turn",
            json={
                "ticket_id": ticket_id,
                "user_id": user_id,
                "transcript": transcript,
                "turn_index": turn_index
            }
        )
        response.raise_for_status()
        return response.json()
    
    def health_check(self) -> bool:
        """Check if the brain service is healthy."""
        try:
            response = self.client.get(f"{self.base_url}/api/health")
            return response.status_code == 200
        except Exception:
            return False