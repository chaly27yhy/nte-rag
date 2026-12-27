"""头像和自选封面可替换，本机角色插画只读。图片不进知识库或导出包。"""

from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from zlib import crc32

from fastapi import HTTPException, Request, Response

from ..core import paths

SLOTS = ("avatar", "cover")
# 随包内置且只读的封面（不适用 MIT，仅限非盈利展示）。
BUILTIN_PORTRAITS = ("nitsa", "yiluoyi", "blackbird", "nanally", "akane", "mintcat")
# 只识别下列本机文件或内置封面。不扫描其他文件，不接受来自页面的路径或外链。
PORTRAITS = (*BUILTIN_PORTRAITS, "jiuyuan", "sakiri")
_SLOT_FILES = {
    "avatar": "avatar.png",
    "cover": "cover.png",
}
_PORTRAIT_FILES = {
    "nitsa": "nitsa.png",
    "yiluoyi": "yiluoyi.png",
    "blackbird": "blackbird.png",
    "nanally": "nanally.png",
    "akane": "akane.png",
    "mintcat": "mintcat.png",
    "jiuyuan": "jiuyuan.png",
    "sakiri": "sakiri.png",
}
_BUILTIN_FILES = {key: _PORTRAIT_FILES[key] for key in BUILTIN_PORTRAITS}
MAX_BYTES = 4 * 1024 * 1024
MAX_EDGE = 2048
NO_CACHE = {"Cache-Control": "private, no-store"}


def _target(slot: str, *, reading: bool = False) -> Path:
    filename = _SLOT_FILES.get(slot)
    if filename is None and reading:
        filename = _PORTRAIT_FILES.get(slot)
    if filename is None:
        raise HTTPException(404, "没有这个图片位置")
    base = paths.data_dir().resolve()
    folder = base / "artwork"
    target = folder / filename
    if folder.resolve() != folder or target.is_symlink():
        raise HTTPException(400, "请使用本地图片文件")
    return target


def _check_png(data: bytes) -> None:
    # 前端先实际解码。服务端不解压用户图片，另外限制文件类型、尺寸和体积。
    if not (data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
            and data.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82")):
        raise HTTPException(400, "请选择完整的 PNG 图片")
    if any(not 1 <= int.from_bytes(data[i:i + 4], "big") <= MAX_EDGE for i in (16, 20)):
        raise HTTPException(400, "图片宽高均需在 1 至 2048 像素之间")
    pos, seen_pixels = 8, False
    while pos < len(data) - 12:
        length = int.from_bytes(data[pos:pos + 4], "big")
        kind = data[pos + 4:pos + 8]
        if kind in (b"acTL", b"fcTL", b"fdAT"):
            raise HTTPException(400, "请选择静态 PNG 图片")
        end = pos + 8 + length
        if end + 4 > len(data) or crc32(data[pos + 4:end]) != int.from_bytes(data[end:end + 4], "big"):
            raise HTTPException(400, "图片数据损坏，请重新选择")
        if kind == b"IDAT" and length:
            seen_pixels = True
        pos = end + 4
    if pos != len(data) - 12 or not seen_pixels:
        raise HTTPException(400, "图片数据不完整")


def validate_wallpaper(data: bytes, suffix: str) -> None:
    """文件头、声明格式和解码器须一致。限制单帧及累计像素，保留上传原字节。"""
    from PIL import Image

    signatures = {
        ".png": ("PNG", data.startswith(b"\x89PNG\r\n\x1a\n")),
        ".jpg": ("JPEG", data.startswith(b"\xff\xd8\xff")),
        ".gif": ("GIF", data.startswith((b"GIF87a", b"GIF89a"))),
        ".bmp": ("BMP", data.startswith(b"BM")),
        ".webp": ("WEBP", data.startswith(b"RIFF") and data[8:12] == b"WEBP"),
    }
    fmt, matches = signatures[suffix]
    if not matches:
        raise HTTPException(400, "图片内容与声明的文件类型不匹配")
    try:
        with Image.open(BytesIO(data), formats=[fmt]) as image:
            image.verify()
        with Image.open(BytesIO(data), formats=[fmt]) as image:
            total = 0
            for frame in range(501):
                if frame:
                    try:
                        image.seek(frame)
                    except EOFError:
                        break
                pixels = image.width * image.height
                total += pixels
                if pixels > 40_000_000 or total > 100_000_000 or frame >= 500:
                    raise HTTPException(400, "图片尺寸或动画帧数过大，请选择较小的图片")
                image.load()
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(400, "无法解码壁纸，请选择完整有效的图片") from error


def save_image(target: Path, data: bytes) -> None:
    target.parent.mkdir(exist_ok=True)
    tmp = NamedTemporaryFile(dir=target.parent, delete=False)
    try:
        with tmp:
            tmp.write(data)
        if target.is_symlink():
            raise HTTPException(400, "请使用本地图片文件")
        Path(tmp.name).replace(target)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def _builtin_file(slot: str) -> Path | None:
    filename = _BUILTIN_FILES.get(slot)
    if filename is None:
        return None
    candidate = paths.web_root() / filename
    return candidate if candidate.is_file() else None


def _present(slot: str) -> bool:
    try:
        target = _target(slot, reading=True)
        return target.is_file() or bool(_builtin_file(slot))
    except (OSError, HTTPException):
        return False


def register_artwork(app, check):
    @app.get("/api/ui/artwork")
    def list_artwork(request: Request, response: Response):
        check(request)
        response.headers.update(NO_CACHE)
        return {
            **{slot: _present(slot) for slot in SLOTS},
            "portraits": [key for key in PORTRAITS if _present(key)],
        }

    @app.get("/api/ui/artwork/{slot}")
    def get_artwork(slot: str, request: Request):
        check(request)
        local = _target(slot, reading=True)
        source = local if local.is_file() else _builtin_file(slot)
        if source is None:
            raise HTTPException(404, "未找到本机图片")
        try:
            with source.open("rb") as handle:
                data = handle.read(MAX_BYTES + 1)
        except OSError as error:
            raise HTTPException(404, "未找到本机图片") from error
        if len(data) > MAX_BYTES:
            raise HTTPException(400, "图片太大，上限 4 MB")
        _check_png(data)
        return Response(data, media_type="image/png", headers=NO_CACHE)

    @app.post("/api/ui/artwork/{slot}")
    async def upload_artwork(slot: str, request: Request):
        check(request)
        target = _target(slot)
        if request.headers.get("content-type", "").partition(";")[0].lower().strip() != "image/png":
            raise HTTPException(400, "只支持 PNG 图片")
        buffer = bytearray()
        async for chunk in request.stream():
            if len(buffer) + len(chunk) > MAX_BYTES:
                raise HTTPException(400, "图片太大，上限 4 MB")
            buffer.extend(chunk)
        _check_png(buffer)
        try:
            save_image(target, buffer)
        except OSError as error:
            raise HTTPException(409, "保存图片失败，请检查数据目录与剩余空间") from error
        return {"ok": True}

    @app.delete("/api/ui/artwork/{slot}")
    def remove_artwork(slot: str, request: Request):
        check(request)
        try:
            _target(slot).unlink(missing_ok=True)
        except OSError as error:
            raise HTTPException(409, "暂时无法清除这张图片") from error
        return {"ok": True}
