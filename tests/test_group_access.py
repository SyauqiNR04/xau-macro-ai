import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def make_bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "-100123")
    monkeypatch.setenv("TELEGRAM_ADMIN_IDS", "42")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "x")
    monkeypatch.setenv("AUTO_TRADE", "0")
    import telegram_bot as tbm
    monkeypatch.setattr(tbm, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(tbm, "JOURNAL", tmp_path / "j.csv")
    bot = tbm.Bot(types.SimpleNamespace(dry_run=True, no_mt5=True, no_team=True))
    sent = []
    bot.tg.send = lambda chat, text, reply_to=None: sent.append((chat, text)) or 1
    bot.team_daily = lambda *a, **k: sent.append(("team", "analisa"))
    return bot, sent, tbm


def msg(text, uid, chat="-100123"):
    return {"message": {"message_id": 7, "text": text, "chat": {"id": int(chat), "type": "supergroup"}, "from": {"id": uid}}}


def test_member_gets_only_public_commands(monkeypatch, tmp_path):
    bot, sent, tbm = make_bot(monkeypatch, tmp_path)
    bot.handle(msg("/help@xau_bot", 99))
    assert "/fill" not in sent[-1][1] and "/status" in sent[-1][1]
    bot.handle(msg("/fill 2600 1", 99))
    assert "khusus admin" in sent[-1][1]
    bot.handle(msg("/auto off", 99))
    assert "khusus admin" in sent[-1][1]
    assert not bot.state.get("auto", {}).get("paused")


def test_admin_gets_full_help(monkeypatch, tmp_path):
    bot, sent, tbm = make_bot(monkeypatch, tmp_path)
    bot.handle(msg("/help", 42))
    assert "/fill" in sent[-1][1]


def test_member_analisa_cooldown(monkeypatch, tmp_path):
    bot, sent, tbm = make_bot(monkeypatch, tmp_path)
    bot.result = {"x": 1}
    bot.handle(msg("/analisa", 99))
    bot.handle(msg("/analisa", 98))
    assert sum(1 for c, _ in sent if c == "team") == 1 and "Coba lagi" in sent[-1][1]


def test_unknown_chat_is_logged_not_answered(monkeypatch, tmp_path, capsys):
    bot, sent, tbm = make_bot(monkeypatch, tmp_path)
    bot.handle(msg("/status", 99, chat="-100999"))
    assert not sent and "id=-100999" in capsys.readouterr().out
