"""Klien LLM sederhana untuk endpoint kompatibel OpenAI (9router, Ollama, dll).

Konfigurasi dari .env:
  LLM_BASE_URL   default http://localhost:20128/v1 (9router)
  LLM_MODEL      default analist
  LLM_API_KEY    opsional
  LLM_MAX_CALLS_DAY  batas panggilan per hari (default 60)
"""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timezone

import requests

NUM = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)*")


class LLMError(RuntimeError):
    pass


class LLM:
    def __init__(self, base_url=None, model=None, api_key=None, max_calls_day=None, timeout=240):
        self.base_url = (base_url or os.getenv("LLM_BASE_URL") or "http://localhost:20128/v1").rstrip("/")
        self.model = model or os.getenv("LLM_MODEL") or "analist"
        self.api_key = api_key if api_key is not None else os.getenv("LLM_API_KEY", "").strip()
        self.max_calls_day = int(max_calls_day or os.getenv("LLM_MAX_CALLS_DAY") or 60)
        self.timeout = timeout
        self._lock = threading.Lock()
        self._day, self._calls = None, 0

    def _budget(self) -> None:
        today = datetime.now(timezone.utc).date()
        with self._lock:
            if today != self._day:
                self._day, self._calls = today, 0
            if self._calls >= self.max_calls_day:
                raise LLMError(f"batas {self.max_calls_day} panggilan LLM per hari tercapai")
            self._calls += 1

    def chat(self, system: str, user: str, max_tokens: int = 4000, retries: int = 2) -> tuple[str, str]:
        """Return (teks, nama model yang benar-benar menjawab). Ulangi bila jawaban kosong."""
        last = "jawaban kosong"
        for _ in range(retries + 1):
            self._budget()
            headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
            try:
                r = requests.post(f"{self.base_url}/chat/completions", headers=headers, timeout=self.timeout,
                                  json={"model": self.model, "stream": False, "max_tokens": max_tokens,
                                        "messages": [{"role": "system", "content": system},
                                                     {"role": "user", "content": user}]})
            except requests.RequestException as e:
                raise LLMError(f"LLM tidak terjangkau di {self.base_url}: {type(e).__name__}") from e
            if r.status_code != 200:
                last = f"HTTP {r.status_code}: {r.text[:200]}"
                continue
            text, model = parse_response(r.text)
            text = clean(text)
            if text:
                return text, model
        raise LLMError(last)


def parse_response(body: str) -> tuple[str, str]:
    """Baca JSON chat.completion; bila server tetap mengirim SSE, gabungkan potongan delta."""
    body = body.strip()
    if body.startswith("data:"):
        parts, model = [], ""
        for line in body.splitlines():
            line = line.strip()
            if not line.startswith("data:") or line == "data: [DONE]":
                continue
            try:
                j = json.loads(line[5:])
            except json.JSONDecodeError:
                continue
            model = j.get("model") or model
            for c in j.get("choices", []):
                parts.append((c.get("delta") or {}).get("content") or "")
        return "".join(parts), model
    j = json.loads(body)
    msg = (j.get("choices") or [{}])[0].get("message") or {}
    return msg.get("content") or "", j.get("model", "")


def clean(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    text = re.sub(r"^#+\s*", "", text, flags=re.M)        # judul markdown
    text = text.replace("**", "").replace("__", "")
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _norm(n: str) -> float | None:
    """Baca angka gaya Inggris (3,587.5) maupun Indonesia (3.587,5)."""
    seps = [c for c in n if c in ".,"]
    if len(seps) >= 2 and len(set(seps)) == 2:          # dua jenis: yang terakhir = desimal
        dec = seps[-1]
        n = n.replace("," if dec == "." else ".", "").replace(dec, ".")
    elif len(seps) >= 2:                                # satu jenis berulang = ribuan
        n = n.replace(seps[0], "")
    elif seps:
        head, tail = n.split(seps[0])
        if len(tail) == 3 and len(head) <= 3 and head != "0" and float(head) >= 1 and float(f"{head}.{tail}") < 10:
            n = head + tail                              # 3.587 -> 3587 (ribuan gaya Indonesia)
        else:
            n = head + "." + tail
    try:
        return float(n)
    except ValueError:
        return None


def unknown_numbers(text: str, facts: str, min_value: float = 10.0) -> list[str]:
    """Angka >= min_value di teks yang tidak ada di fakta (toleransi pembulatan 0.5%)."""
    known = [v for v in (_norm(x) for x in NUM.findall(facts)) if v is not None]
    bad = []
    for raw in NUM.findall(text):
        v = _norm(raw)
        if v is None or abs(v) < min_value or 1900 <= v <= 2100:  # angka kecil & tahun diabaikan
            continue
        if not any(abs(v - k) <= max(0.005 * abs(k), 0.05) for k in known):
            bad.append(raw)
    return bad


def drop_unverified_sentences(text: str, facts: str) -> tuple[str, int]:
    """Buang kalimat yang memuat angka karangan. Return (teks, jumlah kalimat dibuang)."""
    out, dropped = [], 0
    for line in text.split("\n"):  # baris dipertahankan supaya format poin tidak hilang
        sentences = [s for s in re.split(r"(?<=[.!?])\s+", line) if s.strip()]
        keep = [s for s in sentences if not unknown_numbers(s, facts)]
        dropped += len(sentences) - len(keep)
        if re.search(r"\w", " ".join(keep)) or not sentences:
            out.append(" ".join(keep).strip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip(), dropped
