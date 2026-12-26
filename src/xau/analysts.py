"""Tim analis AI tahap 2a: analis pasar, analis news, penulis jurnal. HANYA INFORMATIF.

Sinyal tetap 100% dari aturan beku. Tim tidak boleh memberi saran entry/exit, mengubah SL/TP,
atau menyarankan arah yang tidak dipakai strategi. Angka yang tidak ada di fakta dibuang oleh kode.
Catatan tim disimpan di reports/agent_journal.jsonl sebagai bahan pelatih mingguan dan peneliti (tahap 2c).
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

from .llm import LLM, LLMError, drop_unverified_sentences

COMMON = ("Tulis dalam bahasa Indonesia baku yang jelas, tanpa judul markdown, tanpa tanda bintang. "
          "Gunakan HANYA angka yang ada di FAKTA; jangan menebak harga, level, atau persentase lain. "
          "Jangan memberi saran beli/jual, entry, exit, ukuran posisi, atau mengubah SL/TP. "
          "Strategi yang dipakai pengguna sudah dibekukan, hanya LONG, dan sinyal dibuat oleh kode, bukan olehmu. "
          "ATR mengukur besarnya gerak (volatilitas), bukan arah. Bila data kurang, katakan tidak pasti.")

ROLES = {
    "pasar": ("Kamu ANALIS PASAR emas (XAUUSD) dalam tim. Tugasmu menjelaskan kondisi pasar saat ini: "
              "arah tren tiap timeframe, posisi harga terhadap zona terdekat, dan volatilitas. "
              "Maksimal 4 kalimat. " + COMMON),
    "news": ("Kamu ANALIS NEWS & MAKRO emas dalam tim. Tugasmu: sebut rilis ekonomi terdekat dan kenapa relevan "
             "untuk emas (dolar, yield, ekspektasi suku bunga), serta arti pergerakan yield/real yield/dolar terbaru. "
             "Ingatkan bila ada rilis berdampak tinggi dekat waktu setup. Maksimal 5 kalimat. " + COMMON),
    "jurnal": ("Kamu PENULIS JURNAL trading dalam tim. Diberi kondisi saat sinyal muncul dan hasil trade. "
               "Tulis catatan evaluasi: apa konteksnya, apa yang terjadi, dan satu pelajaran yang bisa DIUJI nanti "
               "(tulis sebagai hipotesis, bukan aturan baru). Ingat satu trade bisa saja kebetulan. "
               "Maksimal 5 kalimat, akhiri dengan baris 'Hipotesis: ...'. " + COMMON),
    "pelatih": ("Kamu PELATIH MINGGUAN dalam tim. Diberi rekap 7 hari forward test. Tulis evaluasi singkat: "
                "(1) disiplin pencatatan (sinyal yang belum dicatat atau dilewati membuat uji tidak jujur), "
                "(2) hasil nyata dibanding simulasi bot dan apa arti selisihnya (slippage, eksekusi), "
                "(3) progres terhadap kriteria forward test, (4) satu fokus perbaikan PROSES untuk minggu depan. "
                "Jangan menilai strategi dari sampel kecil; jangan menyarankan mengubah aturan beku atau melewati "
                "sinyal TOLAK. Maksimal 7 kalimat. " + COMMON),
    "peneliti": ("Kamu PENELITI strategi dalam tim. Tugasmu mengubah hipotesis dan diagnostik menjadi maksimal 3 ide "
                 "yang bisa diuji untuk versi berikutnya (v4). Untuk tiap ide tulis 'Ide: ' diikuti judul singkat "
                 "maksimal 8 kata yang diakhiri titik, lalu kalimat terpisah 'Cara uji: ...' berisi cara mengujinya HANYA di data development 2020-2024 dan apa yang "
                 "dianggap bukti (misalnya selisih R dengan interval kepercayaan tidak mencakup nol). Utamakan ide "
                 "dengan bukti terkuat; sebut bila bukti lemah atau sampel kecil. Ingatkan bahwa banyak ide yang diuji "
                 "menaikkan risiko kebetulan. Selisih positif berarti trade bertanda itu justru LEBIH BAIK, jadi jangan "
                 "diusulkan sebagai filter. Jangan mengulang ide berstatus ditolak atau tidak layak, walau dengan nama lain. "
                 "Bila tidak ada ide dengan bukti cukup, katakan terus terang. "
                 "Jangan menyarankan perubahan pada strategi beku yang sedang diuji. "
                 + COMMON),
}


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
        return {"role": role, "text": text, "model": model, "dropped": dropped, "error": None}

    def on_signal(self, facts_market: str, facts_news: str) -> list[dict]:
        return [self.ask("pasar", facts_market, "Jelaskan kondisi pasar saat setup ini muncul."),
                self.ask("news", facts_news, "Jelaskan risiko news/makro untuk setup ini dalam 48 jam ke depan.")]

    def daily(self, facts_market: str, facts_news: str) -> list[dict]:
        return [self.ask("pasar", facts_market, "Tulis gambaran pasar untuk hari ini."),
                self.ask("news", facts_news, "Tulis ringkasan makro dan rilis penting 48 jam ke depan.")]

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
        models.add(a["model"] or "?")
        dropped += a["dropped"]
        lines.append(f"\n<b>{LABEL[a['role']]}</b>\n{esc(a['text'] or '(kosong)')}")
    foot = "Penjelasan AI, tidak mengubah sinyal. Bukan saran finansial."
    if dropped:
        foot += f" {dropped} kalimat dengan angka yang tidak bisa dicek sudah dibuang."
    if models:
        foot += f" Model: {esc(', '.join(sorted(models)))}."
    lines.append(f"\n<i>{foot}</i>")
    return "\n".join(lines)
