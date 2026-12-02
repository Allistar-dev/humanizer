import dataclasses
import json

from humanizer.bank import Bank, ingest_directory
from humanizer.fetch import clean_text, fetch_gutenberg, fetch_starter, zip_bytes_for_tests

from .conftest import FANTASY_TEXT

GUTENBERG_RAW = (
    "The Project Gutenberg eBook of Test\r\n\r\nTitle: Test Book\r\n\r\n"
    "*** START OF THE PROJECT GUTENBERG EBOOK TEST BOOK ***\r\n\r\n"
    "CHAPTER I\r\n\r\n"
    "The knight rode out at dawn, and the road was long\r\nand the weather was cold, and nobody\r\nspoke of it.\r\n\r\n"
    "Roses are red\r\nViolets are blue\r\nSugar is sweet\r\nAnd so are you\r\n\r\n"
    "He said it\u2014and meant it.\r\n\r\n"
    "*** END OF THE PROJECT GUTENBERG EBOOK TEST BOOK ***\r\nLicense text follows.\r\n"
)


def test_clean_text_strips_boilerplate_unwraps_and_drops_verse():
    out = clean_text(GUTENBERG_RAW)
    assert "Project Gutenberg" not in out
    assert "License text" not in out
    assert "The knight rode out at dawn, and the road was long and the weather was cold, and nobody spoke of it." in out
    assert "Roses are red" not in out
    assert "\u2014" not in out
    assert "He said it, and meant it." in out


def test_clean_text_keeps_play_lines():
    raw = "Macbeth. If it were done\nwhen 'tis done\nthen 'twere well\nit were done quickly.\n"
    assert "If it were done when 'tis done then 'twere well it were done quickly." in clean_text(raw, kind="play")


class FakeResponse:
    def __init__(self, status=200, content=b""):
        self.status_code = status
        self.content = content

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeSession:
    def __init__(self, routes):
        self.routes = routes
        self.requests = []
        self.headers = {}

    def get(self, url, timeout=0):
        self.requests.append(url)
        for key, resp in self.routes.items():
            if key in url:
                return resp
        return FakeResponse(404)


def with_manifest(settings, tmp_path, manifest):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return dataclasses.replace(settings, manifest_path=path)


def test_fetch_starter_reads_only_expected_members_and_ingests(settings, tmp_path):
    zbytes = zip_bytes_for_tests({"gutenberg/book.txt": FANTASY_TEXT, "../evil.txt": "nope", "gutenberg/extra.txt": "x"})
    manifest = {"starter": {"url": "https://example.test/g.zip", "license": "PD", "files": {
        "gutenberg/book.txt": {"title": "Book", "author": "A", "genre": "heroic_fantasy", "kind": "prose"}}}}
    s = with_manifest(settings, tmp_path, manifest)
    written = fetch_starter(s, session=FakeSession({"g.zip": FakeResponse(200, zbytes)}))
    assert [p.name for p in written] == ["book.txt"]
    assert not (s.raw_dir / "evil.txt").exists()
    bank = Bank(s.db_path)
    res = ingest_directory(bank, s.raw_dir, clean_text)
    assert res and res[0]["status"] == "added"
    assert bank.stats()["genres"]["heroic_fantasy"]["documents"] == 1


def test_fetch_gutenberg_skips_wrong_title_and_stops_when_blocked(settings, tmp_path):
    body = ("Title: Something Else Entirely\n\n*** START OF THE PROJECT GUTENBERG EBOOK X ***\n" + FANTASY_TEXT).encode()
    manifest = {"gutenberg": {"license": "PD", "books": [
        {"id": 1, "title": "Right Book", "author": "A", "genre": "adventure", "kind": "prose", "expect": "Right Book"},
        {"id": 2, "title": "Other Book", "author": "B", "genre": "adventure", "kind": "prose"},
    ]}}
    s = with_manifest(settings, tmp_path, manifest)
    logs = []
    sess = FakeSession({"/1/": FakeResponse(200, body), "/2/": FakeResponse(403)})
    written = fetch_gutenberg(s, delay=0, log=logs.append, session=sess)
    assert written == []
    assert any("expected" in line for line in logs)
    assert any("blocked" in line for line in logs)


def test_fetch_gutenberg_stops_on_server_error(settings, tmp_path):
    manifest = {"gutenberg": {"license": "PD", "books": [
        {"id": 1, "title": "First Book", "author": "A", "genre": "adventure", "kind": "prose"},
        {"id": 2, "title": "Second Book", "author": "B", "genre": "adventure", "kind": "prose"},
    ]}}
    s = with_manifest(settings, tmp_path, manifest)
    logs = []
    sess = FakeSession({"/1/": FakeResponse(503), "/2/": FakeResponse(200, b"x" * 5000)})
    written = fetch_gutenberg(s, delay=0, log=logs.append, session=sess)
    assert written == []
    assert len(sess.requests) == 1
    assert not any("/2/" in url for url in sess.requests)
    assert logs == ["Project Gutenberg returned 503 (server unavailable). Nothing was changed. Try again later."]


def test_fetch_gutenberg_saves_good_book_with_sidecar(settings, tmp_path):
    body = ("Title: Right Book\n\n*** START OF THE PROJECT GUTENBERG EBOOK X ***\n" + FANTASY_TEXT).encode()
    manifest = {"gutenberg": {"license": "PD", "books": [
        {"id": 7, "title": "Right Book", "author": "A", "genre": "adventure", "kind": "prose", "expect": "Right Book"}]}}
    s = with_manifest(settings, tmp_path, manifest)
    written = fetch_gutenberg(s, delay=0, log=lambda *_: None, session=FakeSession({"/7/": FakeResponse(200, body)}))
    assert len(written) == 1
    meta = json.loads(written[0].with_suffix(".json").read_text(encoding="utf-8"))
    assert meta["title"] == "Right Book" and meta["gutenberg_id"] == 7
