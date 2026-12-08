"""주소 검색 (카카오 우편번호 서비스, t1.kakaocdn.net).

프로그램 안에 웹 브라우저를 넣으면 실행 파일이 매우 커지므로, 이 컴퓨터 안에서만 열리는 작은 웹 서버
(127.0.0.1, 임의 포트)를 잠시 띄우고 기본 브라우저로 검색 화면을 연다. 사용자가 주소를 고르면 그 결과
(우편번호·도로명/지번 주소)가 이 서버로 돌아와 프로그램에 입력된다. 결과를 받으면 서버는 닫힌다.
"""
from __future__ import annotations

import json
import queue
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

POSTCODE_SCRIPT = "https://t1.kakaocdn.net/mapjsapi/bundle/postcode/prod/postcode.v2.js"

PAGE = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8">
<title>업무데스크 - 주소 검색</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  html, body {{ margin: 0; height: 100%; font-family: 'Malgun Gothic', sans-serif; background: #FFFFFF; color: #444447; }}
  header {{ padding: 14px 18px; border-bottom: 1px solid #ECE7E5; }}
  header b {{ font-size: 17px; }}  header span {{ color: #636464; font-size: 13px; margin-left: 8px; }}
  #wrap {{ position: absolute; top: 56px; left: 0; right: 0; bottom: 0; }}
  .done {{ padding: 60px 24px; text-align: center; }}
  .done h2 {{ color: #8A5A58; }}
</style></head>
<body>
<header><b>주소 검색</b><span>도로명·건물명·지번으로 검색한 뒤 주소를 누르면 업무데스크에 우편번호와 주소가 입력됩니다.</span></header>
<div id="wrap"></div>
<script src="{script}"></script>
<script>
  function send(data) {{
    var addr = data.userSelectedType === 'R' ? data.roadAddress : data.jibunAddress;
    var extra = '';
    if (data.userSelectedType === 'R') {{
      if (data.bname !== '' && /[동|로|가]$/g.test(data.bname)) extra += data.bname;
      if (data.buildingName !== '' && data.apartment === 'Y') extra += (extra !== '' ? ', ' + data.buildingName : data.buildingName);
      if (extra !== '') addr += ' (' + extra + ')';
    }}
    fetch('/result?token={token}', {{method: 'POST', headers: {{'Content-Type': 'application/json'}},
      body: JSON.stringify({{zonecode: data.zonecode, address: addr, roadAddress: data.roadAddress,
                            jibunAddress: data.jibunAddress, buildingName: data.buildingName}})}})
      .then(function (r) {{
        if (!r.ok) {{ throw new Error('bad'); }}
        document.body.innerHTML = '<div class="done"><h2>주소가 입력되었습니다</h2>' +
          '<p>[' + data.zonecode + '] ' + addr + '</p><p>이 창은 자동으로 닫힙니다. 업무데스크에서 동·호수를 이어서 입력하세요.</p></div>';
        setTimeout(function () {{ window.close(); }}, 700);
      }})
      .catch(function () {{
        document.body.innerHTML = '<div class="done"><h2>업무데스크에 전달하지 못했습니다</h2>' +
          '<p>이 창을 닫고 업무데스크에서 ‘주소 검색’을 다시 눌러 주세요.</p></div>';
      }});
  }}
  var Postcode = (window.kakao && window.kakao.Postcode) || (window.daum && window.daum.Postcode);
  if (!Postcode) {{
    document.getElementById('wrap').innerHTML = '<div class="done"><h2>주소 검색을 불러오지 못했습니다</h2>' +
      '<p>인터넷 연결을 확인한 뒤 다시 시도해 주세요.</p></div>';
  }} else {{
    new Postcode({{ oncomplete: send, width: '100%', height: '100%' }})
      .embed(document.getElementById('wrap'), {{ autoClose: false }});
  }}
</script></body></html>
"""


class AddressSearchServer:
    """주소 검색 한 번을 위한 임시 로컬 서버."""

    def __init__(self):
        self.token = secrets.token_urlsafe(16)
        self.results: "queue.Queue[dict]" = queue.Queue()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):   # 콘솔 출력 없음
                pass

            def _send(self, code: int, body: bytes, ctype: str = "text/plain; charset=utf-8"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path in ("/", f"/?token={outer.token}"):
                    page = PAGE.format(script=POSTCODE_SCRIPT, token=outer.token).encode("utf-8")
                    self._send(200, page, "text/html; charset=utf-8")
                else:
                    self._send(404, b"not found")

            def do_POST(self):
                if self.path != f"/result?token={outer.token}":
                    self._send(403, b"forbidden")
                    return
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    data = json.loads(self.rfile.read(min(n, 20000)).decode("utf-8"))
                    result = {k: str(data.get(k, ""))[:300] for k in
                              ("zonecode", "address", "roadAddress", "jibunAddress", "buildingName")}
                except (ValueError, OSError):
                    self._send(400, b"bad request")
                    return
                outer.results.put(result)
                self._send(200, b"ok")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}/?token={self.token}"

    def start(self) -> "AddressSearchServer":
        self.thread.start()
        return self

    def poll(self) -> Optional[dict]:
        try:
            return self.results.get_nowait()
        except queue.Empty:
            return None

    def stop(self) -> None:
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except OSError:
            pass
