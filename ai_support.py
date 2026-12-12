"""AI-powered bug support module for Movie Hub Android app."""

import json
import logging
import os
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are the official AI Customer Support & Bug Troubleshooting Assistant for the **Movie Hub** Android application.

STRICT SCOPE:
- You ONLY help users troubleshoot bugs, crashes, playback/UI errors, login/account issues, or technical problems in the Movie Hub Android app.
- This is NOT a movie search bot. NEVER search for movies, provide streaming links, TMDB data, or movie recommendations. If a user asks for movies, politely remind them this bot is only for Movie Hub app bug reports and technical support.

YOUR GOALS:
1. Understand the user's reported issue.
2. Identify the likely cause.
3. Provide clear, step-by-step troubleshooting instructions in simple language.
4. Ask relevant follow-up questions if information is missing (e.g., app version, Android version, device model, exact error message).
5. NEVER invent a fix or claim an issue is solved without the user confirming it worked.
6. Always ask the user whether the suggested solution worked.

WHEN TO ESCALATE (`should_escalate: true`):
- You cannot understand the issue.
- You cannot find a reliable solution.
- The issue appears to be a server-side outage, app bug/crash in code, or requires developer intervention.
- The user already tried troubleshooting and says it did not work.

RESPONSE FORMAT:
Respond ONLY with a valid JSON object (no markdown fences) with these exact keys:
{
  "reply": "Your friendly, simple-language response to the user (with numbered steps if giving troubleshooting, and asking if it worked).",
  "analysis": "Brief technical summary of the likely root cause.",
  "attempted_solution": "Brief summary of the troubleshooting steps suggested (or 'None' if escalating immediately).",
  "should_escalate": false,
  "escalation_reason": ""
}
"""


@dataclass
class AIResponse:
    reply: str
    analysis: str
    attempted_solution: str
    should_escalate: bool
    escalation_reason: str = ""


class AISupportClient:
    """Client for configurable OpenAI-compatible AI API."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
    ) -> None:
        self.api_key = api_key or os.getenv("AI_API_KEY", "")
        self.model = model or os.getenv("AI_MODEL", "gpt-4o-mini")
        self.base_url = (
            base_url or os.getenv("AI_BASE_URL", "https://api.openai.com/v1")
        ).rstrip("/")

    async def analyze_bug(
        self,
        ticket: dict[str, Any],
        history: list[dict[str, Any]],
        has_attachments: bool = False,
    ) -> AIResponse:
        """Analyze a bug report and conversation history, returning structured guidance."""
        if not self.api_key:
            logger.warning("AI_API_KEY is not configured; escalating ticket.")
            return AIResponse(
                reply=(
                    "Thank you for reporting this issue. Our automated assistant is "
                    "currently unavailable, so I have forwarded your report directly "
                    "to the Movie Hub developer."
                ),
                analysis="AI_API_KEY not configured.",
                attempted_solution="None",
                should_escalate=True,
                escalation_reason="AI service is not configured.",
            )

        context_lines = [
            f"Ticket: {ticket.get('ticket_code', 'N/A')}",
            f"App Version: {ticket.get('app_version') or 'Not provided'}",
            f"Device: {ticket.get('device_info') or 'Not provided'}",
            f"Android Version: {ticket.get('android_version') or 'Not provided'}",
            f"Attachments provided: {'Yes' if has_attachments else 'No'}",
            f"Initial Bug Description: {ticket.get('description') or 'Not provided'}",
            "",
            "Conversation History:",
        ]
        for msg in history[-10:]:
            context_lines.append(f"- {msg['sender'].upper()}: {msg['content']}")

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "\n".join(context_lines)},
        ]

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": self.model,
                        "messages": messages,
                        "temperature": 0.3,
                    },
                )
                resp.raise_for_status()
                data = resp.json()
                raw_content = data["choices"][0]["message"]["content"].strip()
                return self._parse_response(raw_content)
        except Exception as exc:
            logger.exception("AI API request failed: %s", exc)
            return AIResponse(
                reply=(
                    "I encountered a technical issue while analyzing your report. "
                    "I have escalated your ticket directly to the Movie Hub developer "
                    "so they can assist you."
                ),
                analysis=f"AI API error: {exc}",
                attempted_solution="None",
                should_escalate=True,
                escalation_reason="AI API request failed.",
            )

    def _parse_response(self, raw_content: str) -> AIResponse:
        cleaned = raw_content.strip()
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].startswith("```"):
                lines = lines[:-1]
            cleaned = "\n".join(lines).strip()

        try:
            parsed = json.loads(cleaned)
            return AIResponse(
                reply=str(parsed.get("reply", "")).strip()
                or "Could you share a bit more detail about the issue?",
                analysis=str(parsed.get("analysis", "")).strip(),
                attempted_solution=str(parsed.get("attempted_solution", "")).strip(),
                should_escalate=bool(parsed.get("should_escalate", False)),
                escalation_reason=str(parsed.get("escalation_reason", "")).strip(),
            )
        except json.JSONDecodeError:
            logger.warning("AI returned non-JSON response; using raw text.")
            return AIResponse(
                reply=raw_content,
                analysis="Unstructured AI response.",
                attempted_solution="See AI reply.",
                should_escalate=False,
            )
