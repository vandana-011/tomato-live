import json

from app.integrations import ai_provider


def ask(world, actor, oid):
    return world.client.post("/api/support/ask", headers=world.auth(actor),
                             json={"question": "Where is my order?", "order_id": oid})


def test_fallback_grounded_and_private(world, monkeypatch):
    a = world.actors()
    oid = world.order(a).json()["id"]
    res = ask(world, a["customers"][0], oid).json()
    assert res["source"] == "fallback" and "placed" in res["answer"]
    assert ask(world, a["customers"][1], oid).status_code == 404
    assert ask(world, a["customers"][0], "missing").status_code == 404

    def down(*_):
        raise TimeoutError

    monkeypatch.setattr(ai_provider, "enabled", lambda: True)
    monkeypatch.setattr(ai_provider, "chat", down)
    assert ask(world, a["customers"][0], oid).json()["source"] == "fallback"


def test_tool_loop_and_invented_eta(world, monkeypatch):
    a = world.actors()
    oid = world.order(a).json()["id"]
    call = {"role": "assistant", "content": None, "tool_calls": [{
        "id": "c1", "type": "function",
        "function": {"name": "get_order_status", "arguments": json.dumps({"order_id": oid})}}]}
    monkeypatch.setattr(ai_provider, "enabled", lambda: True)
    for text, source in [("Your order is placed.", "llm"), ("Arriving in 999 min.", "fallback")]:
        replies = iter([call, {"role": "assistant", "content": text}])
        monkeypatch.setattr(ai_provider, "chat", lambda *_: next(replies))
        assert ask(world, a["customers"][0], oid).json()["source"] == source
