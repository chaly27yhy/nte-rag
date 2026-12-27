"""两种 PyInstaller 产物使用相同资源、动态依赖、排除项和窗口配置。

就地用 pkgutil / pathlib 枚举依赖，避免依赖收集钩子额外启动隔离进程。
项目资源仅包含前端和独立导出的发行种子，不收录开发设置和运行数据。
"""

import importlib
import pkgutil
from pathlib import Path

from tools.release_seed import write_release_seed


def submodules(package_name):
    """就地枚举某个包的全部子模块（等价于 collect_submodules，但不启子进程）。"""
    try:
        package = importlib.import_module(package_name)
    except Exception:
        return []
    names = [package_name]
    paths = list(getattr(package, "__path__", []) or [])
    if paths:
        for info in pkgutil.walk_packages(paths, package_name + "."):
            names.append(info.name)
    return names


def data_files(package_name):
    """就地收集某个包内的非 Python 数据文件。"""
    try:
        package = importlib.import_module(package_name)
    except Exception:
        return []
    collected = []
    for root in list(getattr(package, "__path__", []) or []):
        root_path = Path(root)
        if not root_path.is_dir():
            continue
        for path in root_path.rglob("*"):
            if not path.is_file() or path.suffix in (".py", ".pyc", ".pyo"):
                continue
            if "__pycache__" in path.parts:
                continue
            destination = Path(package_name) / path.relative_to(root_path).parent
            collected.append((str(path), str(destination)))
    return collected


def analysis_options(root: Path, variant: str) -> dict:
    from PyInstaller.utils.hooks import copy_metadata

    if variant not in ("onefile", "onedir"):
        raise ValueError("未知打包形式")
    datas = [
        (str(root / "app" / "web"), "app/web"),
    ]
    # 分发时一并带上上游 wheel 的许可证正文。
    datas += copy_metadata("regex")
    datas += copy_metadata("pillow")
    # 仓库种子保留审计档案，发行包只使用构建目录中的导出文件。
    archive = root / "seed" / "seed_kb.json"
    if archive.is_file():
        seed = write_release_seed(archive, root / "build" / "release-seed" / variant / archive.name)
        datas.append((str(seed), "seed"))

    # 随包收录正文和日期提取所需的数据文件。
    for package in ("trafilatura", "dateparser", "htmldate", "courlan"):
        datas += data_files(package)

    hiddenimports = [
        # uvicorn 的运行时子模块是动态导入的，必须显式声明
        "uvicorn.logging",
        "uvicorn.loops",
        "uvicorn.loops.auto",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols",
        "uvicorn.protocols.http",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.http.h11_impl",
        "uvicorn.protocols.websockets",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan",
        "uvicorn.lifespan.on",
        # pywebview 的 Windows 后端
        "webview.platforms.edgechromium",
        "webview.platforms.winforms",
        "clr_loader",
        "proxy_tools",
        "bottle",
    ]

    # trafilatura 内部有较多条件导入，整包纳入更稳
    hiddenimports += submodules("trafilatura")

    # 明确排除本项目用不到的重量级依赖，控制体积
    excludes = [
        "tkinter",
        "numpy",
        "pandas",
        "scipy",
        "matplotlib",
        "IPython",
        "pytest",
        "PyQt5",
        "PyQt6",
        "PySide2",
        "PySide6",
        "gi",
        "cefpython3",
        "notebook",
        "PyInstaller",
    ]
    return dict(
        pathex=[str(root)], binaries=[], datas=datas, hiddenimports=hiddenimports,
        hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=excludes, noarchive=False, optimize=0,
    )


def exe_options(root: Path) -> dict:
    # 版本资源由 tools/make_version_info.py 生成，必须传给 EXE。裸构建允许不生成版本资源。
    version_file = root / "assets" / "version_info.txt"
    return dict(
        name="NTE-RAG", debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
        console=False, disable_windowed_traceback=False, argv_emulation=False, target_arch=None,
        codesign_identity=None, entitlements_file=None, icon=str(root / "assets" / "icon.ico"),
        version=str(version_file) if version_file.is_file() else None,
    )
