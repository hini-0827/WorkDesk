import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from workdesk.core import updater  # noqa: E402


class UpdaterTests(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(updater.parse_version("v1.10.2"), (1, 10, 2))
        self.assertTrue(updater.is_newer("v1.2.0", "1.1.9"))
        self.assertTrue(updater.is_newer("1.10.0", "1.9.0"))
        self.assertFalse(updater.is_newer("v1.1", "1.1.0"))
        self.assertFalse(updater.is_newer("v1.0.0", "1.1.0"))
        self.assertFalse(updater.is_newer("latest", "1.0.0"))

    def test_parse_release(self):
        data = {"tag_name": "v1.2.0", "name": "업무데스크 v1.2.0", "body": "변경", "html_url": "https://x",
                "assets": [{"name": "notes.txt", "browser_download_url": "u1", "size": 1},
                           {"name": "WorkDesk.exe", "browser_download_url": "u2", "size": 2}]}
        info = updater.parse_release(data)
        self.assertEqual((info.version, info.asset_name, info.asset_url), ("1.2.0", "WorkDesk.exe", "u2"))
        self.assertIsNone(updater.parse_release(dict(data, prerelease=True)))
        self.assertIsNone(updater.parse_release(dict(data, tag_name="nightly")))

    def test_disabled_check(self):
        os.environ["WORKDESK_NO_UPDATE_CHECK"] = "1"
        try:
            self.assertIsNone(updater.check_latest("1.0.0"))
            self.assertEqual(updater.check_latest_status("1.0.0"), (None, False))   # 확인 못 함
        finally:
            del os.environ["WORKDESK_NO_UPDATE_CHECK"]

    def test_check_status(self):
        """새 버전 있음 / 최신 / 확인 실패 구분 (환경 설정의 버전 확인)."""
        from unittest import mock
        data = {"tag_name": "v9.0.0", "body": "n", "html_url": "p", "prerelease": False, "draft": False,
                "assets": [{"name": "WorkDesk.exe", "browser_download_url": "u", "size": 1}]}

        class _R:
            def __init__(self, d):
                import json
                self.b = json.dumps(d).encode()

            def read(self):
                return self.b

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        # 빌드 서버는 테스트 중 실제 확인을 끄려고 WORKDESK_NO_UPDATE_CHECK 를 켜 두므로, 이 테스트에서만 끈다
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("WORKDESK_NO_UPDATE_CHECK", None)
        with mock.patch.object(updater.urllib.request, "urlopen", lambda *a, **k: _R(data)):
            info, ok = updater.check_latest_status("1.0.0")
            self.assertTrue(ok and info.version == "9.0.0")
            self.assertEqual(updater.check_latest_status("9.0.0"), (None, True))      # 최신
        with mock.patch.object(updater.urllib.request, "urlopen", mock.Mock(side_effect=OSError("x"))):
            self.assertEqual(updater.check_latest_status("1.0.0"), (None, False))

        # API가 횟수 제한(403)으로 막히면 릴리스 웹 페이지 주소로 확인
        class _Page:
            def __init__(self, url, body=b""):
                self.url, self.body = url, body

            def geturl(self):
                return self.url

            def read(self):
                return self.body

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake(req, *a, **k):
            url = req.full_url if hasattr(req, "full_url") else req
            if "api.github.com" in url:
                raise updater.urllib.error.HTTPError(url, 403, "rate limit", {}, None)
            if url.endswith("/releases/latest"):
                return _Page("https://github.com/hini-0827/WorkDesk/releases/tag/v9.1.0")
            return _Page(url, "## OFFICE v9.1.0\n- 바뀜".encode())
        with mock.patch.object(updater.urllib.request, "urlopen", fake):
            info, ok = updater.check_latest_status("1.0.0")
            self.assertTrue(ok)
            self.assertEqual((info.version, info.tag, info.asset_name), ("9.1.0", "v9.1.0", "WorkDesk.exe"))
            self.assertTrue(info.asset_url.endswith("/releases/download/v9.1.0/WorkDesk.exe"))
            self.assertIn("바뀜", info.notes)
            self.assertEqual(updater.check_latest_status("9.1.0"), (None, True))

    def test_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src.exe"
            src.write_bytes(b"x" * 600_000)
            out = Path(tmp) / "out"
            out.mkdir()
            info = updater.ReleaseInfo("1.2.0", "v1.2.0", "", "", "", src.as_uri(), "WorkDesk.exe", 600_000)
            seen = []
            path = updater.download(info, out, progress=lambda d, t: seen.append(d))
            self.assertEqual(path.name, "WorkDesk_v1.2.0.exe")
            self.assertEqual(path.stat().st_size, 600_000)
            self.assertEqual(seen[-1], 600_000)
            self.assertIsNone(updater.download(info, out, cancelled=lambda: True))
            self.assertFalse(any(p.suffix == ".part" for p in out.iterdir()))

    def test_install_in_place(self):
        with tempfile.TemporaryDirectory() as tmp:
            cur = Path(tmp) / "WorkDesk.exe"
            cur.write_bytes(b"old")
            new = Path(tmp) / "dl" / "WorkDesk_v9.9.9.exe"
            new.parent.mkdir()
            new.write_bytes(b"new")
            out = updater.install_in_place(new, cur)
            self.assertEqual(out, cur)
            self.assertEqual(cur.read_bytes(), b"new")                     # 같은 자리에 새 버전
            self.assertFalse((Path(tmp) / "WorkDesk.exe.old").exists())    # 실행 파일 옆에 .old 안 남음
            self.assertFalse(new.exists())
            self.assertTrue(updater.leftover_old_files(cur))               # 임시 폴더에 잠시 보관
            # 예전 방식으로 옆에 남은 .old 도 함께 정리
            (Path(tmp) / "WorkDesk.exe.old").write_bytes(b"older")
            self.assertTrue(updater.cleanup_old(cur))
            self.assertEqual(updater.leftover_old_files(cur), [])
            # 실패하면 원래 파일로 되돌림
            with self.assertRaises(OSError):
                updater.install_in_place(Path(tmp) / "없는파일.exe", cur)
            self.assertEqual(cur.read_bytes(), b"new")
            updater.cleanup_old(cur)
            self.assertIsNone(updater.running_exe())                       # 소스 실행 시

    def test_restart_env_reset_flag_in_source(self):
        # 재시작 시 PyInstaller 임시 폴더를 공유하지 않도록 환경을 초기화하는지 (경고 창 방지)
        src = (Path(__file__).parent.parent / "workdesk" / "ui" / "update.py").read_text(encoding="utf-8")
        self.assertIn("PYINSTALLER_RESET_ENVIRONMENT", src)
        self.assertNotIn("QProcess.startDetached(str(installed)", src)


if __name__ == "__main__":
    unittest.main()
