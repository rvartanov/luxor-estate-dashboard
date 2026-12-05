"""Start the loopback-only LED fixture viewer."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from dashboard import page
from model import ROOT, load_demo


def handler():
    estate, rows = load_demo()
    routes = {
        "/style.css": ("text/css", (ROOT / "src/style.css").read_bytes()),
        "/hotel-luxor.png": ("image/png", (ROOT / "assets/hotel-luxor.png").read_bytes()),
    }
    for lang in ("en", "nl"):
        routes["/" + lang] = ("text/html; charset=utf-8", page(lang, estate, rows).encode())
    routes["/"] = routes["/en"]

    class Viewer(BaseHTTPRequestHandler):
        def do_GET(self):
            self.serve(True)

        def do_HEAD(self):
            self.serve(False)

        def serve(self, body):
            entry = routes.get(self.path)
            if entry is None:
                self.send_error(404)
                return
            mime, data = entry
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            if body:
                self.wfile.write(data)

        def log_message(self, format, *args):
            pass

    return Viewer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765, help="Local port (0 selects a free port)")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("port must be 0–65535")
    try:
        with ThreadingHTTPServer(("127.0.0.1", args.port), handler()) as server:
            print(f"LED · http://127.0.0.1:{server.server_port}/", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        parser.exit(1, f"LED: {exc}\n")


if __name__ == "__main__":
    main()
