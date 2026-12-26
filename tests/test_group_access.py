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


def make_private_bot(monkeypatch, tmp_path):
    bot, sent, tbm = make_bot(monkeypatch, tmp_path)
    bot.chat_id = "42"                      # chat utama = chat pribadi admin
    bot.result = {"x": 1}
    return bot, sent, tbm


def dm(text, uid):
    return {"message": {"message_id": 3, "text": text, "chat": {"id": uid, "type": "private"},
                        "from": {"id": uid, "first_name": "Budi"}}}


def test_stranger_dm_requests_access_once(monkeypatch, tmp_path):
    bot, sent, _ = make_private_bot(monkeypatch, tmp_path)
    bot.handle(dm("/status", 77))
    bot.handle(dm("/status", 77))
    assert [c for c, _ in sent] == ["77", "42"]          # 1 balasan ke orang itu, 1 notifikasi ke admin
    assert "/izinkan 77" in sent[1][1]


def test_allowed_viewer_gets_public_commands_in_own_chat(monkeypatch, tmp_path):
    bot, sent, tbm = make_private_bot(monkeypatch, tmp_path)
    monkeypatch.setattr(tbm.tb, "fmt_status", lambda r, i: "STATUS")
    bot.handle(msg("/izinkan 77", 42, chat="42"))
    assert "diizinkan" in sent[-1][1]
    sent.clear()
    bot.handle(dm("/status", 77))
    assert sent == [("77", "STATUS")]
    bot.handle(dm("/jurnal", 77))
    assert sent[-1][0] == "77" and "khusus admin" in sent[-1][1]
    bot.handle(dm("/analisa", 77))
    assert ("team", "analisa") in sent
    assert all(c != "42" for c, _ in sent)               # tidak ada yang bocor ke chat admin
    bot.handle(msg("/cabut 77", 42, chat="42"))
    sent.clear()
    bot.handle(dm("/status", 77))
    assert "belum diizinkan" in sent[0][1]


def test_init_sets_auto_config(monkeypatch, tmp_path):
    bot, _, _ = make_bot(monkeypatch, tmp_path)
    assert bot.auto_on is False and bot.auto_cfg.risk_pct == 1.0
