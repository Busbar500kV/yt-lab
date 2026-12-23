"""Eleven v4 per-host synthesis for the Sinhala radio comparison."""

import base64
import json
import os
import re
import subprocess
from datetime import datetime, timezone

from providers import cached_call, request_with_headers
from source import canonical_digest


MODEL = "eleven_v4"
DELIVERY_TAGS = {
    "neutral": "", "curious": "[curious]", "bright": "[animated]",
    "warm": "[warmly]", "reflective": "[thoughtfully]", "serious": "[serious]",
}


def build_payload(turns, index):
    turn = turns[index - 1]
    parts = []
    if tag := DELIVERY_TAGS[turn["delivery"]]:
        parts.append(tag)
    for number, text in enumerate(turn["phrases"], 1):
        parts.append(text)
        if number in turn["pause_after"]:
            parts.append("[pause]")
    payload = {"text": " ".join(parts), "model_id": MODEL, "language_code": "si"}
    if index > 1:
        payload["previous_text"] = " ".join(turns[index - 2]["phrases"])
    if index < len(turns):
        payload["next_text"] = " ".join(turns[index]["phrases"])
    return payload


class ExpressiveSpeech:
    def __init__(self, turns):
        self.key = os.environ.get("ELEVENLABS_API_KEY", "")
        self.voices = {role: os.environ.get(f"ELEVENLABS_{name}_VOICE_ID", "")
                       for role, name in (("maya", "SAAMA"), ("alex", "AMARA"))}
        if not self.key or not all(re.fullmatch(r"[A-Za-z0-9_-]{6,80}", v) for v in self.voices.values()):
            raise RuntimeError("Eleven v4 needs a lab API key and two auditioned Sinhala voice IDs")
        if self.voices["maya"] == self.voices["alex"]:
            raise ValueError("Saamaa and Amara need distinct voice IDs")
        self.turns = turns

    def __call__(self, cache, index, role, text):
        turn = self.turns[index - 1]
        if (turn["speaker"], " ".join(turn["phrases"])) != (role, text):
            raise ValueError("The voice input does not match its localized host turn")
        voice = self.voices[role]
        payload = build_payload(self.turns, index)
        identity = canonical_digest([voice, payload])
        name = f"eleven-{index:03}-{identity[:20]}"

        def make():
            audio, headers = request_with_headers(
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice}?output_format=mp3_44100_128",
                json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                {"xi-api-key": self.key, "Content-Type": "application/json", "Accept": "audio/mpeg"},
            )
            count = headers.get("character-cost", "")
            if not audio or not count.isdecimal():
                raise RuntimeError("Eleven v4 response did not include audio and a valid character-cost receipt")
            return audio, {"provider": "eleven", "model": MODEL, "voice": voice,
                           "request_id": headers.get("request-id"), "billable_characters": int(count),
                           "characters": len(text)}

        return cached_call(cache, name, identity, ".mp3", make)[0]


class GeminiSpeech:
    """Agent Platform Gemini 3.8 TTS with existing application-default auth."""

    model = "gemini-3.8-flash-tts"

    def __init__(self, turns):
        self.project = os.environ.get("GEMINI_TTS_PROJECT", "")
        self.voices = {role: os.environ.get(f"GEMINI_{name}_VOICE", "")
                       for role, name in (("maya", "SAAMA"), ("alex", "AMARA"))}
        if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", self.project):
            raise RuntimeError("Set the authorized lab Agent Platform project in GEMINI_TTS_PROJECT")
        if not all(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{1,79}", v) for v in self.voices.values()):
            raise RuntimeError("Set two verified Agent Platform voice names for Saamaa and Amara")
        if self.voices["maya"] == self.voices["alex"]:
            raise ValueError("Saamaa and Amara need distinct voices")
        self.turns = turns

    def __call__(self, cache, index, role, text):
        row = self.turns[index - 1]
        if (row["speaker"], " ".join(row["phrases"])) != (role, text):
            raise ValueError("The voice input does not match its localized host turn")
        voice = self.voices[role]
        role_direction = (
            "Bright, quick-witted and easy to understand. Let real questions lift naturally."
            if role == "maya" else "Warm, measured and curious. Give dates and names room."
        )
        beat = ""
        if row["pause_after"]:
            phrase = row["phrases"][row["pause_after"][0] - 1]
            beat = f"Take one brief natural beat after this exact phrase: {phrase}."
        context = build_payload(self.turns, index)
        prompt = (
            f"You are performing one Sri Lankan Sinhala radio dialogue turn. {role_direction} "
            f"Delivery for this turn: {row['delivery']}. {beat} "
            "Read ONLY the final transcript aloud, exactly. The surrounding text is for context.\n"
            f"Previous: {context.get('previous_text', '')}\n"
            f"Following: {context.get('next_text', '')}\n"
            f"Transcript:\n{text}"
        )
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"voice": voice}},
                "responseFormat": [{"audio": {"mimeType": "AUDIO_WAV", "sampleRate": 48000}}],
            },
        }
        identity = canonical_digest([self.model, self.project, payload])
        name = f"gemini-{index:03}-{identity[:20]}"

        def make():
            login = subprocess.run(
                ["gcloud", "auth", "application-default", "print-access-token"],
                capture_output=True, text=True, timeout=30,
            )
            if login.returncode or not login.stdout.strip():
                raise RuntimeError("No authorized gcloud application-default access for this lab")
            body, headers = request_with_headers(
                f"https://aiplatform.googleapis.com/v1/projects/{self.project}/locations/global/publishers/google/models/{self.model}:generateContent",
                json.dumps(payload, ensure_ascii=False).encode(),
                {"Authorization": "Bearer " + login.stdout.strip(), "Content-Type": "application/json"},
            )
            response = json.loads(body)
            audio = next((part["inlineData"] for c in response.get("candidates", [])
                          for part in (c.get("content") or {}).get("parts", [])
                          if part.get("inlineData")), {})
            usage = response.get("usageMetadata") or {}
            input_count, output_count = (usage.get(k) for k in ("promptTokenCount", "candidatesTokenCount"))
            if audio.get("mimeType") != "audio/wav" or any(type(n) is not int or n < 1 for n in (input_count, output_count)):
                raise RuntimeError("Gemini response did not contain a WAV and metered usage")
            return base64.b64decode(audio["data"], validate=True), {
                "provider": "gemini", "model": self.model, "voice": voice,
                "request_id": response.get("responseId") or headers.get("x-request-id"),
                "input_tokens": input_count, "output_audio_tokens": output_count,
                "utc_date": datetime.now(timezone.utc).date().isoformat(),
            }

        return cached_call(cache, name, identity, ".wav", make)[0]
