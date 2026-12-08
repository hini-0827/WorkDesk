import json
import os
import sys
import unittest
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from workdesk.core.address_search import AddressSearchServer  # noqa: E402


class AddressSearchTests(unittest.TestCase):
    def test_page_and_result_roundtrip(self):
        srv = AddressSearchServer().start()
        try:
            html = urllib.request.urlopen(srv.url, timeout=5).read().decode("utf-8")
            self.assertIn("t1.kakaocdn.net/mapjsapi/bundle/postcode/prod/postcode.v2.js", html)
            self.assertIn("kakao.Postcode", html)
            self.assertIn(srv.token, html)
            body = json.dumps({"zonecode": "06236", "address": "서울 강남구 테헤란로 1 (역삼동)",
                               "roadAddress": "서울 강남구 테헤란로 1"}).encode()
            port = srv.httpd.server_address[1]
            bad = urllib.request.Request(f"http://127.0.0.1:{port}/result?token=wrong", data=body, method="POST")
            with self.assertRaises(Exception):
                urllib.request.urlopen(bad, timeout=5)                 # 다른 곳에서 보낸 값은 거부
            self.assertIsNone(srv.poll())
            ok = urllib.request.Request(f"http://127.0.0.1:{port}/result?token={srv.token}", data=body,
                                        method="POST", headers={"Content-Type": "application/json"})
            self.assertEqual(urllib.request.urlopen(ok, timeout=5).read(), b"ok")
            res = srv.poll()
            self.assertEqual((res["zonecode"], res["address"]), ("06236", "서울 강남구 테헤란로 1 (역삼동)"))
        finally:
            srv.stop()


if __name__ == "__main__":
    unittest.main()
