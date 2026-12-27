"""资料维护接口。把客户端的文件、选项与真正写库的确认操作分开。"""

import sqlite3
from typing import Any, Dict

from fastapi import Body, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from ..core import player, transfer


def register_library(app, ctx, check):
    def perform(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)[:240]) from error
        except (OSError, sqlite3.Error, KeyError, TypeError, OverflowError) as error:
            raise HTTPException(status_code=409, detail="无法完成资料操作，请检查文件、剩余空间和资料库状态") from error

    def idle():
        if ctx.updater.busy:
            raise HTTPException(status_code=409, detail="主题更新正在运行，请在结束后重试")

    @app.get("/api/player")
    def player_view(request: Request):
        check(request)
        return perform(player.overview, ctx.kb)

    @app.post("/api/player/watch")
    def watch(request: Request, payload: Dict[str, Any] = Body(...)):
        check(request)
        return perform(player.watch, ctx.kb, payload.get("name"), payload.get("action"), payload.get("fingerprint"))

    @app.get("/api/library")
    def library_state(request: Request):
        check(request)
        return perform(ctx.library.status)

    @app.post("/api/library/official-sync")
    def sync_official(request: Request):
        check(request)
        idle()
        return perform(ctx.library.start_official)

    @app.post("/api/library/snapshots")
    def snapshot(request: Request):
        check(request)
        idle()
        return perform(ctx.library.backups.create)

    @app.delete("/api/library/snapshots/{key}")
    def delete_snapshot(request: Request, key: str):
        check(request)
        idle()
        return perform(ctx.library.delete_snapshot, key)

    @app.post("/api/library/preview")
    def preview(request: Request, payload: Dict[str, Any] = Body(...)):
        check(request)
        idle()
        mode = payload.get("mode")
        if mode not in ("builtin", "restore", "official", "sources"):
            raise HTTPException(status_code=400, detail="请选择预演类型")
        return perform(ctx.library.prepare, mode, snapshot=str(payload.get("snapshot") or ""),
                       selected=payload.get("source_ids"), per_source=payload.get("per_source_limit", 4),
                       use_model=payload.get("use_model") is True)

    @app.post("/api/library/export")
    def export_selected(request: Request, payload: Dict[str, Any] = Body(...)):
        check(request)
        return perform(transfer.export_pack, ctx.kb, payload.get("selected"))

    @app.post("/api/library/import")
    async def upload(request: Request):
        check(request)
        idle()
        content = bytearray()
        async for chunk in request.stream():
            if len(content) + len(chunk) > transfer.MAX_BYTES:
                raise HTTPException(status_code=413, detail="单次导入不能超过 8 MB")
            content.extend(chunk)
        return await run_in_threadpool(perform, ctx.library.prepare, "pack", raw=bytes(content))

    @app.post("/api/library/commit")
    def commit(request: Request, payload: Dict[str, Any] = Body(...)):
        check(request)
        idle()
        token = str(payload.get("token") or "")
        result = perform(ctx.library.apply, token)
        ctx._seed_status = {"status": "restored" if ctx.kb.get_meta("hold_seed") else "ready"}
        return result

    @app.post("/api/library/cancel")
    def cancel(request: Request, payload: Dict[str, Any] = Body(...)):
        check(request)
        perform(ctx.library.cancel, str(payload.get("token") or ""))
        return {"ok": True}

    @app.post("/api/library/review/{idx}")
    def review(request: Request, idx: int, payload: Dict[str, Any] = Body(...)):
        check(request)
        idle()
        handler = ctx.library.review_doc if payload.get("kind") == "document" else ctx.library.review
        return perform(handler, idx, payload.get("decision"), str(payload.get("digest") or ""))
