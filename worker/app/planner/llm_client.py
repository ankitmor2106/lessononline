"""Thin LLM interface with an Anthropic implementation."""

import base64
import mimetypes
from abc import ABC, abstractmethod
from pathlib import Path

from app.utils.errors import ModelError


class LLMClient(ABC):
    @abstractmethod
    def plan(self, image_path: Path, prompt: str, system: str) -> str:
        """Send a vision request and return the model's text response."""


class AnthropicLLMClient(LLMClient):
    def __init__(self, api_key: str, model: str, timeout: float = 90.0) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def plan(self, image_path: Path, prompt: str, system: str) -> str:
        try:
            import anthropic
        except ImportError as exc:
            raise ModelError("Anthropic client dependency is unavailable") from exc
        mime = mimetypes.guess_type(image_path.name)[0] or "image/png"
        encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
        try:
            client = anthropic.Anthropic(api_key=self.api_key, timeout=self.timeout, max_retries=2)
            response = client.messages.create(
                model=self.model,
                max_tokens=4096,
                temperature=0,
                system=system,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {"type": "base64", "media_type": mime, "data": encoded}},
                        {"type": "text", "text": prompt},
                    ],
                }],
            )
        except Exception as exc:
            raise ModelError("The planning service request failed") from exc
        text_parts = [block.text for block in response.content if getattr(block, "type", None) == "text"]
        if not text_parts:
            raise ModelError("The planning service returned no text")
        return "\n".join(text_parts)
