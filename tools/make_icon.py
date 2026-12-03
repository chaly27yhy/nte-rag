"""把桌面界面使用的 PNG 图标导出为 Windows 多尺寸 ICO。

运行 python tools/make_icon.py 可更新 assets/icon.ico。--out 指定输出路径。
"""

from __future__ import annotations

import argparse
from io import BytesIO
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ARTWORK = PROJECT_ROOT / "app" / "web" / "icon.png"
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 Windows 应用图标")
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "assets" / "icon.ico")
    parser.add_argument("--force", action="store_true", help="即使输出内容相同也重新写入")
    args = parser.parse_args()

    try:
        from PIL import Image
    except ImportError:
        parser.exit(1, "生成图标需要 Pillow，请先安装项目的打包依赖。\n")

    encoded = BytesIO()
    with Image.open(ARTWORK) as image:
        if image.width != image.height or image.width < max(SIZES):
            parser.error("图标源图应为至少 256 像素的正方形")
        image.convert("RGBA").save(encoded, format="ICO", sizes=[(n, n) for n in SIZES])

    data = encoded.getvalue()
    if not args.force and args.out.is_file() and args.out.read_bytes() == data:
        print(f"图标已是最新：{args.out}")
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(data)
    print(f"已生成图标：{args.out}（{len(data)} 字节，{len(SIZES)} 种尺寸）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
