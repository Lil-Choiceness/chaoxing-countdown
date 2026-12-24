# -*- coding: utf-8 -*-
"""MiSans 字体安装器（打包入口，双击运行）。

只做「从官方下载 + 安装到当前用户」，不随安装包分发任何字体文件。
交互：双击后按提示等待安装完成，按回车关闭。
"""
from __future__ import annotations

import os
import sys


def _load_installer():
    try:
        import install_misans  # noqa: F401  （打包时作为模块一起打进 exe）
        return install_misans
    except ImportError:
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        import install_misans
        return install_misans


def main() -> int:
    print("=" * 56)
    print("  MiSans 字体安装器（作业倒计时）")
    print("  从小米官方下载 MiSans 并安装到当前用户，无需管理员权限。")
    print("=" * 56)
    print()
    installer = _load_installer()
    argv = list(sys.argv[1:])
    code = 0
    try:
        result = installer.main(argv)
        code = int(result or 0)
    except SystemExit as exc:  # argparse --help 等
        code = int(exc.code or 0)
    except Exception as exc:  # 顶层兜底，双击运行不闪退
        print(f"\n[错误] 安装失败：{exc}")
        code = 1
    print()
    print("安装完成，重新打开「作业倒计时」即可看到 MiSans 字体效果。"
          if code == 0 else "安装失败，请检查网络后重试。")
    try:
        input("按回车键关闭窗口…")
    except (EOFError, KeyboardInterrupt):
        pass
    return code


if __name__ == "__main__":
    sys.exit(main())
