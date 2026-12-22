import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from anki_dupe_embedder import assistant, providers
from anki_dupe_embedder.languages import OTHER, TAMIL
from anki_dupe_embedder.match import find_pairs, prepare
from anki_dupe_embedder.providers import Chat, Embedder, ProviderError
from anki_dupe_embedder.store import Store, embed_cached


@pytest.fixture
def server(monkeypatch):
    """Replies come from `server.replies`: a list, or a function of the body."""
    monkeypatch.setattr(providers.time, "sleep", lambda _: None)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            httpd.seen.append((self.path, dict(self.headers), body))
            r = httpd.replies
            status, data = r(body) if callable(r) else r.pop(0)
            payload = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    httpd.seen, httpd.replies = [], []
    httpd.url = f"http://127.0.0.1:{httpd.server_port}/v1"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def claude(server, **extra):
    return Chat({"provider": "anthropic", "api_key": "k", "base_url": server.url, **extra})


def message(answer, stop="end_turn"):
    return 200, {
        "stop_reason": stop,
        "content": [
            {"type": "thinking", "thinking": ""},
            {"type": "text", "text": json.dumps(answer)},
        ],
    }


def test_anthropic_request(server):
    server.replies = [message({"ok": 1})]
    assert claude(server, effort="low").ask("sys", "hi", {"type": "object"}) == {"ok": 1}
    path, headers, body = server.seen[0]
    assert path == "/v1/messages"
    assert headers["x-api-key"] == "k"
    assert headers["anthropic-version"]
    assert body["model"] == "claude-opus-5-6"
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"]["type"] == "json_schema"


def test_retries_when_overloaded_and_on_bad_schema(server):
    server.replies = [(529, {}), message({}, "schema_enforcement_failed"), message({"ok": 1})]
    assert claude(server).ask("s", "u", {}) == {"ok": 1}


def test_errors_are_readable_and_hide_the_key(server):
    server.replies = [(401, {"error": {"message": "invalid x-api-key"}})]
    with pytest.raises(ProviderError, match="invalid x-api-key"):
        claude(server).ask("s", "u", {})
    server.replies = [message({}, "refusal")]
    with pytest.raises(ProviderError, match="declined"):
        claude(server).ask("s", "u", {})


@pytest.mark.parametrize("provider, mode", [("openai", "json_schema"), ("deepseek", "json_object")])
def test_openai_style(server, provider, mode):
    server.replies = [(200, {"choices": [{"message": {"content": '{"ok": 1}'}}]})]
    chat = Chat({"provider": provider, "model": "m", "api_key": "k", "base_url": server.url})
    assert chat.ask("s", "u", {"type": "object"}) == {"ok": 1}
    path, headers, body = server.seen[0]
    assert path == "/v1/chat/completions"
    assert headers["Authorization"] == "Bearer k"
    assert body["response_format"]["type"] == mode


def test_missing_settings(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ProviderError, match="No API key"):
        Chat({"provider": "anthropic"})
    with pytest.raises(ProviderError, match="Set a model for openai"):
        Chat({"provider": "openai", "api_key": "k"})


def test_judge_ignores_unknown_ids_and_keeps_partial_results(server, monkeypatch):
    monkeypatch.setattr(assistant, "JUDGE_BATCH", 1)
    monkeypatch.setattr(assistant, "WORKERS", 1)
    entries = prepare([(1, "Nila", "Moon"), (2, "nila", "The moon"), (3, "Nilaa", "Moon")])
    pairs = find_pairs(entries)
    assert len(pairs) == 3
    good = {"id": 0, "verdict": "duplicate", "front": "Nila", "back": "Moon", "reason": "same"}
    server.replies = [
        message({"results": [good, {**good, "id": 9}]}),
        (400, {"error": {"message": "low credit"}}),
        message({"results": [good]}),
    ]
    answers, error = assistant.judge(claude(server), TAMIL, pairs)
    assert answers[pairs[0].ids]["verdict"] == "duplicate"
    assert "low credit" in error


def test_sweep_and_split(server):
    entries = prepare([(5, "Nila", "Moon"), (7, "Sandhiran", "Moon"), (9, "a / b", "one / two")])
    server.replies = [message({"groups": [{"ids": [1, 0, 44], "reason": "r"}]})]
    assert assistant.sweep(claude(server), TAMIL, entries)[0] == {(5, 7): "r"}
    parts = [{"front": "a", "back": "one"}, {"front": "b", "back": "two"}]
    server.replies = [
        message({"results": [{"id": 0, "split": True, "parts": parts, "reason": "r"}]})
    ]
    answer = assistant.split(claude(server), TAMIL, entries[2:])[0][9]
    assert answer["parts"] == [("a", "one"), ("b", "two")]


def test_embeddings_are_cached(server, tmp_path):
    def reply(body):
        rows = [{"index": i, "embedding": [3.0, 4.0]} for i in range(len(body["input"]))]
        return 200, {"data": rows[::-1]}

    server.replies = reply
    embedder = Embedder({"provider": "ollama", "base_url": server.url})
    path = tmp_path / "e.db"
    vectors = embed_cached(embedder, ["a", "b", "a"], path)
    assert [round(x, 3) for x in vectors[0]] == [0.6, 0.8]
    embed_cached(embedder, ["a", "b", "c"], path)
    assert [body["input"] for _, _, body in server.seen] == [["a", "b"], ["c"]]


def test_store_forgets_edited_cards(tmp_path):
    store = Store(tmp_path / "s.json")
    a, b = prepare([(1, "Nila", "Moon"), (2, "nila", "Moon")])
    store.put("kept", True, a, b)
    store.save()
    again = Store(tmp_path / "s.json")
    assert again.get("kept", b, a)
    b.back = "The moon"
    assert not again.get("kept", a, b)


def test_proofread_records_cards_that_are_fine(server):
    a, b, c = prepare([(1, "Nila", "Mooon"), (2, "Kadal", "Sea"), (3, "Vaanam", "Tree")])
    row = {"reason": "typo", "question": ""}
    server.replies = [
        message(
            {
                "results": [
                    {"id": 0, "front": "Nila", "back": "Moon", **row},
                    {"id": 1, "front": "Kadal", "back": "Sea", **row},
                    {"id": 2, "front": "Vaanam", "back": "Tree", "reason": "", "question": "Sky?"},
                ]
            }
        )
    ]
    prompt = assistant.proofread_prompt(TAMIL, ["Keep {braces} as they are."])
    request = [(a, {"nila": {"nila": 3, "nilaa": 1}}), (b, {}), (c, {})]
    answers, error = assistant.proofread(claude(server), prompt, request)
    assert not error
    assert answers[1]["back"] == "Moon"
    assert answers[2] == {}
    assert answers[3]["question"] == "Sky?"
    assert server.seen[0][2]["system"].endswith("- Keep {braces} as they are.")
    assert "[Weak verb]" in prompt
    sent = json.loads(server.seen[0][2]["messages"][0]["content"])
    assert "spellings" in sent[0] and "spellings" not in sent[1]


@pytest.mark.parametrize("language", [TAMIL, OTHER])
@pytest.mark.parametrize("name", ["_JUDGE", "_SWEEP", "_SPLIT", "_ROMANIZE", "_PROOFREAD"])
def test_prompts_are_filled_in(language, name):
    prompt = assistant._prompt(getattr(assistant, name), language)
    assert "{" not in prompt
    assert language.context in prompt
    assert ("Tamil" in prompt) == (language is TAMIL)
