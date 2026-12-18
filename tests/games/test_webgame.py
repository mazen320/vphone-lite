import gzip
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import webgame


class WebGameTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for ext in webgame.TYPES:
            data = (ext + " contents").encode()
            if ext != "loader.js":
                ext += ".unityweb"
                data = gzip.compress(data)
            (self.root / ("local." + ext)).write_bytes(data)

    def server(self):
        http = webgame.serve(self.root, 0)
        self.addCleanup(http.server_close)
        t = threading.Thread(target=http.serve_forever, args=(.01,), daemon=True)
        t.start()
        self.addCleanup(t.join, 2)
        self.addCleanup(http.shutdown)
        self.port = http.server_port
        self.host = "10.0.2.2:" + str(self.port)
        self.assertEqual(http.server_address, ("127.0.0.1", self.port))

    def request(self, route, host=None, body=None, origin=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=4)
        try:
            headers = {"Host": host or self.host}
            if origin is not None:
                headers["Origin"] = origin
            conn.request("POST" if body is not None else "GET", route, body, headers)
            resp = conn.getresponse()
            return resp.status, resp.headers, resp.read()
        finally:
            conn.close()

    def test_loopback_only_game_and_headers(self):
        self.server()
        status, headers, data = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn(b"createUnityInstance", data)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        for ext, mime in webgame.TYPES.items():
            status, headers, data = self.request("/" + ext)
            self.assertEqual(status, 200)
            self.assertEqual(headers["Content-Type"], mime)
            self.assertEqual(int(headers["Content-Length"]), len(data))
            if ext != "loader.js":
                self.assertEqual(headers["Content-Encoding"], "gzip")
                data = gzip.decompress(data)
            self.assertEqual(data, (ext + " contents").encode())

    def test_only_explicit_routes_and_hosts(self):
        (self.root / "other.txt").write_text("other", encoding="ascii")
        self.server()
        for route in ("/other.txt", "/../other.txt", "/%2e%2e/", "/event", "/local.loader.js", "/?secret"):
            self.assertEqual(self.request(route)[0], 404)
        self.assertEqual(self.request("/", "other.invalid")[0], 404)

    def test_event_origin_and_limits(self):
        self.server()
        same = "http://" + self.host
        data = '["start",100]'
        for origin in (None, "null", "http://other.invalid"):
            self.assertEqual(self.request("/event", body=data, origin=origin)[0], 403)
        with patch("builtins.print") as log:
            for bad in ("{}", "[]", "!", '["start","text"]', '["bad",0]', '["start",true]',
                        '["start",NaN]', '["start",-1]', '["start",1e500]', "x" * 513):
                self.assertEqual(self.request("/event", body=bad, origin=same)[0], 400)
            log.assert_not_called()
            self.assertEqual(self.request("/event", body=data, origin=same)[0], 204)
            self.assertEqual(json.loads(log.call_args.args[0])[1:], ["start", 100])

    def test_small_rejected_posts_finish_the_response_before_closing(self):
        import io
        from unittest.mock import Mock
        for length, origin, status in [(10, "null", 403), (513, "http://localhost", 400),
                                       (8192, "http://localhost", 400)]:
            handler = object.__new__(webgame.Game)
            handler.server = Mock(hosts={"localhost"})
            handler.path = "/event"
            handler.headers = {"Host": "localhost", "Origin": origin, "Content-Length": str(length)}
            handler.connection = Mock()
            handler.rfile = io.BytesIO(b"x" * length)
            handler.reply = Mock(side_effect=lambda code: self.assertEqual(handler.rfile.tell(), 0))
            with patch.object(webgame, "event") as parse:
                handler.do_POST()
                parse.assert_not_called()
            handler.reply.assert_called_once_with(status)
            self.assertEqual(handler.rfile.tell(), min(length, 4096))
            handler.connection.settimeout.assert_called_once_with(0.25)
            self.assertTrue(handler.close_connection)

    def test_timeout_after_rejection_keeps_the_original_response(self):
        from unittest.mock import Mock
        handler = object.__new__(webgame.Game)
        handler.connection = Mock()
        handler.rfile = Mock()
        handler.rfile.read1.side_effect = TimeoutError
        handler.reply = Mock()
        handler.reject_post(403)
        handler.reply.assert_called_once_with(403)
        handler.rfile.read1.assert_called_once_with(4096)

    def test_missing_or_mixed_build(self):
        (self.root / "local.data.unityweb").unlink()
        with self.assertRaises(ValueError):
            webgame.assets(self.root)
        (self.root / "local.data").write_bytes(b"other")
        (self.root / "other.loader.js").write_bytes(b"other")
        with self.assertRaises(ValueError):
            webgame.assets(self.root)

    def test_unknown_compression(self):
        (self.root / "local.data.unityweb").write_bytes(b"unknown")
        with self.assertRaises(ValueError):
            webgame.assets(self.root)

    def test_no_ambiguous_variants(self):
        (self.root / "local.wasm").write_bytes(b"other")
        with self.assertRaises(ValueError):
            webgame.assets(self.root)

    def test_exclusive_bind(self):
        self.server()
        with self.assertRaises(OSError):
            with webgame.serve(self.root, self.port):
                self.fail("Second server bound an occupied port")


if __name__ == "__main__":
    unittest.main()
