# -*- coding: utf-8 -*-
"""
naver_draft_exe.py
-------------------
naver_draft.exe(PyInstaller 빌드)의 시작 파일이다. naver_draft.py는 고치지 않는다.
빌드 설정: 프로젝트 최상위의 naver_draft.spec

exe로 실행할 때 필요한 것만 맞춘 뒤 naver_draft.main()을 그대로 실행한다.
- 저장 위치: naver_draft.py는 파일 경로를 자기 위치(__file__) 기준으로 정한다.
  exe에서는 그 위치가 임시 압축 해제 폴더라서, 설정·처리 기록·로그인 정보·로그가
  실행할 때마다 사라진다. 그래서 그 경로들을 exe가 있는 폴더 기준으로 바꾼다.
- 출력: exe에서는 PYTHONUTF8/PYTHONUNBUFFERED 환경변수가 적용되지 않는다.
  news-bot 화면에 한글 로그가 깨지지 않고 한 줄씩 바로 나오도록 직접 맞춘다.
- 예비 브라우저: 설치된 Chrome이 없을 때 쓰는 크로미움을 exe 옆이나
  상위 폴더(news-bot exe 옆)의 ms-playwright에서 찾는다.
"""

import os
import sys
from pathlib import Path


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _fix_stdio() -> None:
    for name in ("stdin", "stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        try:
            if name == "stdin":
                stream.reconfigure(encoding="utf-8", errors="replace")
            else:
                stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        except (OSError, ValueError):
            pass


def _set_browser_path(base: Path) -> None:
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return
    for folder in (base / "ms-playwright", base.parent / "ms-playwright"):
        if folder.is_dir():
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(folder)
            return


def _rebase_paths(module, base: Path) -> None:
    """module 안의 경로 상수 중 module.BASE_DIR 아래에 있는 것을 base 아래로 옮긴다.
    (CONFIG_PATH, STATE_PATH, CREDENTIALS_PATH, LOG_DIR, IMAGE_TMP_DIR 등.
    naver_draft.py에 경로 상수가 새로 생겨도 BASE_DIR 기준이면 함께 옮겨진다.)"""
    old = module.BASE_DIR
    for name, value in list(vars(module).items()):
        if not isinstance(value, Path):
            continue
        try:
            rel = value.relative_to(old)
        except ValueError:
            continue
        setattr(module, name, base / rel)


def main() -> int:
    base = _base_dir()
    _fix_stdio()
    _set_browser_path(base)
    import naver_draft

    _rebase_paths(naver_draft, base)
    return naver_draft.main()


if __name__ == "__main__":
    sys.exit(main())
