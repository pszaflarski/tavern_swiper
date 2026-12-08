#!/usr/bin/env python3
"""server.py — Simple HTTP server and CORS-bypassing proxy for Tavern Swiper Image Tester.

Usage:
    python3 server.py [port]
    Default port: 3000

Features:
    - Serves index.html and static assets with correct MIME types
    - Provides /api/proxy (GET and POST) to transparently forward requests to Cloud Run
      bypassing browser CORS, extension blocking, or mixed-content policies
"""

import http.server
import json
import os
import socketserver
import sys
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlparse

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
DIRECTORY = os.path.dirname(os.path.abspath(__file__))


class TesterHTTPRequestHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=DIRECTORY, **kwargs)

    def end_headers(self):
        # Enable permissive CORS for local testing
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS, HEAD")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(200)
        self.end_headers()

    def do_GET(self):
        if self.path.startswith("/api/proxy"):
            query = parse_qs(urlparse(self.path).query)
            target_url = query.get("url", [None])[0]

            if not target_url:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "Missing ?url= parameter in /api/proxy"}')
                return

            auth_header = self.headers.get("Authorization")
            req = urllib.request.Request(
                target_url,
                headers={
                    **({"Authorization": auth_header} if auth_header else {}),
                    "User-Agent": "TavernSwiperImageTester/1.0",
                },
                method="GET",
            )

            try:
                with urllib.request.urlopen(req, timeout=60) as response:
                    res_body = response.read()
                    self.send_response(response.status)
                    self.send_header("Content-Type", response.headers.get("Content-Type", "application/json"))
                    self.end_headers()
                    self.wfile.write(res_body)
            except urllib.error.HTTPError as e:
                err_body = e.read()
                self.send_response(e.code)
                self.send_header("Content-Type", e.headers.get("Content-Type", "application/json"))
                self.end_headers()
                self.wfile.write(err_body)
            except Exception as e:
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(e)}).encode())
            return

        super().do_GET()

    def do_POST(self):
        # Optional local proxy route: /api/proxy?url=<target_url>
        if self.path.startswith("/api/proxy"):
            query = parse_qs(urlparse(self.path).query)
            target_url = query.get("url", [None])[0]

            if not target_url:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "Missing ?url= parameter in /api/proxy"}')
                return

            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length)

            auth_header = self.headers.get("Authorization")
            content_type = self.headers.get("Content-Type", "application/json")

            req = urllib.request.Request(
                target_url,
                data=body,
                headers={
                    "Content-Type": content_type,
                    **({"Authorization": auth_header} if auth_header else {}),
                    "User-Agent": "TavernSwiperImageTester/1.0",
                },
                method="POST",
            )

            try:
                with urllib.request.urlopen(req, timeout=600) as response:
                    res_body = response.read()
                    self.send_response(response.status)
                    self.send_header("Content-Type", response.headers.get("Content-Type", "application/json"))
                    self.end_headers()
                    self.wfile.write(res_body)
            except urllib.error.HTTPError as e:
                err_body = e.read()
                self.send_response(e.code)
                self.send_header("Content-Type", e.headers.get("Content-Type", "application/json"))
                self.end_headers()
                self.wfile.write(err_body)
            except Exception as e:
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(e)}).encode())
            return

        super().do_POST()


def main():
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("", PORT), TesterHTTPRequestHandler) as httpd:
        print(f"================================================================")
        print(f"⚔️  Tavern Swiper — Image Container Tester")
        print(f"================================================================")
        print(f" Serving live at:   http://localhost:{PORT}")
        print(f" Local directory:   {DIRECTORY}")
        print(f" Proxy support:     GET/POST on /api/proxy?url=...")
        print(f" Press Ctrl+C to stop.")
        print(f"================================================================")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nShutting down server.")


if __name__ == "__main__":
    main()
