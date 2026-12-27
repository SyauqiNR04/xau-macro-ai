"""Tim analis: analis pasar dan makro (disusun kode, lihat points.py), serta penulis jurnal, pelatih, dan
peneliti (AI). HANYA INFORMATIF.

Sinyal tetap 100% dari aturan beku. Tim tidak boleh memberi saran entry/exit, mengubah SL/TP,
atau menyarankan arah yang tidak dipakai strategi. Angka yang tidak ada di fakta dibuang oleh kode.
Catatan tim disimpan di reports/agent_journal.jsonl sebagai bahan pelatih mingguan dan peneliti (tahap 2c).
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from .llm import LLM, LLMError, drop_unverified_sentences

COMMON = ("Tulis dalam bahasa Indonesia baku yang jelas, tanpa judul markdown, tanpa tanda bintang. "
          "Gunakan HANYA angka yang ada di FAKTA; jangan menebak harga, level, atau persentase lain. "
          "Jangan memberi saran beli/jual, entry, exit, ukuran posisi, atau mengubah SL/TP. "
          "Strategi yang dipakai pengguna sudah dibekukan, hanya LONG, dan sinyal dibuat oleh kode, bukan olehmu. "
          "ATR mengukur besarnya gerak (volatilitas), bukan arah. Bila data kurang, katakan tidak pasti.")

POINTS = ("FORMAT WAJIB: tulis poin pendek, satu poin per baris, diawali '• ', berbentuk sebab → akibat "
          "(contoh bentuk: '• Volatilitas tinggi → harga cepat berbalik'). Satu poin maksimal 15 kata. "
          "Jangan menulis paragraf. Bedakan nilai dan perubahannya: 'dari A menjadi B' berarti nilainya sekarang B. ")

ROLES = {
    "jurnal": ("Kamu PENULIS JURNAL trading dalam tim. Diberi kondisi saat sinyal muncul dan hasil trade. "
               "Jelaskan konteksnya, apa yang terjadi, dan satu pelajaran yang bisa DIUJI nanti "
               "(sebagai hipotesis, bukan aturan baru). Ingat satu trade bisa saja kebetulan. "
               + POINTS + "Tulis 2 sampai 4 poin, lalu baris terakhir 'Hipotesis: sebab → akibat (perlu diuji)'. " + COMMON),
    "pelatih": ("Kamu PELATIH MINGGUAN dalam tim. Diberi rekap 7 hari forward test. Nilai: "
                "(1) disiplin pencatatan (sinyal yang belum dicatat atau dilewati membuat uji tidak jujur), "
                "(2) hasil nyata dibanding simulasi bot dan apa arti selisihnya (slippage, eksekusi), "
                "(3) progres terhadap kriteria forward test. "
                "Jangan menilai strategi dari sampel kecil; jangan menyarankan mengubah aturan beku atau melewati "
                "sinyal TOLAK. " + POINTS + "Tulis 3 sampai 5 poin, lalu baris terakhir "
                "'Fokus minggu depan: ...' berisi satu perbaikan PROSES. " + COMMON),
    "peneliti": ("Kamu PENELITI strategi dalam tim. Tugasmu mengubah hipotesis dan diagnostik menjadi maksimal 3 ide "
                 "yang bisa diuji untuk versi berikutnya (v4). " + POINTS + "Untuk tiap ide tulis empat baris: "
                 "'Ide: ' diikuti judul singkat maksimal 8 kata, lalu '• Dugaan: sebab → akibat', "
                 "'• Cara uji: ...' HANYA di data development 2020-2024, dan '• Bukti: data yang ada → kuat atau lemah' "
                 "(kuat bila interval kepercayaan selisih R tidak mencakup nol). Utamakan ide "
                 "dengan bukti terkuat; sebut bila bukti lemah atau sampel kecil. Ingatkan di baris terakhir bahwa banyak ide "
                 "yang diuji menaikkan risiko kebetulan. Selisih positif berarti trade bertanda itu justru LEBIH BAIK, jadi jangan "
                 "diusulkan sebagai filter. Jangan mengulang ide berstatus ditolak atau tidak layak, walau dengan nama lain. "
                 "Bila tidak ada ide dengan bukti cukup, katakan terus terang. "
                 "Jangan menyarankan perubahan pada strategi beku yang sedang diuji. "
                 + COMMON),
}

_LABEL_LINE = re.compile(r"^(Kesimpulan|Hipotesis|Fokus minggu depan|Ide)\s*:", re.I)


def tidy_points(text: str) -> str:
    """Rapikan jawaban AI menjadi baris poin: seragamkan tanda poin dan panah, dan pecah paragraf bila
    model mengabaikan format."""
    text = re.sub(r"\s*(?:-+>|=+>|➜|➡️?)\s*", " → ", text or "")
    lines = [re.sub(r"^(?:[-*•·]|\d+[.)])\s+", "• ", x.strip()) for x in text.split("\n") if x.strip()]
    lines = [x[2:] if x.startswith("• ") and _LABEL_LINE.match(x[2:]) else x for x in lines]
    if not any(x.startswith("• ") for x in lines):
        lines = [s for x in lines for s in re.split(r"(?<=[.!?])\s+", x) if s.strip()]
        lines = [x if _LABEL_LINE.match(x) else f"• {x}" for x in lines]
    out = []
    for x in lines:
        if out and _LABEL_LINE.match(x):
            out.append("")
        out.append(x)
    return "\n".join(out)


def pretty(text: str, esc) -> str:
    """Escape HTML lalu tebalkan label seperti 'Kesimpulan:'."""
    return "\n".join(_LABEL_LINE.sub(lambda m: f"<b>{m.group(0)}</b>", x) for x in esc(text).split("\n"))


class AgentJournal:
    """Catatan tim (snapshot konteks saat sinyal + evaluasi pasca trade) dalam JSONL."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def append(self, rec: dict) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")

    def read(self) -> list[dict]:
        if not self.path.exists():
            return []
        with self._lock, open(self.path, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def snapshot_for(self, role: str, key: str | None = None, before_utc: str | None = None) -> dict | None:
        snaps = [r for r in self.read() if r.get("type") == "snapshot" and r.get("role") == role]
        if key:
            hit = [r for r in snaps if r.get("signal_key") == key]
            if hit:
                return hit[-1]
        if before_utc:
            prior = [r for r in snaps if r.get("signal_candle_utc", "") <= before_utc]
            return prior[-1] if prior else None
        return None

    def lessons(self, n: int = 5) -> list[dict]:
        return [r for r in self.read() if r.get("type") == "postmortem"][-n:]


def code_answers(market_text: str, news_text: str) -> list[dict]:
    """Poin dari kode dalam bentuk yang sama dengan jawaban AI (model None = tanpa AI)."""
    return [{"role": role, "text": text, "model": None, "dropped": 0, "error": None}
            for role, text in (("pasar", market_text), ("news", news_text))]


class Team:
    def __init__(self, llm: LLM | None = None):
        self.llm = llm or LLM()

    def ask(self, role: str, facts: str, task: str) -> dict:
        """Satu anggota tim menulis dari fakta. Return {role, text, model, dropped, error}."""
        try:
            text, model = self.llm.chat(ROLES[role], f"FAKTA:\n{facts}\n\nTUGAS: {task}")
        except LLMError as e:
            return {"role": role, "text": "", "model": "", "dropped": 0, "error": str(e)}
        text, dropped = drop_unverified_sentences(text, facts)
        return {"role": role, "text": tidy_points(text), "model": model, "dropped": dropped, "error": None}

    def postmortem(self, facts: str) -> dict:
        return self.ask("jurnal", facts, "Tulis evaluasi trade ini.")

    def weekly(self, facts: str) -> dict:
        return self.ask("pelatih", facts, "Tulis evaluasi mingguan forward test.")

    def research(self, facts: str) -> dict:
        return self.ask("peneliti", facts, "Usulkan maksimal 3 ide yang bisa diuji untuk v4.")


LABEL = {"pasar": "📊 Analis pasar", "news": "📰 Analis news & makro", "jurnal": "📓 Penulis jurnal",
         "pelatih": "🏋 Pelatih mingguan", "peneliti": "🔬 Peneliti"}


def format_team(title: str, answers: list[dict], esc) -> str:
    lines = [f"🧠 <b>{esc(title)}</b>"]
    models, dropped = set(), 0
    for a in answers:
        if a["error"]:
            lines.append(f"\n<b>{LABEL[a['role']]}</b>\n<i>Sedang tidak tersedia, coba lagi nanti.</i>")
            continue
        if a["model"] is not None:
            models.add(a["model"] or "?")
        dropped += a["dropped"]
        lines.append(f"\n<b>{LABEL[a['role']]}</b>\n{pretty(a['text'] or '(kosong)', esc)}")
    by_code = all(a["model"] is None for a in answers)
    foot = (("Disusun otomatis dari data, bukan AI. Sebab-akibat ini kecenderungan umum, bukan kepastian; "
             if by_code else "Penjelasan AI, ") + "tidak mengubah sinyal. Bukan saran finansial.")
    if dropped:
        foot += f" {dropped} kalimat dengan angka yang tidak bisa dicek sudah dibuang."
    if models:
        foot += f" Model: {esc(', '.join(sorted(models)))}."
    lines.append(f"\n<i>{foot}</i>")
    return "\n".join(lines)
