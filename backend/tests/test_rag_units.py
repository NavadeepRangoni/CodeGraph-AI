"""Redaction, chunking and keyword search."""

import time

from app.analysis.python_analyzer import analyze_python
from app.rag.chunker import chunk_file
from app.rag.keyword import KeywordIndex, query_terms, tokenize
from app.rag.redaction import MASK, redact

CODE = '''import os

class Service:
    retries = 3

    def login(self, user):
        return check(user)


def check(user):
    return bool(user)
'''


def chunks_for(source: str, path: str = "a.py", limit: int = 700):
    return chunk_file(path, "Python", source, analyze_python(path, source), limit)[0]


def test_chunks_follow_functions_and_classes() -> None:
    found = {(c.kind, c.symbol): c for c in chunks_for(CODE)}

    login = found[("method", "Service.login")]
    assert (login.start_line, login.end_line) == (6, 7)
    assert login.node_id == "function:a.py::Service.login"
    assert found[("class", "Service")].node_id == "class:a.py::Service"
    assert found[("function", "check")].text.startswith("def check")
    assert found[("block", None)].node_id == "file:a.py"


def test_chunk_lines_match_the_file() -> None:
    source = CODE.replace("\n", "\r\n")
    lines = CODE.split("\n")

    for chunk in chunks_for(source):
        assert chunk.text == "\n".join(lines[chunk.start_line - 1:chunk.end_line])


def test_decorators_stay_with_their_function() -> None:
    source = "app = object()\n\n@app.post('/api/login')\ndef login():\n    pass\n"

    login = next(c for c in chunks_for(source) if c.symbol == "login")

    assert login.start_line == 3 and "/api/login" in login.text


def test_long_functions_are_split_with_overlap() -> None:
    body = "".join(f"    value_{i} = {i}\n" for i in range(200))
    pieces = chunks_for("def big():\n" + body, limit=300)

    assert len(pieces) > 5
    assert all(len(c.text) <= 300 for c in pieces)
    assert all(b.start_line <= a.end_line + 1 and b.start_line > a.start_line
               for a, b in zip(pieces, pieces[1:]))
    assert pieces[-1].end_line == 201


def test_long_lines_and_hostile_files_stay_bounded() -> None:
    long_line = chunk_file(
        "a.txt", None, "".join(map(str, range(20_000))), None, 500)[0]
    assert len(long_line) == 20 and all(len(c.text) <= 500 for c in long_line)

    many, cut = chunk_file("a.md", None, ("word " * 90 + "\n") * 5000, None, 500)
    assert cut and len(many) == 500

    started = time.monotonic()
    nested = "".join(" " * i + f"def f{i}():\n" for i in range(60)) + " " * 60 + "pass\n"
    assert len(chunks_for(nested * 20)) < 200
    assert time.monotonic() - started < 10


def test_secrets_are_masked_without_moving_lines() -> None:
    source = '''PASSWORD = "hunter2-value"
config = {"api_key": 'abc123def456'}
url = "postgres://admin:s3cr3t@db.local/app"
headers = {"Authorization": "Bearer abcdefghijklmnopqrstuvwx"}
token: str = "tok_value_1"
key = "sk-abcdefghijklmnopqrstuvwxyz"
if password == "letmein": pass
'''
    cleaned = redact(source, is_code=True)

    for secret in ("hunter2", "abc123def456", "s3cr3t", "abcdefghijklmnop",
                   "tok_value_1", "letmein"):
        assert secret not in cleaned
    assert cleaned.count("\n") == source.count("\n") and MASK in cleaned


def test_configuration_values_are_masked_but_code_is_kept() -> None:
    config = "spring.datasource.password=s3cr3t\n  api_key: abc123\nname: shop\n"
    assert redact(config, is_code=False) == (
        f"spring.datasource.password={MASK}\n  api_key: {MASK}\nname: shop\n")

    code = "token = request.headers.get(name)\npassword = form.password\n"
    assert redact(code, is_code=True) == code


def test_redaction_is_fast_on_awkward_input() -> None:
    started = time.monotonic()
    for text in ("password" * 100_000, "a://" * 200_000, 'secret="' + "\\" * 500_000,
                 "eyJ" + "a" * 500_000, ("token" + " " * 50) * 10_000,
                 "passwordpasswordpassword\n" * 20_000):
        redact(text, is_code=False)
    assert time.monotonic() - started < 15


def test_tokens_split_compound_names() -> None:
    assert tokenize("handleLogin find_user HTTPServer") == [
        "handle", "login", "handlelogin", "find", "user", "http", "server", "httpserver"]
    assert query_terms("Explain what happens when I click the Login button") == [
        "click", "login", "button"]


def test_keyword_search_ranks_rare_words_higher() -> None:
    index = KeywordIndex([("a", "def login(user): pass"), ("b", "def logout(user): pass"),
                          ("c", "user user user")])

    results = index.search("login user", 3)

    assert results[0][0] == "a" and set(results[0][2]) == {"login", "user"}
    assert index.search("nothing", 3) == []
