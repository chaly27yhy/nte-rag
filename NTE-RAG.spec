# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 单文件窗口版。依赖和资源收集逻辑见 tools/spec_common.py。"""

import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve()  # noqa: F821
sys.path.insert(0, str(ROOT))

from tools.spec_common import analysis_options, exe_options

a = Analysis([str(ROOT / "run.py")], **analysis_options(ROOT, "onefile"))  # noqa: F821
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz, a.scripts, a.binaries, a.datas, [],
    upx_exclude=[], runtime_tmpdir=None, **exe_options(ROOT),
)
