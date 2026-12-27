"""本机外观、素材隔离、会话校验与导出回归，使用项目自带的图标作样本。"""

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.server.api import AppContext, TOKEN_HEADER, create_app
from tools.test_upgrade import TemporaryLibrary

ROOT = Path(__file__).resolve().parents[1]
PNG = (ROOT / "app" / "web" / "icon.png").read_bytes()
ART = "/api/ui/artwork"


BUILTIN = ["nitsa", "yiluoyi", "blackbird", "nanally", "akane", "mintcat"]


class ArtworkCases(TemporaryLibrary):
    def setUp(self):
        super().setUp()
        data_dir = patch("app.server.artwork.paths.data_dir", return_value=self.folder)
        data_dir.start()
        self.addCleanup(data_dir.stop)
        with patch("app.server.api.KnowledgeBase", return_value=self.kb), patch(
                "app.server.api.Config", return_value=self.config):
            ctx = AppContext()
        self.addCleanup(ctx.library.close)
        self.client = TestClient(create_app(ctx), base_url="http://localhost")
        self.addCleanup(self.client.close)
        self.auth = {TOKEN_HEADER: ctx.token}

    def upload(self, slot, raw=PNG, media="image/png"):
        return self.client.post(ART + "/" + slot, content=raw, headers={"Content-Type": media, **self.auth})

    def test_wallpaper_validation_and_atomic_rollback(self):
        route = "/api/ui/wallpaper"
        png = self.folder / "wallpaper.png"
        gif = self.folder / "wallpaper.gif"
        tiny = (b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff,"
                b"\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;")

        def upload(data, mime="image/png"):
            return self.client.post(route, content=data, headers={"Content-Type": mime, **self.auth})

        self.assertEqual(upload(PNG).status_code, 200)
        for raw, media in ((b"not an image", "image/png"), (PNG, "image/webp"), (PNG[:64], "image/png"),
                           (tiny[:12], "image/gif"), (b"RIFF\x00\x00\x00\x00WEBP", "image/webp")):
            self.assertEqual(upload(raw, media).status_code, 400)
            self.assertEqual(png.read_bytes(), PNG)
        with patch.object(Path, "replace", side_effect=OSError("disk")):
            self.assertEqual(upload(tiny, "image/gif").status_code, 500)
        with patch("app.config._atomic_write", side_effect=OSError("config")):
            self.assertEqual(upload(tiny, "image/gif").status_code, 500)
        self.assertFalse(gif.exists())
        self.assertEqual(self.client.get(route, headers=self.auth).content, PNG)
        self.assertEqual(upload(tiny, "image/gif").status_code, 200)
        self.assertFalse(png.exists())
        self.assertEqual(gif.read_bytes(), tiny)
        self.assertEqual(self.client.get(route, headers=self.auth).content, tiny)
        with patch.object(Path, "is_symlink", lambda path: path == gif):
            self.assertEqual(self.client.get(route, headers=self.auth).status_code, 400)
            self.assertEqual(upload(tiny, "image/gif").status_code, 400)
            self.assertEqual(self.client.delete(route, headers=self.auth).status_code, 200)
        self.assertEqual(gif.read_bytes(), tiny)
        self.assertFalse(any(p.name.startswith("tmp") for p in self.folder.iterdir()))

    def test_auth_and_private_delivery(self):
        self.assertEqual(self.client.get(ART).status_code, 403)
        self.assertEqual(self.upload("avatar").status_code, 200)
        for verb in ("get", "post", "delete"):
            self.assertEqual(getattr(self.client, verb)(ART + "/avatar").status_code, 403)
        response = self.client.get(ART + "/avatar", headers=self.auth)
        self.assertEqual(response.content, PNG)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual(response.headers["content-type"], "image/png")
        self.assertEqual(self.client.get("/avatar.png").status_code, 404)
        self.assertEqual(self.client.get("/cover.png").status_code, 404)
        self.assertEqual(self.client.get("/icon.png").content, PNG)
        for removed in ("harbour", "train", "station"):
            self.assertEqual(self.client.get(f"/{removed}.png").status_code, 404)
        for scene in BUILTIN:
            response = self.client.get(f"/{scene}.png")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["content-type"], "image/png")
            self.assertEqual(response.content, (ROOT / "app" / "web" / f"{scene}.png").read_bytes())

    def test_import_clear_and_toggles_are_independent(self):
        self.client.headers.update(self.auth)
        self.assertEqual(self.client.get(ART).json(), {"avatar": False, "cover": False, "portraits": BUILTIN})
        self.assertEqual(self.client.get(ART + "/avatar").status_code, 404)
        for name in ("avatar", "cover"):
            self.assertTrue(self.upload(name).json()["ok"])
        ui = {"vivid": False, "avatar_enabled": False, "theme": "light", "scene": "nitsa", "scene_background": True}
        result = self.client.post("/api/config", json={"ui": ui}).json()["config"]["ui"]
        self.assertEqual({key: result[key] for key in ui}, ui)
        self.assertEqual(self.client.get(ART).json(), {"avatar": True, "cover": True, "portraits": BUILTIN})
        for _ in range(2):
            self.assertTrue(self.client.delete(ART + "/cover").json()["ok"])
        self.assertEqual(self.client.get(ART).json(), {"avatar": True, "cover": False, "portraits": BUILTIN})
        self.assertFalse((self.folder / "artwork" / "cover.png").exists())
        archive = self.client.get("/api/kb/export")
        self.assertEqual(archive.status_code, 200)
        self.assertNotIn(b"avatar.png", archive.content)
        self.assertNotIn(b"iVBORw0KGgo", archive.content)

    def test_new_covers_are_read_only_and_separate_from_the_logo(self):
        folder = self.folder / "artwork"
        folder.mkdir()
        keys = ["blackbird", "akane", "mintcat"]
        for key in keys:
            (folder / f"{key}.png").write_bytes(PNG)
            self.assertEqual(self.client.get(f"{ART}/{key}").status_code, 403)
        self.client.headers.update(self.auth)
        self.assertEqual(self.client.get(ART).json(), {"avatar": False, "cover": False, "portraits": BUILTIN})
        for key in keys:
            self.assertEqual(self.client.get(f"{ART}/{key}").content, PNG)
            self.assertEqual(self.upload(key).status_code, 404)
            self.assertEqual(self.client.delete(f"{ART}/{key}").status_code, 404)
            self.assertEqual((folder / f"{key}.png").read_bytes(), PNG)
        self.assertEqual(self.client.get(ART + "/avatar").status_code, 404)

    def test_portraits_are_optional_private_read_only_files(self):
        folder = self.folder / "artwork"
        folder.mkdir()
        for name in ("jiuyuan", "other", "sakiri"):
            (folder / f"{name}.png").write_bytes(PNG)
        self.assertEqual(self.client.get(ART + "/jiuyuan").status_code, 403)
        self.client.headers.update(self.auth)
        self.assertEqual(self.client.get(ART).json()["portraits"], [*BUILTIN, "jiuyuan", "sakiri"])
        self.assertEqual(self.client.get(ART + "/jiuyuan").content, PNG)
        self.assertEqual(self.client.get(ART + "/nanally").content, (ROOT / "app" / "web" / "nanally.png").read_bytes())
        self.assertEqual(self.client.get(ART + "/other").status_code, 404)
        self.assertEqual(self.client.get("/jiuyuan.png").status_code, 404)
        self.assertEqual(self.upload("jiuyuan").status_code, 404)
        self.assertEqual(self.client.delete(ART + "/jiuyuan").status_code, 404)
        self.assertEqual((folder / "jiuyuan.png").read_bytes(), PNG)
        self.assertNotIn(b"jiuyuan.png", self.client.get("/api/kb/export").content)
        with patch("app.server.artwork.Path.is_symlink", return_value=True):
            self.assertEqual(self.client.get(ART).json()["portraits"], [])
            self.assertEqual(self.client.get(ART + "/jiuyuan").status_code, 400)
        (folder / "sakiri.png").write_bytes(b"invalid")
        self.assertEqual(self.client.get(ART + "/sakiri").status_code, 400)
        self.assertEqual(self.client.get(ART + "/jiuyuan").content, PNG)

    def test_bad_input_keeps_previous_image(self):
        self.assertTrue(self.upload("cover").json()["ok"])
        for raw in (b"", b"not an image", PNG[:80], PNG[:50] + b"!" + PNG[51:], PNG[:16] + b"\x00\x00\x08\x01" + PNG[20:],
                    PNG[:33] + b"\x00\x00\x00\x00acTLtest" + PNG[33:], PNG[:33] + PNG[-12:]):
            self.assertEqual(self.upload("cover", raw).status_code, 400)
        with patch("app.server.artwork.MAX_BYTES", 16):
            self.assertEqual(self.upload("cover").status_code, 400)
        self.assertEqual(self.upload("cover", media="image/svg+xml").status_code, 400)
        self.assertEqual(self.upload("wallpaper").status_code, 404)
        self.assertEqual(self.client.get(ART + "/cover", headers=self.auth).content, PNG)

    def test_replace_fails_without_destroying_or_leaving_temp_files(self):
        self.assertTrue(self.upload("avatar").json()["ok"])
        with patch("app.server.artwork.Path.replace", side_effect=PermissionError()):
            self.assertEqual(self.upload("avatar").status_code, 409)
        folder = self.folder / "artwork"
        self.assertEqual([p.name for p in folder.iterdir()], ["avatar.png"])
        self.assertEqual((folder / "avatar.png").read_bytes(), PNG)

    def test_slot_rejects_linked_target(self):
        self.assertTrue(self.upload("avatar").json()["ok"])
        with patch("app.server.artwork.Path.is_symlink", return_value=True):
            self.assertEqual(self.upload("avatar").status_code, 400)
            self.assertEqual(self.client.get(ART + "/avatar", headers=self.auth).status_code, 400)
            self.assertEqual(self.client.delete(ART + "/avatar", headers=self.auth).status_code, 400)
        self.assertEqual(self.client.get(ART + "/avatar", headers=self.auth).content, PNG)
