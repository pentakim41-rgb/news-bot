# -*- coding: utf-8 -*-
"""
repo_size_monitor.py
--------------------
깃허브 저장소 용량을 확인해 800MB, 900MB를 넘을 때 한 번씩 알린다.
(깃허브는 저장소를 1GB 이하로 쓰기를 권장한다. 알림을 받으면 새 저장소를 만들어 바꾼다.)

- 용량은 GitHub API(repos/{owner}/{repo})의 size(KB)로 본다. 깃허브가 이 값을 바로바로
  고치지 않아 몇 시간 늦게 반영될 수 있다.
- 저장소마다 어디까지 알렸는지를 config.json의 github_size_alerts({"아이디/저장소": 800})에 남긴다.
  그래서 프로그램을 다시 켜도 같은 알림을 또 띄우지 않는다.
- 같은 이름으로 저장소를 다시 만들어 용량이 800MB 아래로 내려가면 기록을 지워 다음에 다시 알린다.
"""

import requests

ALERT_THRESHOLDS_MB = (800, 900)


def fetch_repo_size_mb(full_name: str, token: str = "") -> float:
    """저장소 용량(MB). full_name은 "아이디/저장소". 실패하면 예외."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "news-bot"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    resp = requests.get(f"https://api.github.com/repos/{full_name}", headers=headers, timeout=20)
    resp.raise_for_status()
    return float(resp.json().get("size", 0)) / 1024.0


def update_alert_state(state: dict, full_name: str, size_mb: float):
    """이번 용량으로 알려야 할 기준(800 또는 900)을 돌려주고 state를 고친다. 알릴 것이 없으면 None.
    800과 900을 한꺼번에 넘었으면 900만 한 번 알린다."""
    key = full_name.lower()
    if size_mb < ALERT_THRESHOLDS_MB[0]:
        state.pop(key, None)  # 새 저장소(또는 용량이 줄어든 저장소): 다음에 다시 알린다
        return None
    try:
        alerted = int(state.get(key, 0))
    except (TypeError, ValueError):
        alerted = 0
    reached = max(t for t in ALERT_THRESHOLDS_MB if size_mb >= t)
    if reached <= alerted:
        return None
    state[key] = reached
    return reached


def alert_message(full_name: str, size_mb: float, threshold: int) -> str:
    if threshold >= ALERT_THRESHOLDS_MB[-1]:
        head = f"깃허브 저장소 용량이 {threshold}MB를 넘었습니다. 곧 1GB입니다.\n지금 새 저장소로 바꿔 주세요."
    else:
        head = f"깃허브 저장소 용량이 {threshold}MB를 넘었습니다.\n새 저장소를 만들 준비를 해 주세요."
    return (
        f"{head}\n\n"
        f"저장소: {full_name}\n"
        f"지금 용량: 약 {size_mb:.0f}MB (깃허브 권장: 1GB 이하)\n\n"
        "바꿀 때는 아래 두 곳을 모두 새 저장소로 바꾸고 각각 저장하세요.\n"
        "  1. 깃허브 탭의 업로드 저장소\n"
        "  2. 네이버작업 탭 ② 계정의 저장소 이름"
    )
