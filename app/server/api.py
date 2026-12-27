"""本地 HTTP 接口层。

安全设计
--------
- 只监听 127.0.0.1，随机端口，不对外网暴露；
- 校验 Host 头：本机以外的域名一律 403。仅靠「只监听 127.0.0.1」挡不住 DNS
  rebinding——攻击页把自己的域名解析到 127.0.0.1，浏览器就会带着
  `Host: evil.tld` 访问本服务，而请求在服务端看来完全同源；
- 首屏访问时下发一枚随机 token 到 SameSite=Strict + HttpOnly 的 Cookie，之后所有
  /api/* 都要带上它，防止本机其它程序/网页读取知识库；
- 任何返回给前端的配置都走 config.masked_summary()，绝不回传明文密钥；
- 错误信息统一经 secrets.scrub() 清洗，避免密钥出现在报错里。
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import secrets as pysecrets
import threading
import time
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from .. import APP_TITLE, __version__
from ..config import DEFAULT_CONFIG, HEADER_MASK, Config, sensitive_header
from ..core import env as env_mod
from ..core import chat_history, curation
from ..core import freshness, paths, providers, secrets
from ..core.autoupdate import UpdateManager
from ..core.ingest import load_seed, seed_fingerprint
from ..core.library import Library
from .artwork import register_artwork, save_image, validate_wallpaper
from .library_api import register_library
from ..core.llm import DEFAULT_BASE_URLS, LLMError, build_llm, local_default, resolve_llm_endpoint
from ..core.rag import RagEngine
from ..core.search import build_search
from ..core.sources import get_sources
from ..core.starter import build_starter_asks
from ..core.store import KnowledgeBase
from ..core.version_query import VersionQuery
from ..core import trust as trust_mod

TOKEN_COOKIE = "nte-rag_token"
TOKEN_HEADER = "x-nte-rag-token"
AUTH_DISABLED = env_mod.get_bool(env_mod.DISABLE_AUTH)

_LOGGER = logging.getLogger(env_mod.LOGGER_NAME)

# 壁纸：只接受常见图片格式，只从数据目录读写（不提供任意路径读取接口）。
WALLPAPER_TYPES: Dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/bmp": ".bmp",
}
WALLPAPER_SUFFIX: Dict[str, str] = {v: k for k, v in WALLPAPER_TYPES.items()}
WALLPAPER_MAX_BYTES = 12 * 1024 * 1024
# 手动添加知识条目的正文上限。界面上**故意没有**加 maxlength：手写条目允许粘贴
# 整段攻略，限制在 4000 字那种级别会挡掉正常用法；但完全没有上限时，
# 一份几 MB 的文档会被收下、入库，并在每次打开知识库时重新渲染进列表。
KB_ANSWER_MAX_CHARS = 200_000


class AppContext:
    """进程内共享的运行时上下文。"""

    def __init__(self, *, selftest: bool = False) -> None:
        self.selftest = selftest
        self.browser_mode = False
        self.exit_requested = threading.Event()
        self._close_lock = threading.Lock()
        self._closed = False
        self.config = Config()
        if selftest:
            self.config.update_section("auto_update", {
                "enabled": False, "official_sync": False, "official_watch": False, "on_startup": False,
            }, autosave=False)
            self.config.set("answer", "auto_web", False, autosave=False)
        else:
            self.config.apply_dev_env()
        self.kb = KnowledgeBase()
        self.updater = UpdateManager(self.config, self.kb)
        self.library = Library(self.kb, self.config)
        self.updater.official_probe = self.library.periodic
        self.updater.before_update = self.library.before_update
        self.updater.update_blocked = self.library.update_blocked
        self.rag = RagEngine(self.config, self.kb, allow_model=not selftest)
        self.offline_rag = RagEngine(self.config, self.kb, allow_model=False)
        self.token = pysecrets.token_urlsafe(24)
        self.started_at = time.time()
        self._seed_checked = False
        self._seed_lock = threading.Lock()
        self._seed_status: Dict[str, Any] = {"status": "pending"}

    def request_stop(self) -> None:
        """先广播取消，不等待网络返回，避免关库和在途任务竞跑。"""
        self.exit_requested.set()
        self.updater.stop(wait=0)
        self.library.cancel_official()
        self.rag.close(wait=0)
        self.offline_rag.close(wait=0)

    def close(self) -> None:
        """所有入口共用。分段等待仍在使用 SQLite 的线程，不能超时后强行关库。"""
        with self._close_lock:
            if self._closed:
                return
            self.request_stop()
            for stop in (self.library.close, self.updater.stop, self.rag.close, self.offline_rag.close):
                while stop() is False:
                    _LOGGER.info("正在等待后台任务结束：%s", stop.__qualname__)
            self.kb.close()
            self._closed = True

    def ensure_curation(self) -> None:
        """把「已证伪来源的撤回」补做到已有库上（幂等，名单见 app/core/curation.py）。

        撤回名单是代码的一部分，但被证伪的内容可能早就躺在库里（种子导入带来的，
        或旧版本抓回来的）。种子指纹没变时 `ensure_seed()` 会直接早退，所以这件事
        必须独立跑，否则老用户升到新版照样会看到「两个说法互相矛盾」。
        """
        if self.kb.get_meta(curation.FINGERPRINT_META_KEY) != curation.registry_fingerprint():
            with self.kb._lock:
                if self.kb._conn.execute("SELECT 1 FROM documents UNION ALL SELECT 1 FROM facts LIMIT 1").fetchone():
                    self.library.backups.create("撤回已证伪资料前", automatic=True)
        try:
            report = curation.apply_revocations(self.kb)
        except Exception:
            return
        if report.get("applied"):
            self.kb.set_meta("curation_report", json.dumps(report, ensure_ascii=False))

    def ensure_seed(self, *, retry: bool = False) -> Dict[str, Any]:
        """导入随程序分发的种子知识库。

        不只是「首次运行」：每次启动都比对种子文件指纹，换了新种子就重新导入。
        否则用户升级 exe 后，新版种子里的资料（例如后来补进来的表格数值条目）
        永远进不了他的知识库——旧实现只看 `seed_loaded=1`，升级等于白升。
        """
        if not self._seed_lock.acquire(blocking=False):
            return {"status": "running"}
        try:
            if self._seed_checked and not (retry and self._seed_status["status"] == "failed"):
                return dict(self._seed_status)
            self._seed_checked = True
            self._seed_status = {"status": "running"}
            try:
                self.ensure_curation()
                seed_path = paths.seed_kb_path()
                if not seed_path.is_file():
                    self._seed_status = {"status": "unavailable"}
                else:
                    fingerprint = seed_fingerprint(seed_path)
                    if fingerprint and self.kb.get_meta("seed_fingerprint", "") == fingerprint:
                        self._seed_status = {"status": "ready"}
                    elif fingerprint and self.kb.get_meta("hold_seed") == fingerprint:
                        self._seed_status = {"status": "restored"}
                    else:
                        report = self.library.bootstrap(seed_path, loader=load_seed)
                        if report.get("skipped"):
                            raise ValueError("无法读取内置资料文件")
                        self.kb.set_meta("seed_report", json.dumps(report, ensure_ascii=False))
                        if report.get("failed"):
                            self._seed_status = {"status": "failed", "failed": report["failed"]}
                        else:
                            self._seed_status = {"status": "ready"}
            except Exception as error:
                _LOGGER.warning("内置资料导入失败：%s", secrets.scrub(str(error)))
                self._seed_status = {"status": "failed"}
            return dict(self._seed_status)
        finally:
            self._seed_lock.release()

    def state(self) -> Dict[str, Any]:
        stats = self.kb.stats()
        notices = freshness.status(self.kb)
        return {
            "version": __version__,
            "title": APP_TITLE,
            "uptime_s": round(time.time() - self.started_at, 1),
            "browser_mode": self.browser_mode,
            "llm_ready": self.rag.llm_ready(),
            "update": self.updater.status(),
            "stats": stats,
            "paths": paths.describe_layout(),
            "seed_import": dict(self._seed_status),
            "edition": self.kb.get_meta("data_edition"),
            "library_pending": self.library.has_proposal(),
            "official_sync": self.library.official_status(),
            "notice_date": notices["notice_date"],
            "notice_freshness": notices,
        }


# 对话请求的硬上限（见 ChatRequest）：界面只带最近 6 轮、每轮几百字，
# 这里给足两倍余量，只为挡住「一条 curl 把几兆文本发给付费模型」。
MAX_HISTORY_TURNS = 12
MAX_HISTORY_CHARS = 2000
MAX_TOP_K = 50


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=4000)
    # history 是直接转发给付费模型的消息列表：改前只限了 question，history 与
    # top_k 完全无界，一条 POST 就能把几兆文本原样送到服务商（花用户的钱）。
    history: List[Dict[str, str]] = Field(default_factory=list, max_length=MAX_HISTORY_TURNS)
    allow_web: Optional[bool] = None
    allow_model: bool = Field(True, strict=True)
    top_k: Optional[int] = Field(None, ge=1, le=MAX_TOP_K)

    @field_validator("history")
    @classmethod
    def _trim_history(cls, value: List[Dict[str, str]]) -> List[Dict[str, str]]:
        """单条消息也限长：`max_length` 只管列表条数，不管里面的字符串。"""
        trimmed: List[Dict[str, str]] = []
        for item in value or []:
            if not isinstance(item, dict):
                continue
            trimmed.append(
                {
                    str(key)[:32]: str(text)[:MAX_HISTORY_CHARS]
                    for key, text in list(item.items())[:4]
                }
            )
        return trimmed[-MAX_HISTORY_TURNS:]


def _host_name(value: str) -> str:
    """从 Host 头取出主机名：去掉端口、去掉 IPv6 方括号、小写、去掉末尾的点。

    `Host: 127.0.0.1:51234` 与 `Host: [::1]:51234` 都要能正确归一，
    否则本机访问会被自己的校验挡住。
    """
    text = (value or "").strip()
    if not text:
        return ""
    if text.startswith("["):
        return text[1 : text.find("]")].lower() if "]" in text else text[1:].lower()
    if ":" in text:
        return text.rsplit(":", 1)[0].lower()
    return text.lower().rstrip(".")


ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})


def _local_origin(value: str) -> Optional[tuple[str, str, int]]:
    """只接受序列化的本地源，拒绝用户信息、路径、列表以及畸形端口。"""
    match = re.fullmatch(
        r"(https?)://(localhost\.?|127\.0\.0\.1|\[::1\])(?::([0-9]{1,5}))?",
        value, re.IGNORECASE | re.ASCII,
    )
    if not match:
        return None
    scheme, host, raw_port = match.groups()
    scheme = scheme.lower()
    port = int(raw_port) if raw_port else (443 if scheme == "https" else 80)
    return (scheme, host.lower(), port) if 0 < port <= 65535 else None


class _LocalHostGuard(BaseHTTPMiddleware):
    """拒绝 Host 头不是本机回环地址的请求（防 DNS rebinding）。

    本服务只可能在 127.0.0.1 上被访问，所以 Host 必然是本机回环名；
    出现别的域名就说明有人把外部域名解析到了 127.0.0.1 来借道浏览器。
    """

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request: Request, call_next):
        hosts = request.headers.getlist("host")
        target = _local_origin(f"{request.scope['scheme']}://{hosts[0]}") if len(hosts) == 1 else None
        if target is None:
            return PlainTextResponse(
                "拒绝访问：本服务只接受来自本机回环地址的请求。",
                status_code=403,
            )
        if request.scope["path"].startswith("/api/"):
            origins = request.headers.getlist("origin")
            sites = request.headers.getlist("sec-fetch-site")
            if (origins and (len(origins) != 1 or _local_origin(origins[0]) != target)
                    or sites and (len(sites) != 1 or sites[0] not in ("same-origin", "none"))):
                return JSONResponse({"detail": "拒绝跨源访问本地接口"}, status_code=403)
            # Cookie 在回环地址的不同端口之间共享。写入前须有同源证明，
            # 或由接口的 _check 另行验证本地非浏览器客户端提供的令牌。
            if (request.method not in ("GET", "HEAD") and not origins and sites != ["same-origin"]
                    and not request.headers.get(TOKEN_HEADER) and not AUTH_DISABLED):
                return JSONResponse({"detail": "缺少同源证明或本地会话令牌"}, status_code=403)
        return await call_next(request)


# 内容安全策略：这个应用不需要从任何外部站点加载东西——界面脚本/样式的来源只有
# 自己，模型与搜索都是服务端出网。所以除了「本机」一律关掉。
# script-src 里没有 'unsafe-inline'：index.html 仅加载项目内的脚本文件，
# 页面里没有内联脚本，代码也都是 addEventListener 而不是 onclick= 属性。
# style-src 的 data: 给壁纸预览用；img-src 的 blob: 给导出的本地对象 URL。
# CSP 是纵深防御（万一某个渲染汇点漏了转义），不是替代 esc()/renderMarkdown。
CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self' blob:; "
    "style-src 'self' 'unsafe-inline' data:; "
    "img-src 'self' data: blob:; "
    "connect-src 'self'; "
    "font-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)


class _SecurityHeaders(BaseHTTPMiddleware):
    """给每个响应补上 CSP 等安全头（含被 _LocalHostGuard 拒绝的响应）。"""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", CSP_POLICY)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response


class _ChatStream(StreamingResponse):
    """ASGI 断开时唤醒检索线程，即使同步迭代器仍在等下一条状态。"""

    def __init__(self, events, cancelled: threading.Event, **kwargs):
        super().__init__(events, **kwargs)
        self.events = events
        self.cancelled = cancelled

    async def listen_for_disconnect(self, receive):
        await super().listen_for_disconnect(receive)
        self.cancelled.set()

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.cancelled.set()
            self.events.close()


def create_app(context: Optional[AppContext] = None) -> FastAPI:
    ctx = context or AppContext()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            ctx.ensure_seed()
            if not ctx.selftest:
                ctx.updater.start()
            yield
        finally:
            await run_in_threadpool(ctx.close)

    app = FastAPI(
        title=APP_TITLE,
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,  # 与 docs/redoc 一起关掉：否则 /openapi.json 是无鉴权接口清单
        lifespan=lifespan,
    )
    # add_middleware 是「后加的在外层」：这样 _SecurityHeaders 包在 _LocalHostGuard
    # 外面，连被 Host 守卫拒绝的 403 响应也带上安全头。
    app.add_middleware(_LocalHostGuard)
    app.add_middleware(_SecurityHeaders)

    # ------------------------------------------------------------------
    # 鉴权
    # ------------------------------------------------------------------

    def _check(request: Request) -> None:
        if AUTH_DISABLED:
            return
        supplied = request.headers.get(TOKEN_HEADER) or request.cookies.get(TOKEN_COOKIE)
        if not supplied:
            raise HTTPException(status_code=403, detail="本地会话令牌无效，请刷新页面重试")
        # compare_digest 只接受 ASCII：非 ASCII 入参会抛 TypeError → 变成 500。
        # 这里统一转成 bytes 并在异常时按「不匹配」处理，保证永远返回 403。
        try:
            matched = pysecrets.compare_digest(
                supplied.encode("utf-8", "ignore"), ctx.token.encode("utf-8", "ignore")
            )
        except TypeError:
            matched = False
        if not matched:
            raise HTTPException(status_code=403, detail="本地会话令牌无效，请刷新页面重试")

    # ------------------------------------------------------------------
    # 静态页面
    # ------------------------------------------------------------------

    register_library(app, ctx, _check)
    register_artwork(app, _check)

    @app.get("/")
    def index() -> Response:
        page = paths.web_root() / "index.html"
        if not page.exists():
            # 不回传磁盘绝对路径：这是无鉴权接口，路径属于不该外泄的本机信息
            return JSONResponse({"error": "前端资源缺失"}, status_code=500)
        response = FileResponse(page, media_type="text/html; charset=utf-8")
        response.set_cookie(
            TOKEN_COOKIE,
            ctx.token,
            httponly=True,
            samesite="strict",
            path="/",
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/app.js")
    def app_js() -> Response:
        return _static("app.js", "application/javascript; charset=utf-8")

    @app.get("/desk.css")
    def desk_css() -> Response:
        return _static("desk.css", "text/css; charset=utf-8")

    @app.get("/appearance.css")
    def appearance_css() -> Response:
        return _static("appearance.css", "text/css; charset=utf-8")

    @app.get("/{section}.js")
    def section_js(section: str) -> Response:
        if section not in ("common", "chat", "knowledge", "settings", "player", "maintenance", "appearance"):
            raise HTTPException(status_code=404, detail="没有这个页面模块")
        return _static(section + ".js", "application/javascript; charset=utf-8")

    @app.get("/icon.png")
    def app_icon() -> Response:
        return _static("icon.png", "image/png")

    @app.get("/{scene}.png")
    def scenery(scene: str) -> Response:
        if scene not in ("nitsa", "yiluoyi", "blackbird", "nanally", "akane", "mintcat"):
            raise HTTPException(status_code=404, detail="没有这张内置封面图")
        return _static(scene + ".png", "image/png")

    @app.get("/style.css")
    def style_css() -> Response:
        return _static("style.css", "text/css; charset=utf-8")

    def _static(name: str, media_type: str) -> Response:
        target = paths.web_root() / name
        if not target.exists():
            raise HTTPException(status_code=404, detail=f"缺少静态资源 {name}")
        return FileResponse(target, media_type=media_type, headers={"Cache-Control": "no-cache"})

    # ------------------------------------------------------------------
    # 界面壁纸（用户自备图片，仅在本机渲染）
    # ------------------------------------------------------------------
    # 应用壁纸由用户自备；这里只负责把用户自己导入的图片
    # 存在数据目录并回传。接口不接受任意路径，只认数据目录下 wallpaper.<ext>。

    wallpaper_lock = threading.Lock()

    def _wallpaper_path(suffix: str) -> Path:
        target = paths.data_dir() / f"wallpaper{suffix}"
        if target.is_symlink():
            raise HTTPException(status_code=400, detail="壁纸不能是符号链接")
        return target

    def _drop_wallpapers(keep: str = "") -> None:
        for suffix in WALLPAPER_SUFFIX:
            if suffix == keep:
                continue
            target = paths.data_dir() / f"wallpaper{suffix}"
            try:
                if not target.is_symlink():
                    target.unlink(missing_ok=True)
            except OSError:
                _LOGGER.warning("旧壁纸 %s 暂时无法清理", target.name)

    @app.get("/api/ui/wallpaper")
    def get_wallpaper(request: Request) -> Response:
        """只读取由本机上传接口命名的壁纸，不接受配置中的任意文件名。"""
        _check(request)
        with wallpaper_lock:
            name = ctx.config.get("ui", "wallpaper_file", "")
            suffix = next((s for s in WALLPAPER_SUFFIX if name == f"wallpaper{s}"), None)
            if not suffix:
                raise HTTPException(status_code=404, detail="未设置壁纸")
            target = _wallpaper_path(suffix)
            if not target.is_file() or target.stat().st_size > WALLPAPER_MAX_BYTES:
                raise HTTPException(status_code=404, detail="未设置壁纸或文件超限")
            return Response(target.read_bytes(), media_type=WALLPAPER_SUFFIX[suffix],
                            headers={"Cache-Control": "no-store"})

    def _save_wallpaper(data: bytes, suffix: str) -> str:
        with wallpaper_lock:
            target = _wallpaper_path(suffix)
            validate_wallpaper(data, suffix)
            try:
                if target.exists() and target.stat().st_size > WALLPAPER_MAX_BYTES:
                    raise HTTPException(400, "已有壁纸超限，请先检查本机文件")
                previous = target.read_bytes() if target.exists() else None
                save_image(target, data)
                try:
                    _apply_config(ctx.config, {"ui": {"wallpaper_file": target.name, "wallpaper_enabled": True}})
                except Exception:
                    if previous is None:
                        target.unlink(missing_ok=True)
                    else:
                        save_image(target, previous)
                    raise
                _drop_wallpapers(keep=suffix)
                return target.name
            except OSError as error:
                raise HTTPException(500, "无法保存壁纸，请检查数据目录权限和可用空间") from error

    @app.post("/api/ui/wallpaper")
    async def upload_wallpaper(request: Request) -> Dict[str, Any]:
        """接收原始图片字节（不引入 multipart 依赖），写入数据目录。"""
        _check(request)
        media = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
        suffix = WALLPAPER_TYPES.get(media)
        if not suffix:
            raise HTTPException(status_code=400, detail="只支持 JPG / PNG / WebP / GIF / BMP 格式的图片")
        # 边收边数：过去是先把整个 body 一次性读进内存，再判断大小——
        # 一个 2 GB 的上传会把进程内存先吃掉，限制形同虚设。
        buffer = bytearray()
        async for chunk in request.stream():
            if len(buffer) + len(chunk) > WALLPAPER_MAX_BYTES:
                raise HTTPException(status_code=400, detail="图片太大（上限 12 MB），请先压缩后再试")
            buffer.extend(chunk)
        data = bytes(buffer)
        if not data:
            raise HTTPException(status_code=400, detail="没有收到图片数据")
        name = await run_in_threadpool(_save_wallpaper, data, suffix)
        return {"ok": True, "file": name, "bytes": len(data), "config": ctx.config.masked_summary()}

    @app.delete("/api/ui/wallpaper")
    def clear_wallpaper(request: Request) -> Dict[str, Any]:
        _check(request)
        with wallpaper_lock:
            _apply_config(ctx.config, {"ui": {"wallpaper_file": "", "wallpaper_enabled": False}})
            _drop_wallpapers()
        return {"ok": True, "config": ctx.config.masked_summary()}

    @app.post("/api/shutdown")
    def shutdown(request: Request) -> Dict[str, Any]:
        _check(request)
        if not ctx.browser_mode:
            raise HTTPException(status_code=409, detail="仅浏览器模式可通过此入口退出")
        ctx.exit_requested.set()
        return {"ok": True}

    @app.get("/api/health")
    def health() -> Dict[str, Any]:
        """只回答「活着吗」。

        这个口子**不鉴权**（启动等待与自检都要用它，那时还没有 cookie），
        本机任何进程、任何网页都能通过 127.0.0.1 读到它，所以不该顺带泄露
        程序版本与知识库后端形态。版本与 FTS 状态由已鉴权的 /api/state 提供
        （前端读的也正是那里）。
        """
        return {"ok": True}

    # ------------------------------------------------------------------
    # 总览
    # ------------------------------------------------------------------

    @app.get("/api/state")
    def state(request: Request) -> Dict[str, Any]:
        _check(request)
        ctx.ensure_seed()
        return ctx.state()

    @app.post("/api/kb/seed/retry")
    def retry_seed(request: Request) -> Dict[str, Any]:
        _check(request)
        return ctx.ensure_seed(retry=True)

    # ------------------------------------------------------------------
    # 设置
    # ------------------------------------------------------------------

    @app.get("/api/config")
    def get_config(request: Request) -> Dict[str, Any]:
        _check(request)
        return ctx.config.masked_summary()

    @app.post("/api/config")
    def save_config(request: Request, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        _check(request)
        previous = ctx.config.get("auto_update", "official_sync", False)
        try:
            _apply_config(ctx.config, payload)
        except OSError as error:
            raise HTTPException(status_code=500, detail="无法写入设置，请检查目录权限和可用空间。原设置已保留") from error
        enabled = ctx.config.get("auto_update", "official_sync", False)
        if previous and not enabled:
            ctx.library.cancel_official()
        elif enabled and not previous and not ctx.updater.busy and not ctx.library.update_blocked():
            # 已有手动预演时不抢占。下一次后台轮询会重试。
            try:
                ctx.library.start_official(scheduled=True)
            except ValueError:
                pass
        return {"ok": True, "config": ctx.config.masked_summary()}

    # 「测试连接」「拉取可用模型」共用 _probe_config()：一次性副本 + 地址采用规则
    # 都写在那里；自检要直接调用它，所以放在模块级，不关在这个函数里。

    @app.post("/api/config/test-llm")
    def test_llm(request: Request, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
        _check(request)
        probe = _probe_config(ctx.config, "llm", payload) if payload else ctx.config
        with closing(build_llm(probe)) as client:
            return _scrub_any(client.test_connection())

    @app.get("/api/providers")
    def list_providers(request: Request) -> Dict[str, Any]:
        """服务商预设：界面用它填充「服务商」下拉框。

        有了它，用户只需要「选服务商 + 粘贴 Key」，
        Base URL 不会再因为留空而错误地回落到 OpenAI 官方地址。
        """
        _check(request)
        return {"providers": providers.PROVIDERS}

    @app.post("/api/config/models")
    def list_models(request: Request, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
        """向服务商拉取当前可用模型列表，避免界面里写死的模型名过时。"""
        _check(request)
        probe = _probe_config(ctx.config, "llm", payload) if payload else ctx.config
        with closing(build_llm(probe)) as client:
            try:
                # 列表查询用短超时：默认 120 秒会让界面在服务商无响应时长时间卡住
                names = client.list_models(timeout=20)
            except LLMError as error:
                return {
                    "ok": False,
                    "endpoint": client._models_url(),
                    "error": secrets.scrub(str(error)),
                    "models": [],
                }
            return _scrub_any({"ok": bool(names), "endpoint": client._models_url(), "models": names})

    @app.post("/api/config/test-embedding")
    def test_embedding(request: Request) -> None:
        # 保留旧路由以给出明确原因。即使客户端提交了地址和密钥，也不会访问模型服务。
        _check(request)
        raise HTTPException(status_code=501, detail="向量检索尚未接入主检索流程")

    @app.post("/api/config/test-search")
    def test_search(request: Request, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
        _check(request)
        return _scrub_any(build_search(_probe_config(ctx.config, "search", payload) if payload else ctx.config).test())

    # ------------------------------------------------------------------
    # 问答
    # ------------------------------------------------------------------

    def chat_web_policy(body: ChatRequest) -> tuple[bool, bool]:
        default = bool(ctx.config.get("answer", "auto_web", True))
        allow_web = default if body.allow_web is None else body.allow_web
        # 临时打开只授权本次补查。后台补查沿用已保存的联网偏好。
        # 关闭模型的提问也不投到后续可能启用模型提炼的主题队列。
        return allow_web, allow_web and default and body.allow_model

    def chat_engine(body: ChatRequest) -> RagEngine:
        # 每次请求独立选择，不能修改相邻标签页使用的全局引擎或覆盖用户的模型配置。
        return ctx.rag if body.allow_model else ctx.offline_rag

    @app.post("/api/chat")
    def chat(request: Request, body: ChatRequest) -> Dict[str, Any]:
        _check(request)
        allow_web, remember_gap = chat_web_policy(body)
        try:
            result = chat_engine(body).answer(
                body.question,
                history=body.history,
                allow_web=allow_web,
                top_k=body.top_k,
            )
        except LLMError as error:
            raise HTTPException(status_code=400, detail=secrets.scrub(str(error))) from error
        except Exception as error:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=secrets.scrub(str(error))) from error
        if remember_gap:
            _remember_gap(ctx, body.question, result.retrieval)
        return result.to_dict()

    @app.post("/api/chat/stream")
    def chat_stream(request: Request, body: ChatRequest) -> StreamingResponse:
        _check(request)
        allow_web, remember_gap = chat_web_policy(body)

        cancelled = threading.Event()

        def generate():
            try:
                events = chat_engine(body).stream_answer(
                    body.question, history=body.history, allow_web=allow_web, top_k=body.top_k,
                    cancel_event=cancelled,
                )
                with closing(events):
                    for event in events:
                        if cancelled.is_set():
                            return
                        if remember_gap and event.get("type") == "done":
                            _remember_gap(ctx, body.question, event.get("retrieval") or {})
                        yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            except Exception as error:  # noqa: BLE001
                payload = {"type": "error", "message": secrets.scrub(str(error))}
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
            yield "data: {\"type\": \"end\"}\n\n"

        return _ChatStream(
            generate(), cancelled,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    # ------------------------------------------------------------------
    # 本机轻量对话历史（独立 JSON 文件，不进 SQLite 资料库或导出包）
    # ------------------------------------------------------------------

    @app.exception_handler(chat_history.HistoryError)
    async def history_error(request: Request, error: chat_history.HistoryError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=409)

    @app.get("/api/chat/sessions")
    def list_chat_sessions(request: Request) -> Dict[str, Any]:
        _check(request)
        return {"items": _scrub_any(chat_history.list_sessions())}

    @app.get("/api/chat/sessions/{session_id}")
    def get_chat_session(request: Request, session_id: str) -> Dict[str, Any]:
        _check(request)
        session = chat_history.get_session(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="对话记录不存在")
        return _scrub_any(session)

    @app.post("/api/chat/sessions")
    def save_chat_session(request: Request, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        _check(request)
        try:
            summary = chat_history.save_session(payload)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=secrets.scrub(str(error))) from error
        except OSError as error:
            raise HTTPException(status_code=500, detail="保存对话历史失败，请检查数据目录权限与空间") from error
        return {"ok": True, "session": _scrub_any(summary)}

    @app.delete("/api/chat/sessions/{session_id}")
    def delete_chat_session(request: Request, session_id: str) -> Dict[str, Any]:
        _check(request)
        if not chat_history.delete_session(session_id):
            raise HTTPException(status_code=404, detail="对话记录不存在")
        return {"ok": True}

    @app.delete("/api/chat/sessions")
    def clear_chat_sessions(request: Request) -> Dict[str, Any]:
        _check(request)
        chat_history.clear_sessions()
        return {"ok": True}

    # ------------------------------------------------------------------
    # 知识库
    # ------------------------------------------------------------------

    @app.get("/api/kb/stats")
    def kb_stats(request: Request) -> Dict[str, Any]:
        _check(request)
        return {**ctx.kb.stats(), "latest_notice_date": ctx.kb.latest_notice_date()}

    @app.get("/api/kb/facts")
    def kb_facts(
        request: Request,
        keyword: str = "",
        status: str = "",
        limit: int = Query(50, ge=1, le=500),
        offset: int = Query(0, ge=0),
    ) -> Dict[str, Any]:
        _check(request)
        from ..core import provenance, transfer
        with ctx.kb._lock:
            page = ctx.kb.facts_page(limit=limit, offset=offset, keyword=keyword, status=status)
            for row in page["items"]:
                row["reading"] = _record_reading(row)
                row["supporting_urls"] = provenance.links(ctx.kb, row)
                row["basis"] = provenance.label(row)
                row["export_key"] = transfer.export_key("fact", row)
            return page

    @app.post("/api/kb/facts")
    def kb_add_fact(request: Request, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        _check(request)
        title = str(payload.get("title") or "").strip()
        answer = str(payload.get("answer") or "").strip()
        if not title or not answer:
            raise HTTPException(status_code=400, detail="标题与内容都不能为空")
        if len(answer) > KB_ANSWER_MAX_CHARS:
            raise HTTPException(
                status_code=400,
                detail=f"内容过长（上限 {KB_ANSWER_MAX_CHARS} 字），请拆分后再添加",
            )
        _manual_fields(payload)
        with ctx.kb._lock:
            fact_id = ctx.kb.add_fact(
                title=title,
                answer=answer,
                topic=str(payload.get("topic") or "手动添加"),
                tags=str(payload.get("tags") or ""),
                source_url=str(payload.get("source_url") or ""),
                source_type="manual",
                # 用户手写的条目按「manual 提取方式」给最高档可信度（0.95），
                # 不再沿用界面里的 confidence 字段（该字段已从表单移除）。
                confidence=trust_mod.compute_trust(
                    source_type="manual",
                    extraction="manual",
                    published_at="",
                    title=title,
                    answer=answer,
                ),
                extraction="manual",
            )
            return _saved_fact(ctx.kb.get_fact(fact_id))

    @app.put("/api/kb/facts/{fact_id}")
    def kb_update_fact(request: Request, fact_id: int, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        _check(request)
        fields = _manual_fields(payload)
        with ctx.kb._lock:
            row = ctx.kb.get_fact(fact_id)
            if not row:
                raise HTTPException(status_code=404, detail="条目已不存在")
            if row["status"] != "active":
                raise HTTPException(status_code=409, detail="请先使用待复核处理分歧，仅生效条目可编辑")
            _check_revision(row, payload.get("reading"), payload.get("updated_at"))
            backup = ctx.library.backups.create("手动编辑前", automatic=True)
            fields.update(source_type="manual", extraction="manual")
            if any(k in fields and fields[k] != row[k] for k in ("answer", "title", "source_url")):
                fields.update(confidence=trust_mod.compute_trust(
                    source_type="manual", extraction="manual", published_at="",
                    title=fields.get("title", row["title"]), answer=fields.get("answer", row["answer"])))
                fields.update(version="", effective_from="", date_kind="")
            ctx.kb.update_fact(fact_id, **fields)
            return {**_saved_fact(ctx.kb.get_fact(fact_id)), "backup": backup}

    @app.delete("/api/kb/facts/{fact_id}")
    def kb_delete_fact(request: Request, fact_id: int, reading: str = "", updated_at: str = "") -> Dict[str, Any]:
        _check(request)
        with ctx.kb._lock:
            row = ctx.kb.get_fact(fact_id)
            if row is None:
                raise HTTPException(status_code=404, detail="条目已不存在")
            _check_revision(row, reading, updated_at, deleting=True)
            snapshot = ctx.library.backups.create("删除条目前", automatic=True)
            ctx.kb.delete_fact(fact_id)
        return {"ok": True, "backup": snapshot}

    @app.get("/api/kb/documents")
    def kb_documents(
        request: Request,
        keyword: str = "",
        source_type: str = "",
        limit: int = Query(50, ge=1, le=500),
        offset: int = Query(0, ge=0),
    ) -> Dict[str, Any]:
        _check(request)
        from ..core import transfer
        page = ctx.kb.documents_page(limit=limit, offset=offset, keyword=keyword, source_type=source_type)
        for row in page["items"]:
            row["reading"] = _record_reading(row)
            row["export_key"] = transfer.export_key("document", row)
        return page

    @app.get("/api/kb/documents/{doc_id}/chunks")
    def document_text(request: Request, doc_id: int) -> Dict[str, Any]:
        _check(request)
        with ctx.kb._lock:
            doc = ctx.kb._conn.execute("SELECT id FROM usable_documents WHERE id=?", (doc_id,)).fetchone()
            if not doc:
                raise HTTPException(status_code=404, detail="资料不存在或来源已停用")
            return {"items": ctx.kb.list_chunks(doc_id)}

    @app.delete("/api/kb/documents/{doc_id}")
    def kb_delete_document(request: Request, doc_id: int, reading: str = "", updated_at: str = "") -> Dict[str, Any]:
        _check(request)
        with ctx.kb._lock:
            row = ctx.kb.get_document(doc_id)
            if row is None:
                raise HTTPException(status_code=404, detail="文档已不存在")
            _check_revision(row, reading, updated_at, deleting=True)
            snapshot = ctx.library.backups.create("删除文档前", automatic=True)
            ctx.kb.delete_document(doc_id)
        return {"ok": True, "backup": snapshot}

    @app.get("/api/kb/search")
    def kb_search(request: Request, q: str = Query(..., min_length=1), limit: int = Query(10, ge=1, le=500)) -> Dict[str, Any]:
        _check(request)
        # 知识库搜索允许直接查属性小数。聊天和带有「版本」等限定的搜索仍按版本核对。
        integer, _, fraction = q.strip().replace("．", ".").partition(".")
        scope = None if integer.isdecimal() and fraction.isdecimal() else VersionQuery.parse(q)
        if scope and (scope.targets or scope.current):
            matches = ctx.rag.retrieve(q, top_k=2 * limit)
            return {"facts": matches["facts"][:limit], "chunks": matches["chunks"][:limit],
                    "missing_versions": matches["missing_versions"]}
        return {
            "facts": ctx.kb.search_facts(q, limit=limit),
            "chunks": ctx.kb.search_chunks(q, limit=limit),
        }

    @app.get("/api/kb/starter-asks")
    def kb_starter_asks(request: Request, count: int = Query(3, ge=1, le=8)) -> Dict[str, Any]:
        """开场推荐问题：每次调用都从知识库里随机抽，避免写死后过期。"""
        _check(request)
        return {"items": build_starter_asks(ctx.kb, count=count)}

    @app.get("/api/kb/export")
    def kb_export(request: Request) -> Response:
        _check(request)
        payload = _export_payload(ctx)
        body = json.dumps(payload, ensure_ascii=False, indent=2)
        return Response(
            content=body,
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="nte-rag_kb_export.json"'},
        )

    # ------------------------------------------------------------------
    # 数据源与更新
    # ------------------------------------------------------------------

    @app.get("/api/sources")
    def list_sources(request: Request) -> Dict[str, Any]:
        """只返回内置数据源。

        这里曾经有一个 `custom` 字段，把用户自己填的抓取地址拼成数据源返回——
        但抓取链路从头到尾没有消费过它（`ingest_sources` 只认内置 source_id），
        等于「能添加、能看到、永远不生效」。2026-09-23 移除：
        内置源目录是经过可爬性验证与来源分级的白名单，不受该流程约束的抓取入口
        会破坏 trust/consistency 的既有结论。用户补资料走两条既有路径：
        主题队列（联网搜索）与「手动添加」条目。
        """
        _check(request)
        catalog = get_sources(include_disabled=True)
        return {"builtin": catalog}

    @app.post("/api/update/run")
    def run_update(request: Request, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
        _check(request)
        topics = payload.get("topics")
        if isinstance(topics, str):
            topics = [topics]
        if topics is not None:
            if not isinstance(topics, list) or len(topics) > _MAX_LIST:
                raise HTTPException(status_code=400, detail=f"更新主题需要是最多 {_MAX_LIST} 项的列表")
            topics = [_checked_topic(topic) for topic in topics]
        for key in ("max_pages", "max_topics"):
            if key in payload:
                low, high = _NUMERIC_LIMITS["auto_update"][key + "_per_run"]
                value = payload[key]
                if type(value) is not int or not low <= value <= high:
                    raise HTTPException(status_code=400, detail=f"{key} 必须是 {low} 至 {high} 的整数")
        result = ctx.updater.trigger(
            topics=topics,
            trigger=str(payload.get("trigger") or "manual"),
            max_pages=payload.get("max_pages"),
            max_topics=payload.get("max_topics"),
        )
        return result

    @app.get("/api/update/status")
    def update_status(request: Request) -> Dict[str, Any]:
        _check(request)
        return ctx.updater.status()

    @app.get("/api/update/logs")
    def update_logs(request: Request, limit: int = Query(30, ge=1, le=500)) -> Dict[str, Any]:
        _check(request)
        return {"items": ctx.kb.list_update_logs(limit=limit)}

    @app.post("/api/update/sources")
    def run_source_ingest(request: Request, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
        """旧入口也走预览，必须明确选择来源与是否使用模型。"""
        _check(request)
        if ctx.updater.busy:
            raise HTTPException(status_code=409, detail="主题更新正在运行")
        try:
            return ctx.library.prepare("sources", selected=payload.get("source_ids"),
                                       per_source=payload.get("per_source_limit", 4),
                                       use_model=payload.get("use_model") is True)
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    # ------------------------------------------------------------------
    # 主题队列
    # ------------------------------------------------------------------

    @app.get("/api/topics")
    def list_topics(request: Request) -> Dict[str, Any]:
        _check(request)
        return {
            "configured": ctx.config.get("auto_update", "topics") or [],
            "queue": ctx.kb.list_topics(),
        }

    @app.post("/api/topics")
    def add_topic(request: Request, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        _check(request)
        topic = _checked_topic(payload.get("topic"))
        with ctx.config.staged(persist=True) as candidate:
            current = list(candidate.get("auto_update", "topics") or [])
            if topic not in current:
                if len(current) >= _MAX_LIST:
                    raise HTTPException(status_code=400, detail=f"更新主题最多 {_MAX_LIST} 条")
                current.append(topic)
                candidate.set("auto_update", "topics", current, autosave=False)
        return {"ok": True, "configured": current}

    @app.delete("/api/topics")
    def remove_topic(request: Request, topic: str = Query(...)) -> Dict[str, Any]:
        _check(request)
        with ctx.config.staged(persist=True) as candidate:
            current = [t for t in (candidate.get("auto_update", "topics") or []) if t != topic]
            candidate.set("auto_update", "topics", current, autosave=False)
        ctx.kb.remove_topic(topic)
        return {"ok": True, "configured": current}

    @app.delete("/api/topics/queue/{queue_id}")
    def remove_queued_topic(request: Request, queue_id: int) -> Dict[str, Any]:
        _check(request)
        if not ctx.kb.remove_queued_topic(queue_id):
            raise HTTPException(status_code=404, detail="补查任务已不存在")
        return {"ok": True}

    # ------------------------------------------------------------------

    return app


# ----------------------------------------------------------------------
# 辅助
# ----------------------------------------------------------------------


_SECRET_FIELDS = {
    "llm": {"api_key": "key_enc"},
    "embedding": {"api_key": "key_enc"},
    "search": {
        "bocha_key": "bocha_key_enc",
        "tavily_key": "tavily_key_enc",
        "serper_key": "serper_key_enc",
    },
}

# POST /api/config 是设置的唯一写入口，但改前它把请求体原样交给 update_section：
# 界面上那些 min/max 只是 HTML 属性，一条 curl 就能写进 top_k=999999 或
# temperature="abc"，而下游（store/rag/ingest）全都直接信这些数字——top_k 会变成
# 一次召回十万条，chunk_size=0 会让切片循环退化成死循环。这里按默认值的类型
# 收敛，并对已知数值键夹紧到界面声明的区间。
_NUMERIC_LIMITS: Dict[str, Dict[str, Any]] = {
    "llm": {"temperature": (0.0, 2.0), "max_tokens": (256, 32000), "timeout": (10, 600)},
    "embedding": {"batch_size": (1, 128)},
    "search": {"max_results": (3, 20), "timeout": (5, 120)},
    "answer": {
        "web_trigger_score": (0.0, 1.0),
        "max_web_pages": (1, 10),
        "min_web_pages": (1, 10),
    },
    "kb": {
        "top_k": (3, 30),
        "chunk_size": (200, 2000),
        "chunk_overlap": (0, 500),
        "min_relevance": (0.0, 1.0),
    },
    "auto_update": {
        "official_hours": (1, 168),
        "interval_hours": (1, 720),
        "max_pages_per_run": (1, 200),
        "max_topics_per_run": (1, 30),
    },
    "quality": {"min_page_chars": (50, 2000), "min_info_density": (0.0, 1.0)},
    "fetch": {"cooldown_seconds": (30, 86400), "wiki_min_interval": (1, 600)},
    "ui": {"port": (0, 65535), "wallpaper_dim": (0.0, 0.9)},
}
_MAX_STR = 4000
_MAX_LIST = 200
_MAX_LIST_ITEM = 200


def _checked_topic(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > _MAX_LIST_ITEM or "\0" in value:
        raise HTTPException(status_code=400, detail=f"主题须为 1 至 {_MAX_LIST_ITEM} 个字符的非空文本")
    return value.strip()


def _as_number(value: Any) -> Optional[float]:
    """把数字或纯数字字符串转成 float；布尔、NaN、inf 一律不算数字。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return number if math.isfinite(number) else None


def _coerce(value: Any, default: Any) -> Any:
    """把界面传来的值收敛成与默认值同类型；类型不合返回 None（调用方丢弃）。"""
    if isinstance(default, bool):
        return bool(value) if isinstance(value, (bool, int)) else None
    if isinstance(default, int):
        number = _as_number(value)
        return None if number is None else int(number)
    if isinstance(default, float):
        number = _as_number(value)
        return None if number is None else float(number)
    if isinstance(default, str):
        return value if isinstance(value, str) and len(value) <= _MAX_STR else None
    if isinstance(default, list):
        if not isinstance(value, list):
            return None
        return [str(item)[:_MAX_LIST_ITEM] for item in value[:_MAX_LIST] if isinstance(item, (str, int, float))]
    if isinstance(default, dict):
        return value if isinstance(value, dict) and len(value) <= 64 else None
    return None


def _extra_headers(value: Any) -> Dict[str, str]:
    if not isinstance(value, dict) or len(value) > 64:
        raise HTTPException(status_code=400, detail="自定义请求头必须为最多 64 项的对象")
    seen = {"host", "content-length", "transfer-encoding"}
    for name, content in value.items():
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9!#$%&'*+.^_\x60|~-]{1,256}", name)
                or name.lower() in seen or not isinstance(content, str) or len(content) > _MAX_STR
                or not re.fullmatch(r"[\x20-\x7e]*", content) or content != content.strip()):
            raise HTTPException(status_code=400, detail="自定义请求头格式不正确，或包含重复、禁止覆盖的字段")
        seen.add(name.lower())
    return dict(value)


def _sanitize_section(section: str, values: Dict[str, Any]) -> Dict[str, Any]:
    """只放进已知字段、类型正确的值；未知字段与坏值记一条日志后丢弃。"""
    defaults = DEFAULT_CONFIG.get(section) or {}
    limits = _NUMERIC_LIMITS.get(section) or {}
    clean: Dict[str, Any] = {}
    for key, value in values.items():
        if key in (_SECRET_FIELDS.get(section) or {}):
            if not isinstance(value, str):
                raise HTTPException(status_code=400, detail="密钥必须为字符串，清除时请传入空字符串")
            clean[key] = value.strip()
            continue
        if section == "llm" and key == "extra_headers":
            clean[key] = _extra_headers(value)
            continue
        if key not in defaults:
            _LOGGER.warning("[api] 配置 %s.%s 不是已知字段，已忽略", section, key)
            continue
        if section == "llm" and key == "local_no_key" and not isinstance(value, bool):
            raise HTTPException(status_code=400, detail="本机免密选项必须为布尔值")
        if section == "auto_update" and key == "official_hours":
            low, high = limits[key]
            if type(value) is not int or not low <= value <= high:
                raise HTTPException(status_code=400, detail=f"官网检查间隔须为 {low} 到 {high} 之间的整数小时")
        coerced = _coerce(value, defaults[key])
        if coerced is None:
            if section in ("llm", "embedding") and key in ("base_url", "provider", "preset"):
                # 丢弃地址却接受同一次提交中的密钥，会把新密钥配给旧服务。
                raise HTTPException(status_code=400, detail="模型服务地址或服务商格式不正确，请检查后重新提交")
            _LOGGER.warning("[api] 配置 %s.%s 的值类型不合法，已忽略", section, key)
            continue
        if key in limits:
            low, high = limits[key]
            coerced = min(max(coerced, low), high)
        clean[key] = coerced
    return clean


def _service_origin(section: str, values: Dict[str, Any]) -> tuple[str, str, Optional[int]]:
    """协议、主机或端口改变时，不能把已保存的凭据带到新地址。"""
    url = str(values.get("base_url") or "").strip()
    if not url:
        url = resolve_llm_endpoint(values)[1] if section == "llm" else DEFAULT_BASE_URLS["openai"]
    try:
        parsed = urlsplit(url)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None
                or "\\" in parsed.netloc or any(c.isspace() for c in parsed.netloc)):
            raise ValueError("invalid model endpoint")
        # 访问 port 时也会检查端口号的合法性。
        return parsed.scheme.lower(), parsed.hostname, parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="模型服务地址格式不正确，请填写完整的 HTTP 或 HTTPS 地址") from exc


def _apply_config(config: Config, payload: Dict[str, Any], persist: bool = True) -> None:
    """保存和连接测试共用同一套检查，只发布完整的配置。"""
    with config.staged(persist=persist) as candidate:
        _prepare_config(candidate, payload)


def _prepare_config(config: Config, payload: Dict[str, Any]) -> None:
    changes = {
        section: _sanitize_section(section, values)
        for section, values in payload.items()
        if isinstance(values, dict) and isinstance(DEFAULT_CONFIG.get(section), dict)
    }
    update = changes.get("auto_update", {})
    if update.get("official_sync") and update.get("official_watch"):
        raise HTTPException(status_code=400, detail="自动跟进和仅生成预览只能选择一种")
    if update.get("official_sync"):
        update["official_watch"] = False
    elif update.get("official_watch"):
        update["official_sync"] = False
    for section in ("llm", "embedding"):
        submitted = changes.get(section, {})
        if not {"base_url", "provider", "preset", "api_key", "local_no_key", "extra_headers"}.intersection(submitted):
            continue
        saved = config.section(section)
        # 单独清除密钥也须适用于旧版残缺的自定义配置。
        if submitted == {"api_key": ""}:
            if section == "llm" and local_default(saved.get("preset"), *resolve_llm_endpoint(saved)):
                submitted["local_no_key"] = True
            continue
        if section == "llm":
            # 探针和保存共用同一目标。只指定新预设时不沿用上一个服务的地址。
            if "preset" in submitted:
                preset = submitted["preset"]
                if not submitted.get("base_url", "").strip():
                    submitted["base_url"] = providers.default_base_url(preset)
                submitted.setdefault("provider", providers.protocol_of(preset))
            target = {**saved, **submitted}
            if not str(target.get("base_url") or "").strip() and not providers.default_base_url(str(target.get("preset") or "")):
                raise HTTPException(status_code=400, detail="请填写自定义模型服务的完整地址")
            local = local_default(target.get("preset"), *resolve_llm_endpoint(target))
            if submitted.get("local_no_key") is True and local:
                if submitted.get("api_key"):
                    raise HTTPException(status_code=400, detail="启用本机免密时请留空 API Key")
                submitted["api_key"] = ""
            elif not local or submitted.get("api_key"):
                submitted["local_no_key"] = False
            elif submitted.get("api_key") == "":
                submitted.setdefault("local_no_key", True)
        wanted = _service_origin(section, {**saved, **submitted})
        try:
            changed = wanted != _service_origin(section, saved)
        except HTTPException:
            # 仍可用新地址和新凭据修复磁盘中已有的错误地址。
            changed = True
        if section == "llm":
            # 自定义头也可能携带凭据。切换源时仅发送本次显式提供的值。
            previous = saved.get("extra_headers", {})
            if changed:
                submitted.setdefault("extra_headers", {})
            if "extra_headers" in submitted:
                headers = submitted["extra_headers"]
                for name in list(headers):
                    if sensitive_header(name) and headers[name] == HEADER_MASK:
                        if changed or not isinstance(previous, dict) or name not in previous:
                            raise HTTPException(status_code=400, detail="请为所选模型服务重新填写自定义认证头")
                        headers[name] = previous[name]
                _extra_headers(headers)
        if not changed or not config.has_secret("key_enc", section):
            continue
        submitted_key = submitted.get("api_key")
        stored_key = _section_key(config, section)
        brings_key = bool(submitted_key) and not secrets.is_mask_value(submitted_key, stored_key)
        clears_key = submitted_key == ""
        if not brings_key and not clears_key:
            raise HTTPException(
                status_code=400,
                detail="更换模型服务地址后需要重新填写 API Key（避免把已保存的密钥发送到新的地址）",
            )

    for section, values in changes.items():
        secret_fields = _SECRET_FIELDS.get(section, {})
        clean = {key: value for key, value in values.items() if key not in secret_fields}
        config.update_section(section, clean, autosave=False)
        for field, enc_field in secret_fields.items():
            if field in values:
                config.set_secret(enc_field, str(values[field] or ""), section=section, autosave=False)


def _section_key(config: Config, section: str) -> str:
    """取某个 section 当前生效的密钥明文（只在本次请求内用于比对，不落盘、不外传）。"""
    for enc_field in (_SECRET_FIELDS.get(section) or {}).values():
        value = config.get_secret(enc_field, section)
        if value:
            return value
    return ""


def _probe_config(config: Config, section: str, payload: Dict[str, Any]) -> Config:
    """给「测试连接 / 拉取可用模型」用的**一次性配置副本**，活配置一个字节都不改。

    改前是直接在活配置上 `_apply_config(ctx.config, ..., persist=False)`：base_url
    被剥掉、其余字段却真的写进了活配置内存，于是探针拿新协议打旧地址（结果误导），
    而且内存里的 provider/model 已经被改过、磁盘却没动，用户不点「保存」就一直是
    错位状态。副本的路径指向一个不存在的文件，调用方一律 persist=False。

    地址（base_url）的采用规则，改前是「一律丢弃请求体里的地址」：于是设置页填好
    地址与 Key、没点保存就点「拉取可用模型」，请求实际打的是上一次保存的地址，
    用户看到的是上游莫名其妙的报错；而首启向导每一步都先保存，所以同一件事在向导
    里能用、在设置页不能用。现在的规则：
    - 请求**带了新密钥**（不是本程序生成的掩码串）时，采用它带来的地址。密钥是请求
      方自己给的，不存在「拿用户已存的真实密钥去请求外部地址」这条外泄路径。
    - 没有新密钥、却要换到别的主机时（含「只换服务商」——预设表的地址一样是别的主机）
      直接拒绝并说明原因，而不是悄悄用旧地址或把旧密钥送到新主机。这与保存路径
      （_apply_config）的规则一致。
    - 其余情况（没有已存密钥可泄、或主机没变）用本次请求的地址，没有就用服务端的
      预设表（这部分数据不来自请求方），最后才是已存地址。

    请求体两种形态都认：每个已启用的探针接口只服务一个 section，界面发的就是该 section
    自己的字段（`llmPayload()` 直接是 `{preset, base_url, api_key…}`），而保存接口
    发的是套了一层的 `{llm: {…}}`。这里两种都接受，免得探针整份请求体都读不到、
    变成「拿旧配置探测」还报出旧地址的错。
    """
    values = payload.get(section) if isinstance(payload, dict) else None
    if not isinstance(values, dict):
        values = payload if isinstance(payload, dict) else None
    submitted = dict(values) if isinstance(values, dict) else {}

    probe = config.detached_copy()
    if submitted:
        _apply_config(probe, {section: submitted}, persist=False)
    return probe


def _scrub_any(value: Any) -> Any:
    """递归清洗任意结构里的字符串。

    「测试连接」类接口会把上游服务商返回的内容原样回传：有的服务商在 401 里
    会回显收到的 Authorization 头，搜索结果里也可能带上带 Key 的 URL。
    这里做最后一层兜底，确保响应体里不会出现密钥。
    """
    if isinstance(value, str):
        return secrets.scrub(value)
    if isinstance(value, dict):
        return {k: _scrub_any(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub_any(v) for v in value]
    return value


def _remember_gap(ctx: AppContext, question: str, retrieval: Dict[str, Any]) -> None:
    """把「本地答不上来」的问题自动排进主题队列，供后续自动更新补齐。"""
    try:
        if not retrieval or not ctx.config.get("answer", "auto_web", True):
            return
        best = float(retrieval.get("best_score") or 0)
        gap = str(retrieval.get("gap_query") or "").strip()
        if gap or (best < 0.2 and len(question.strip()) >= 4):
            ctx.kb.enqueue_topic((gap or question.strip())[:60], origin="chat", priority=3)
    except Exception:
        pass


def _record_reading(row: dict) -> str:
    """列表和写操作都取持久化字段。时间只有秒精度，同秒修改也要拦截。"""
    fields = {key: value for key, value in row.items() if key != "chunk_count"}
    return hashlib.sha256(json.dumps(fields, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _saved_fact(row: dict) -> dict:
    """返回与此次写入对应的指纹，供保存期间仍在编辑的草稿继续提交。"""
    return {"ok": True, "id": row["id"], "updated_at": row["updated_at"], "reading": _record_reading(row)}


def _check_revision(row: dict, reading: str | None, updated_at: str | None, *, deleting: bool = False) -> None:
    if ((deleting and not reading) or (reading and reading != _record_reading(row))
            or (updated_at and updated_at != row["updated_at"])):
        raise HTTPException(status_code=409, detail="记录已变动或缺少版本指纹，请刷新列表后重试")


def _manual_fields(data: dict) -> dict:
    limits = {"title": 240, "answer": KB_ANSWER_MAX_CHARS, "topic": 240, "tags": 1200, "source_url": 2048}
    values = {}
    for key in data:
        if key in ("updated_at", "reading"):
            continue
        if key not in limits or not isinstance(data[key], str) or len(data[key]) > limits[key] or "\0" in data[key]:
            raise HTTPException(status_code=400, detail="仅支持编辑标题、内容、标签、主题与来源，且需满足长度限制")
        value = data[key].strip()
        if key in ("title", "answer") and not value:
            raise HTTPException(status_code=400, detail="标题与内容都不能为空")
        if key == "source_url" and value:
            from ..core import provenance
            if not provenance.article_key(value):
                raise HTTPException(status_code=400, detail="来源请使用不含账号密码的 HTTP 或 HTTPS 网址")
        values[key] = value
    if not values:
        raise HTTPException(status_code=400, detail="没有可保存的内容")
    return values


def _archive_url(value: str) -> str:
    # 仅保留公开定位字段，查询串、账号及片段可能携带搜索词或临时授权。
    try:
        p = urlsplit(value or "")
        if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password or "\\" in value:
            return ""
        return p._replace(query="", fragment="").geturl()
    except (ValueError, UnicodeError):
        return ""


def _export_payload(ctx: AppContext) -> Dict[str, Any]:
    """可读的本地资料档案。与严格的增量导入格式、完整数据库恢复区分开。"""
    from ..core import provenance
    from ..core.library import counts
    with ctx.kb._lock:
        kb = ctx.kb
        facts = [dict(r) for r in kb._conn.execute(
            """SELECT id,title,answer,source_url,source_type,confidence,status,version,
                      extraction,effective_from,date_kind,supersedes_id FROM usable_facts ORDER BY id""")]
        docs = [dict(r) for r in kb._conn.execute(
            """SELECT id,url,title,source_type,fetched_at,updated_at,published_at,content_hash,status
               FROM usable_documents ORDER BY id""")]
        for fact in facts:
            fact["supporting_urls"] = [url for raw in provenance.links(kb, fact) if (url := _archive_url(raw))]
            fact["source_url"] = _archive_url(fact["source_url"])
        for doc in docs:
            doc["url"] = _archive_url(doc["url"])
            doc["chunks"] = [dict(r) for r in kb._conn.execute(
                "SELECT ord,text,status FROM chunks WHERE doc_id=? ORDER BY ord", (doc["id"],))]
        return {"exported_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "format": "nte-rag-archive/2",
                "version": __version__, "edition": kb.get_meta("data_edition"),
                "stats": counts(kb), "facts": facts, "documents": docs}
