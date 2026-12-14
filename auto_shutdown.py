# -*- coding: utf-8 -*-
"""
auto_shutdown.py
-----------------
설정 탭 '컴퓨터 자동종료'. Windows의 shutdown 명령으로 예약하고 취소한다.

- 예약: `shutdown /s /t 초` — 예약은 Windows가 들고 있으므로 이 프로그램을 닫아도 그대로 꺼진다.
  시간이 되면 열린 프로그램을 강제로 닫고 끈다 (/t가 0보다 크면 /f가 함께 적용된다).
- 취소: `shutdown /a`
"""

import os
import subprocess

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # 검은 콘솔 창을 띄우지 않는다
MAX_SECONDS = 315360000  # shutdown /t 최대값 (10년)


def _shutdown_exe() -> str:
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    path = os.path.join(system_root, "System32", "shutdown.exe")
    return path if os.path.isfile(path) else "shutdown"


def _run(*args) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            [_shutdown_exe(), *args],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=15,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as e:
        return -1, str(e)
    return proc.returncode, (proc.stderr or proc.stdout or "").strip()


def schedule(seconds: int) -> tuple[bool, str]:
    """seconds초 뒤 컴퓨터를 끄도록 예약한다. 이미 예약된 것이 있으면 지우고 새로 예약한다.
    반환: (성공 여부, 실패 이유)"""
    if os.name != "nt":
        return False, "Windows에서만 쓸 수 있습니다."
    seconds = int(seconds)
    if seconds < 1 or seconds > MAX_SECONDS:
        return False, "시간이 올바르지 않습니다."
    _run("/a")  # 기존 예약이 있으면 새 예약이 거부되므로 먼저 지운다 (없으면 실패해도 괜찮다)
    code, message = _run("/s", "/t", str(seconds))
    if code != 0:
        return False, message or f"shutdown 종료 코드 {code}"
    return True, ""


def cancel() -> tuple[bool, str]:
    """예약된 종료를 취소한다. 예약이 없었어도 성공으로 본다 (Windows 오류 1116)."""
    if os.name != "nt":
        return False, "Windows에서만 쓸 수 있습니다."
    code, message = _run("/a")
    if code in (0, 1116):
        return True, ""
    return False, message or f"shutdown 종료 코드 {code}"
