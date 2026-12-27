# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 便携目录窗口版。依赖和资源收集逻辑见 tools/spec_common.py。"""

import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve()  # noqa: F821
sys.path.insert(0, str(ROOT))

from tools.spec_common import analysis_options, exe_options

a = Analysis([str(ROOT / "run.py")], **analysis_options(ROOT, "onedir"))  # noqa: F821
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz, a.scripts, [], exclude_binaries=True, **exe_options(ROOT),
)
coll = COLLECT(  # noqa: F821
    exe, a.binaries, a.datas, strip=False, upx=False, upx_exclude=[], name="NTE-RAG",
)
