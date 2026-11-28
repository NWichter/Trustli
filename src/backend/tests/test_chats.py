
import json

import pytest

from app import actions, profile


@pytest.fixture(autouse=True)
def _data(tmp_path, monkeypatch):
    monkeypatch.setattr(actions, "DATA_DIR", tmp_path)


def msgs(q):
    return [{"role": "user", "content": q}, {"role": "assistant", "content": "ok"}]


def test_save_list_load_delete():
    profile.save_chat("CUST-T", "C-0000000a", msgs("How much did I spend this month?"))
    profile.save_chat("CUST-T", "C-0000000b", msgs("Which bills are due?"))
    items = profile.list_chats("CUST-T")
    assert [c["id"] for c in items] == ["C-0000000b", "C-0000000a"]
    assert items[1]["title"] == "How much did I spend this month?" and items[1]["count"] == 2
    assert profile.load_chat("CUST-T", "C-0000000a")[0]["content"].startswith("How much")
    profile.delete_chat("CUST-T", "C-0000000a")
    assert [c["id"] for c in profile.list_chats("CUST-T")] == ["C-0000000b"]
    assert profile.list_chats("CUST-OTHER") == []


def test_bad_chat_id_is_refused():
    with pytest.raises(ValueError):
        profile.load_chat("CUST-T", "../../etc/passwd")


def test_old_single_conversation_becomes_a_chat():
    path = profile._conversation_file("CUST-T")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(msgs("Old question")), encoding="utf-8")
    items = profile.list_chats("CUST-T")
    assert items[0]["title"] == "Old question" and not path.exists()
