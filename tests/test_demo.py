from contextlib import redirect_stdout
from html.parser import HTMLParser
import io
import os
import socket
import subprocess
import sys
import unittest
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
from model import CATEGORY, inventory, load_demo
from serve import handler, main


class ObservationTests(unittest.TestCase):
    def test_inventory(self):
        estate, rows = load_demo()
        self.assertEqual({CATEGORY[r["type"]] for r, _, _ in rows}, {"ai", "services", "hardware"})
        self.assertEqual([state for _, state, _ in rows], ["healthy", "failed", "degraded", "stale", "unknown"])
        self.assertIsNone(rows[-1][2])

    def test_contract(self):
        estate, rows = load_demo()
        record = rows[0][2]
        for changes in ({"schema_version": 2}, {"observed_at": "bad"}, {"fresh_for_seconds": 0},
                        {"observed_at": "2026-01-02T00:00:00Z"}, {"estate_id": "other"},
                        {"status": "unsupported"}, {"summary_nl": None}, {"depends_on": ["missing"]}):
            with self.subTest(changes=changes):
                self.assertEqual(inventory(estate, [dict(record, **changes)])[0][1:], ("unknown", None))
        self.assertEqual(inventory(estate, [record, record])[0][1:], ("unknown", None))
        self.assertEqual(inventory(estate, [dict(record, fresh_for_seconds=120)])[0][1], "stale")


class EntryTests(unittest.TestCase):
    def test_default_startup(self):
        with patch("sys.argv", ["serve.py"]), patch("serve.ThreadingHTTPServer") as server:
            with redirect_stdout(io.StringIO()):
                main()
            self.assertEqual(server.call_args.args[0], ("127.0.0.1", 8765))
            server.return_value.__enter__.return_value.serve_forever.assert_called_once()

    def test_public_pages(self):
        viewer = handler()

        class Stream:
            def __init__(self, method, path):
                self.input = io.BytesIO(f"{method} {path} HTTP/1.0\r\n\r\n".encode())
                self.output = io.BytesIO()

            def makefile(self, mode, buffering):
                return self.input

            def sendall(self, data):
                self.output.write(data)

        def request(method, path, status):
            stream = Stream(method, path)
            viewer(stream, ("127.0.0.1", 1), None)
            headers, body = stream.output.getvalue().split(b"\r\n\r\n", 1)
            self.assertEqual(int(headers.split()[1]), status)
            return body

        en = request("GET", "/", 200).decode()
        self.assertEqual(en, request("GET", "/en", 200).decode())
        nl = request("GET", "/nl", 200).decode()
        for html, words in [(en, ("Reception", "Failed", "Degraded", "Stale", "Unknown", "Healthy",
                                   "Services &amp; apps", "Hardware &amp; network", "Access &amp; audit")),
                            (nl, ("Receptie", "Mislukt", "Verminderd", "Verouderd", "Onbekend", "Gezond",
                                   "Diensten en apps", "Hardware en netwerk", "Toegang en audit"))]:
            for word in (*words, "AI", "Laddy", "Secrets Service", "Simple A2A Hub"):
                self.assertIn(word, html)
            self.assertLess(html.index('id="attention"'), html.index('id="inventory"'))
        class Markup(HTMLParser):
            def __init__(self):
                super().__init__()
                self.tags = []

            def handle_starttag(self, tag, attrs):
                self.tags.append((tag, dict(attrs)))

        for lang, html in (("en", en), ("nl", nl)):
            parser = Markup()
            parser.feed(html)
            ids = [a["id"] for _, a in parser.tags if "id" in a]
            self.assertEqual(len(ids), len(set(ids)))
            self.assertIn(("html", {"lang": lang}), parser.tags)
            for tag, attrs in parser.tags:
                if tag == "a" and attrs["href"].startswith("#"):
                    self.assertIn(attrs["href"][1:], ids)
            links = [a for tag, a in parser.tags if tag == "a"]
            self.assertEqual(links[0]["href"], "#main")
            self.assertIn("width=device-width", next(a["content"] for tag, a in parser.tags
                                                     if a.get("name") == "viewport"))
        self.assertEqual(request("GET", "/hotel-luxor.png", 200), (SRC.parent/"assets/hotel-luxor.png").read_bytes())
        self.assertTrue(request("GET", "/style.css", 200))
        self.assertFalse(request("HEAD", "/", 200))
        request("POST", "/", 501)
        request("GET", "/examples/estate.json", 404)

    def test_entry(self):
        try:
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
        except PermissionError as exc:
            self.skipTest(f"loopback unavailable: {exc}")

        with TemporaryDirectory() as cwd, subprocess.Popen(
            [sys.executable, "-B", str(SRC / "serve.py"), "--port", "0"], cwd=cwd,
            stdout=subprocess.PIPE, text=True, env={**os.environ, "PYTHONNOUSERSITE": "1"}
        ) as process:
            try:
                startup = process.stdout.readline()
                self.assertTrue(startup.startswith("LED · http://"), startup)
                url = urlsplit(startup.strip().split()[-1])
                self.assertEqual(url.hostname, "127.0.0.1")
                conn = HTTPConnection(url.hostname, url.port, timeout=4)
                def request(method, path, status):
                    conn.request(method, path)
                    response = conn.getresponse()
                    self.assertEqual(response.status, status)
                    return response.read()
                self.assertIn(b"Reception", request("GET", "/", 200))
                conn.close()
            finally:
                process.terminate()


if __name__ == "__main__":
    unittest.main()
