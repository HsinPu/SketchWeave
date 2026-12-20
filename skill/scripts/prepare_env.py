#!/usr/bin/env python3
"""SketchWeave 環境準備：在 skill 目錄建立 .venv 並安裝相依套件。

用法：
  python prepare_env.py --check   # 只檢查；缺東西回非零碼
  python prepare_env.py           # 缺什麼補什麼；末行輸出 ENV_PY=<路徑>

相依：opencv-python、numpy、Pillow、av（PyAV，選用：沒有 ffmpeg 時的備援編碼）
"""
from __future__ import annotations

import subprocess
import sys
import venv
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
VENV_ROOT = SKILL_ROOT / ".venv"

DEPS: dict[str, str] = {
    "cv2": "opencv-python",
    "numpy": "numpy",
    "PIL": "Pillow",
    "av": "av",
}


def interpreter_path() -> Path:
    if sys.platform.startswith("win"):
        return VENV_ROOT / "Scripts" / "python.exe"
    return VENV_ROOT / "bin" / "python"


def can_import(py: Path, name: str) -> bool:
    r = subprocess.run([str(py), "-c", f"import {name}"], capture_output=True)
    return r.returncode == 0


def main() -> int:
    check_only = "--check" in sys.argv
    py = interpreter_path()
    if not py.exists():
        if check_only:
            print(f"[miss] 尚未建立虛擬環境: {VENV_ROOT}")
            print("請執行: python scripts/prepare_env.py")
            return 1
        print(f"[..] 建立虛擬環境: {VENV_ROOT}")
        venv.create(str(VENV_ROOT), with_pip=True)
        print("[ok] 虛擬環境就緒")

    missing: list[str] = []
    for import_name, pip_name in DEPS.items():
        if can_import(py, import_name):
            print(f"[ok] {pip_name}")
        else:
            print(f"[miss] {pip_name}")
            missing.append(pip_name)

    if missing:
        if check_only:
            print(f"缺 {len(missing)} 個套件: {', '.join(missing)}")
            return 1
        print(f"[..] 安裝: {', '.join(missing)}")
        r = subprocess.run([str(py), "-m", "pip", "install", "--quiet", *missing],
                           capture_output=True, text=True)
        if r.returncode != 0:
            print("[err] 安裝失敗:\n" + (r.stderr or "")[-800:])
            return 1
        print("[ok] 安裝完成")

    print(f"\nENV_PY={py}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
