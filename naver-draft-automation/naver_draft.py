#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
네이버 블로그 자동화 (임시저장 / 지연 발행)

하는 일:
  - GitHub 저장소 posts/ 폴더에서 "오늘(KST) 날짜" 글을 찾는다.
  - 아직 처리하지 않은 글을 네이버 블로그 에디터에 붙여넣는다.
  - 발행 방식은 설정(publishDelayMinutes)으로 고른다.
      -1 : 임시저장만 (발행은 사용자가 직접)
       0 : 즉시 발행
      >0 : 네이버 예약 발행. 지금 시각 + 그만큼(분)을 10분 단위로 올린 시각을
           발행 창의 '예약'에 넣고 발행한다 (예: 21:03 + 10분 → 21:20)
  - 과거 날짜 글은 건드리지 않는다.
  - 테스트 모드에서 발행 방식을 고르면 비공개로 발행된다.

사용법:
  python naver_draft.py            # 오늘 글 처리 (일반 실행, 발행 방식은 config 따름)
  python naver_draft.py --login    # 첫 로그인 (사용자가 직접 로그인)
  python naver_draft.py --test     # 가장 최근 글 1개로 테스트 (제목에 [테스트] 표시)
  python naver_draft.py --dry-run  # 브라우저 없이 오늘 글 목록만 확인
  python naver_draft.py --force    # state.json 기록을 무시하고 다시 처리
  python naver_draft.py --clean-experience 목록.json --clean-mode check  # 발행된 글의 경험 문장 정리
  python naver_draft.py --publish-delay 10   # 발행 방식 지정 (-1 임시저장, 0 즉시, >0 분 뒤 발행)
"""

import argparse
import base64
import ctypes
import html as html_lib
import json
import logging
import os
import random
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
STATE_PATH = BASE_DIR / "state.json"
LOGIN_STATE_PATH = BASE_DIR / "login_state.json"
CREDENTIALS_PATH = BASE_DIR / "credentials.json"
LOGIN_ACCOUNT_PATH = BASE_DIR / "login_account.json"  # 지금 크롬에 로그인된 네이버 아이디 (계정 바꿈 확인용)
LOCK_PATH = BASE_DIR / ".run.lock"
LOG_DIR = BASE_DIR / "logs"
KST = timezone(timedelta(hours=9))

DEFAULT_CONFIG = {
    "repo": "pentakim41-rgb/navermake",
    "branch": "main",
    "postsDir": "posts",
    "blogId": "makeccm",
    "category": "최근이슈",
    "profileDir": "chrome-profile",
    "maxTags": 30,
    "checkDraftList": True,
    "headless": False,
    # 발행 방식: -1=임시저장만, 0=즉시 발행, >0=그만큼(분) 뒤 자동 발행
    "publishDelayMinutes": -1,
    # 일반 실행 시작 시 0~이 값(분) 사이 무작위 대기 후 확인 시작 (0이면 대기 없음)
    "scheduleJitterSeconds": 20,
    # 글 1개를 쓰는 데 걸리는 시간(분): 에디터를 연 뒤 발행 창을 열기 전까지를
    # 이 범위의 무작위 시간에 맞춰 천천히 진행한다 (본문 조각 사이 쉬기 + 천천히 훑어보기)
    "writeMinMinutes": 3,
    "writeMaxMinutes": 5,
}

log = logging.getLogger("naver_draft")


# ---------------------------------------------------------------------------
# 기본 유틸
# ---------------------------------------------------------------------------

def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception as e:  # noqa: BLE001
            print(f"config.json 읽기 실패, 기본값 사용: {e}")
    return cfg


def apply_account_slot(cfg: dict) -> int:
    """news-bot 네이버작업 탭의 2번, 3번 계정으로 실행할 때(환경변수 NAVER_ACCOUNT_SLOT=2 또는 3)
    그 계정 전용 로그인 정보 파일과 크롬 프로필을 쓴다. 계정마다 크롬 프로필이 따로라서
    계정을 바꿀 때 로그아웃·재로그인을 하지 않는다.
      credentials_2.json, login_state_2.json, login_account_2.json, chrome-profile-2 (3번도 같은 방식)
    NAVER_BLOG_ID가 있으면 config.json의 blogId 대신 그 블로그에 쓴다.
    NAVER_REPO("아이디/저장소")가 있으면 config.json의 repo 대신 그 저장소에서 글을 가져온다 (1번 계정도).
    1번 계정이거나 환경변수가 없으면 아무것도 바꾸지 않는다 (예전과 똑같이 동작).
    반환: 계정 번호 (1, 2, 3)"""
    global CREDENTIALS_PATH, LOGIN_STATE_PATH, LOGIN_ACCOUNT_PATH
    blog_id = os.environ.get("NAVER_BLOG_ID", "").strip()
    if blog_id:
        cfg["blogId"] = blog_id
    repo = os.environ.get("NAVER_REPO", "").strip()
    if repo:
        cfg["repo"] = repo
    raw = os.environ.get("NAVER_ACCOUNT_SLOT", "").strip()
    slot = int(raw) if raw in ("2", "3") else 1
    if slot == 1:
        return 1
    CREDENTIALS_PATH = CREDENTIALS_PATH.with_name(f"credentials_{slot}.json")
    LOGIN_STATE_PATH = LOGIN_STATE_PATH.with_name(f"login_state_{slot}.json")
    LOGIN_ACCOUNT_PATH = LOGIN_ACCOUNT_PATH.with_name(f"login_account_{slot}.json")
    cfg["profileDir"] = f"{cfg.get('profileDir', 'chrome-profile')}-{slot}"
    cfg["fallbackProfileDir"] = f"chromium-profile-{slot}"
    return slot


def max_posts_from_env() -> int | None:
    """news-bot이 한 번 실행에 쓸 글 수를 정해 줬으면(환경변수 NAVER_MAX_POSTS) 그 수. 없으면 None."""
    raw = os.environ.get("NAVER_MAX_POSTS", "").strip()
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value > 0 else None


def setup_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOG_DIR / f"{datetime.now(KST):%Y-%m-%d}.log"
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%H:%M:%S")
    log.setLevel(logging.INFO)
    log.handlers.clear()
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setFormatter(fmt)
    log.addHandler(fh)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    log.addHandler(sh)


def load_state() -> dict:
    if STATE_PATH.exists():
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                state = json.load(f)
            state.setdefault("processed", {})
            state.setdefault("test", [])
            return state
        except Exception as e:  # noqa: BLE001
            log.warning("state.json 읽기 실패, 새로 시작합니다: %s", e)
    return {"processed": {}, "test": []}


def save_state(state: dict) -> None:
    tmp = STATE_PATH.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    tmp.replace(STATE_PATH)


# ---------------------------------------------------------------------------
# 네이버 아이디/비밀번호 저장 (비밀번호는 Windows DPAPI로 암호화)
# ---------------------------------------------------------------------------

def mask_user_id(user_id: str) -> str:
    """로그용 아이디 마스킹. 예: makeccm -> ma***cm"""
    user_id = (user_id or "").strip()
    if len(user_id) <= 4:
        return (user_id[:1] + "***") if user_id else "(없음)"
    return f"{user_id[:2]}***{user_id[-2:]}"


def _dpapi_transform(data: bytes, protect: bool) -> bytes | None:
    """Windows DPAPI(CryptProtectData/CryptUnprotectData)로 암·복호화한다.

    현재 Windows 사용자 계정 기준으로 동작하므로, 암호화된 값은
    같은 PC의 같은 계정에서만 풀린다. 사용 불가 환경이면 None.
    """
    if os.name != "nt":
        return None
    try:
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [
                ("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_byte)),
            ]

        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        func = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
        func.argtypes = [
            ctypes.POINTER(DATA_BLOB),
            wintypes.LPCWSTR,
            ctypes.POINTER(DATA_BLOB),
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(DATA_BLOB),
        ]
        func.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p

        in_buffer = ctypes.create_string_buffer(data, len(data)) if data else ctypes.create_string_buffer(1)
        in_blob = DATA_BLOB(len(data), ctypes.cast(in_buffer, ctypes.POINTER(ctypes.c_byte)))
        out_blob = DATA_BLOB()
        ok = func(
            ctypes.byref(in_blob),
            None,
            None,
            None,
            None,
            0,
            ctypes.byref(out_blob),
        )
        if not ok:
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:  # noqa: BLE001
        return None


def save_credentials(user_id: str, password: str) -> bool:
    """아이디와 DPAPI로 암호화한 비밀번호를 credentials.json에 저장한다.

    비밀번호 평문은 절대 저장하지 않는다. DPAPI를 쓸 수 없으면
    저장하지 않고 경고만 남긴다.
    """
    user_id = (user_id or "").strip()
    if not user_id or not password:
        return False
    encrypted = _dpapi_transform(password.encode("utf-8"), protect=True)
    if encrypted is None:
        log.warning(
            "비밀번호 암호화(Windows DPAPI)를 사용할 수 없어 자격증명을 저장하지 않았습니다."
        )
        return False
    data = {
        "user_id": user_id,
        "password_dpapi_b64": base64.b64encode(encrypted).decode("ascii"),
        "save_credentials": True,
    }
    try:
        tmp = CREDENTIALS_PATH.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        tmp.replace(CREDENTIALS_PATH)
        log.info("아이디/비밀번호를 암호화해 저장했습니다. (아이디: %s)", mask_user_id(user_id))
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("자격증명 저장 실패: %s", e)
        return False


def load_credentials() -> tuple[str, str] | None:
    """저장된 (아이디, 비밀번호)를 복호화해 반환한다. 없거나 실패하면 None."""
    if not CREDENTIALS_PATH.exists():
        return None
    try:
        with open(CREDENTIALS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        user_id = str(data.get("user_id", "")).strip()
        encoded = str(data.get("password_dpapi_b64", ""))
        if not user_id or not encoded:
            return None
        decrypted = _dpapi_transform(base64.b64decode(encoded), protect=False)
        if decrypted is None:
            log.warning("저장된 비밀번호를 복호화하지 못했습니다. (다른 PC/계정에서 만든 파일일 수 있습니다)")
            return None
        return user_id, decrypted.decode("utf-8")
    except Exception as e:  # noqa: BLE001
        log.warning("자격증명 파일 읽기 실패: %s", e)
        return None


def delete_credentials() -> None:
    """저장된 자격증명 파일을 삭제한다."""
    try:
        if CREDENTIALS_PATH.exists():
            CREDENTIALS_PATH.unlink()
            log.info("저장된 아이디/비밀번호 파일을 삭제했습니다.")
    except OSError as e:
        log.warning("자격증명 파일 삭제 실패: %s", e)


def normalize_title(title: str) -> str:
    """제목 비교용 정규화: 공백/기호 제거, 소문자화."""
    return re.sub(r"[\s\W_]+", "", title, flags=re.UNICODE).lower()


def acquire_lock() -> bool:
    """동시에 두 번 실행되는 것을 막는다. 30분 넘은 잠금은 무시."""
    if LOCK_PATH.exists():
        try:
            age = time.time() - LOCK_PATH.stat().st_mtime
            if age < 30 * 60:
                log.info("이미 실행 중인 작업이 있어 종료합니다. (잠금 파일 %s)", LOCK_PATH.name)
                return False
            log.warning("오래된 잠금 파일을 무시하고 진행합니다.")
        except OSError:
            pass
    try:
        LOCK_PATH.write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        pass
    return True


def release_lock() -> None:
    try:
        LOCK_PATH.unlink(missing_ok=True)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# GitHub에서 글 가져오기
# ---------------------------------------------------------------------------

def http_get(url: str, accept: str = "application/vnd.github+json") -> bytes:
    # GitHub download_url에는 한글이 그대로 들어 있어 퍼센트 인코딩이 필요하다.
    url = urllib.parse.quote(url, safe=":/?&=%#")
    headers = {"User-Agent": "naver-draft-automation", "Accept": accept}
    # news-bot이 실행할 때 넘겨주는 깃허브 토큰 (비공개 저장소 읽기, 조회 횟수 제한 완화).
    # 없으면 지금처럼 토큰 없이 읽는다. 깃허브 주소에만 붙인다.
    token = os.environ.get("NAVER_GITHUB_TOKEN", "").strip()
    host = urllib.parse.urlsplit(url).hostname or ""
    if token and host in ("api.github.com", "raw.githubusercontent.com"):
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def _post_entry(name: str, path: str, is_file: bool) -> dict | None:
    """posts/ 바로 아래 항목 하나를 글 정보로 만든다. 이름이 YYYYMMDD_HHMMSS_로 시작해야 한다.
    - 폴더 글: posts/<폴더>/<글>.html  → 글 이름 = 폴더 이름
    - 파일 글: posts/<글>.html          → 글 이름 = 확장자를 뺀 파일 이름 (html_path에 파일 경로)"""
    if is_file:
        if not re.search(r"\.html?$", name, re.IGNORECASE):
            return None
        name = re.sub(r"\.html?$", "", name, flags=re.IGNORECASE)
    m = re.match(r"^(\d{8})_\d{6}_", name)
    if not m:
        return None
    entry = {"folder": name, "date": m.group(1), "path": path}
    if is_file:
        entry["html_path"] = path
    return entry


def github_list_post_folders(cfg: dict) -> list[dict]:
    """posts/ 아래 글 목록을 가져온다. 이름이 YYYYMMDD_HHMMSS_로 시작하는 것만 대상.
    글 폴더(posts/<폴더>/글.html)와 바로 들어 있는 글 파일(posts/<글>.html) 둘 다 읽는다."""
    repo = cfg["repo"]
    branch = cfg.get("branch", "main")
    posts_dir = cfg.get("postsDir", "posts")
    # contents API는 최대 1000개까지만 반환하므로, 폴더가 많아도 되는
    # git trees API를 먼저 쓰고 실패하면 contents API로 대체한다.
    folders = []
    try:
        url = f"https://api.github.com/repos/{repo}/git/trees/{urllib.parse.quote(branch)}?recursive=1"
        data = json.loads(http_get(url).decode("utf-8"))
        prefix = posts_dir.rstrip("/") + "/"
        for item in data.get("tree", []):
            path = item.get("path", "")
            if item.get("type") not in ("tree", "blob") or not path.startswith(prefix):
                continue
            name = path[len(prefix):]
            if "/" in name:
                continue
            entry = _post_entry(name, path, is_file=(item.get("type") == "blob"))
            if entry:
                folders.append(entry)
    except Exception as e:  # noqa: BLE001
        log.warning("trees API 실패, contents API로 대체합니다: %s", e)
        folders = []
    if not folders:
        url = (
            f"https://api.github.com/repos/{repo}/contents/"
            f"{urllib.parse.quote(posts_dir)}?ref={urllib.parse.quote(branch)}"
        )
        data = json.loads(http_get(url).decode("utf-8"))
        for item in data:
            if item.get("type") not in ("dir", "file"):
                continue
            entry = _post_entry(item.get("name", ""), item.get("path", ""),
                                is_file=(item.get("type") == "file"))
            if entry:
                folders.append(entry)
    folders.sort(key=lambda x: x["folder"])
    return folders


def fetch_post(cfg: dict, folder_info: dict) -> dict:
    """글의 .html 파일을 읽어 제목/본문/태그를 추출한다. 폴더 글이면 폴더 안의 .html을 찾는다."""
    repo = cfg["repo"]
    branch = cfg.get("branch", "main")
    if folder_info.get("html_path"):
        return _fetch_post_html(
            cfg, folder_info,
            raw_url=(f"https://raw.githubusercontent.com/{repo}/{branch}/"
                     f"{urllib.parse.quote(folder_info['html_path'])}"),
            filename=folder_info["html_path"].rsplit("/", 1)[-1],
        )
    folder_path = folder_info["path"] or f"{cfg.get('postsDir', 'posts')}/{folder_info['folder']}"
    url = (
        f"https://api.github.com/repos/{repo}/contents/"
        f"{urllib.parse.quote(folder_path)}?ref={urllib.parse.quote(branch)}"
    )
    items = json.loads(http_get(url).decode("utf-8"))
    html_item = None
    for item in items:
        if item.get("type") == "file" and item.get("name", "").lower().endswith(".html"):
            html_item = item
            break
    if html_item is None:
        raise RuntimeError(f"폴더 안에 .html 파일이 없습니다: {folder_info['folder']}")

    raw_url = html_item.get("download_url")
    if not raw_url:
        raw_url = (
            f"https://raw.githubusercontent.com/{repo}/{branch}/"
            f"{urllib.parse.quote(html_item['path'])}"
        )
    return _fetch_post_html(cfg, folder_info, raw_url=raw_url, filename=html_item["name"])


def _fetch_post_html(cfg: dict, folder_info: dict, raw_url: str, filename: str) -> dict:
    raw_html = http_get(raw_url, accept="text/html").decode("utf-8", errors="replace")

    title = extract_title(raw_html) or title_from_filename(filename)
    body_html = extract_body_html(raw_html, raw_url)
    # 브랜드커넥트 상품 이미지는 BRAND_IMAGE_TYPE 크기 주소로 바꾸고 (에디터가 스타일 크기를 무시함),
    # 이미지 아래 글은 상품명 한 줄만 남긴다
    body_html = simplify_brand_cards(resize_brand_images(body_html))
    # 테마 장식 글자('Editorial' 등)와 소제목 앞 순서 번호(01, 02 …)는 빼고,
    # 첫 소제목 위에 빈 줄 2개 (윗줄과 붙어 보이지 않게)
    body_html = remove_subheading_numbers(remove_theme_labels(body_html))
    body_html = add_gap_before_first_subheading(body_html)
    body_html = avoid_link_preview_cards(body_html)
    plain_text = html_to_text(body_html)
    tags = extract_tags(raw_html, cfg.get("maxTags", 30))
    return {
        "folder": folder_info["folder"],
        "date": folder_info["date"],
        "title": title,
        "body_html": body_html,
        "plain_text": plain_text,
        "tags": tags,
        "raw_url": raw_url,
    }


def extract_title(raw_html: str) -> str:
    m = re.search(r"<h1[^>]*>(.*?)</h1>", raw_html, re.IGNORECASE | re.DOTALL)
    if not m:
        m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.IGNORECASE | re.DOTALL)
    if not m:
        return ""
    return clean_text(m.group(1))


def title_from_filename(filename: str) -> str:
    name = re.sub(r"\.html?$", "", filename, flags=re.IGNORECASE)
    name = re.sub(r"^\d{8}_\d{6}_", "", name)
    name = re.sub(r"_\d{8}_\d{6}$", "", name)
    return name.replace("_", " ").strip()


def extract_body_html(raw_html: str, raw_url: str) -> str:
    m = re.search(r"<body[^>]*>(.*)</body>", raw_html, re.IGNORECASE | re.DOTALL)
    body = m.group(1) if m else raw_html
    # 에디터가 어차피 지우는 style/script/head는 미리 제거
    body = re.sub(r"<style[^>]*>.*?</style>", "", body, flags=re.IGNORECASE | re.DOTALL)
    body = re.sub(r"<script[^>]*>.*?</script>", "", body, flags=re.IGNORECASE | re.DOTALL)
    body = re.sub(r"<head[^>]*>.*?</head>", "", body, flags=re.IGNORECASE | re.DOTALL)
    # 상대 경로 이미지 주소를 절대 주소로 변환
    base = raw_url.rsplit("/", 1)[0] + "/"

    def fix_src(match: re.Match) -> str:
        quote, src = match.group(1), match.group(2)
        if re.match(r"^(https?:)?//|^data:", src):
            return match.group(0)
        return f"src={quote}{urllib.parse.urljoin(base, src)}{quote}"

    body = re.sub(r"""src=(["'])([^"']+)\1""", fix_src, body, flags=re.IGNORECASE)
    return body.strip()


# 본문 이미지 처리.
# 네이버 에디터에 HTML로 붙여넣으면 data:image(HTML 안에 넣은 이미지)는 버려진다. 그래서 본문 이미지는
# 실제 파일로 만들어 에디터의 '사진' 버튼으로 올리고, 본문은 이미지 기준으로 조각내
# [조각0] 이미지1 [조각1] 이미지2 ... [마지막 조각] 순서로 넣는다.
# 단, 링크 안에 있는 주소 이미지(브랜드커넥트 상품 카드)는 예전처럼 HTML 조각에 그대로 두고 붙여넣는다.
# 그래야 이미지에 상품 링크가 걸린다. 크기는 주소의 type 값으로 정한다 (BRAND_IMAGE_TYPE).
IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE | re.DOTALL)
DATA_URI_RE = re.compile(r"^data:image/([a-zA-Z0-9.+-]+);base64,(.*)$", re.IGNORECASE | re.DOTALL)
IMAGE_TMP_DIR = BASE_DIR / "tmp_images"
_UPLOAD_EXT = {"jpeg": "jpg", "jpg": "jpg", "png": "png", "gif": "gif"}


def _tag_attr(tag: str, name: str) -> str:
    m = re.search(rf"""\b{name}\s*=\s*(["'])(.*?)\1""", tag, re.IGNORECASE | re.DOTALL)
    return html_lib.unescape(m.group(2)).strip() if m else ""


def _move_figcaptions_to_img(body_html: str) -> str:
    """<figure> 안 이미지의 <figcaption> 글을 img의 data-nb-caption 속성으로 옮기고 figcaption은 뺀다.
    (캡션은 이미지를 올린 뒤 이미지 아래 문단으로 따로 넣는다)"""

    def fix_figure(m: re.Match) -> str:
        inner = m.group(0)
        cap = re.search(r"<figcaption\b[^>]*>(.*?)</figcaption>", inner, re.IGNORECASE | re.DOTALL)
        if not cap or not IMG_TAG_RE.search(inner):
            return inner
        caption = html_lib.escape(clean_text(cap.group(1)))
        inner = inner.replace(cap.group(0), "", 1)
        return IMG_TAG_RE.sub(lambda t: t.group(0)[:4] + f' data-nb-caption="{caption}"' + t.group(0)[4:],
                              inner, count=1)

    return re.sub(r"<figure\b.*?</figure>", fix_figure, body_html, flags=re.IGNORECASE | re.DOTALL)


def _open_anchor_tags(html_text: str) -> str:
    """끝까지 닫히지 않은 <a ...> 여는 태그들. 이미지에서 잘린 링크(브랜드커넥트 카드 등)를
    다음 조각 앞에 다시 열어 글자 링크가 살아 있게 한다."""
    stack: list[str] = []
    for m in re.finditer(r"<a\b[^>]*>|</a\s*>", html_text, re.IGNORECASE):
        if m.group(0).lower().startswith("</a"):
            if stack:
                stack.pop()
        else:
            stack.append(m.group(0))
    return "".join(stack)


def _is_linked_url_image(src: str, html_before: str) -> bool:
    """링크(<a>) 안에 있는 주소(http/https) 이미지인지. 브랜드커넥트 상품 카드 이미지가 여기에 해당한다."""
    return bool(re.match(r"^https?://", src, re.IGNORECASE)) and bool(_open_anchor_tags(html_before))


def _ascii_url(url: str) -> str:
    """주소 속 한글·공백만 퍼센트 인코딩한다. 이미 인코딩된 %xx와 주소 기호는 그대로 둔다.
    (깃허브 이미지 주소에는 글 폴더 이름의 한글이 그대로 들어 있다)"""
    return urllib.parse.quote(url, safe="!#$%&'()*+,/:;=?@[]~")


def _image_bytes(src: str) -> tuple[bytes, str] | None:
    """img src를 (바이트, 형식)으로. data:image는 디코딩, http(s)는 내려받는다. 못 쓰는 src는 None."""
    m = DATA_URI_RE.match(src)
    if m:
        return base64.b64decode(re.sub(r"\s+", "", m.group(2))), m.group(1).lower()
    if re.match(r"^https?://", src, re.IGNORECASE):
        req = urllib.request.Request(_ascii_url(src), headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            ctype = resp.headers.get_content_type()
            data = resp.read()
        if not ctype.startswith("image/"):
            raise ValueError(f"이미지가 아닙니다 ({ctype}): {src[:80]}")
        return data, ctype.split("/", 1)[1].lower()
    return None


def _uploadable(data: bytes, subtype: str) -> tuple[bytes, str]:
    """네이버에 올릴 형식으로. jpg/png/gif는 그대로, webp 등은 JPEG로 바꾼다 (Pillow가 없으면 그대로)."""
    if subtype in _UPLOAD_EXT:
        return data, _UPLOAD_EXT[subtype]
    try:
        import io

        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            buf = io.BytesIO()
            im.convert("RGB").save(buf, "JPEG", quality=92)
            return buf.getvalue(), "jpg"
    except Exception as e:  # noqa: BLE001
        log.warning("이미지를 JPEG로 바꾸지 못해 원래 형식(%s)으로 올립니다: %s", subtype, e)
        return data, re.sub(r"[^a-z0-9]", "", subtype) or "img"


def post_image_dir(folder: str) -> Path:
    """글 하나의 본문 이미지를 잠깐 저장하는 폴더."""
    return IMAGE_TMP_DIR / re.sub(r"[^\w.-]", "_", folder)[:80]


def build_post_parts(body_html: str, folder: str) -> tuple[list[str], list[dict]]:
    """본문 이미지를 임시 파일로 저장하고, 본문을 그 이미지 기준으로 조각낸다.
    반환: (조각 목록, 이미지 목록). 조각 수 = 이미지 수 + 1.
    링크 안의 주소 이미지(브랜드커넥트)는 올리지 않고 조각 HTML에 그대로 남긴다. 그 밖의 <img>는 조각에 없다.
    이미지: {"path", "caption"}. 이미지를 못 받으면 예외 (이미지 수가 안 맞으면 발행하지 않으므로)."""
    # 한 번에 글 하나만 처리하므로(잠금 파일), 앞서 실패한 글이 남긴 임시 이미지도 함께 지운다
    shutil.rmtree(IMAGE_TMP_DIR, ignore_errors=True)
    work_dir = post_image_dir(folder)
    work_dir.mkdir(parents=True, exist_ok=True)

    html_src = _move_figcaptions_to_img(body_html)
    parts: list[str] = []
    images: list[dict] = []
    pending = ""
    pos = 0
    for m in IMG_TAG_RE.finditer(html_src):
        tag = m.group(0)
        src = _tag_attr(tag, "src")
        if _is_linked_url_image(src, html_src[:m.start()]):
            continue  # 브랜드커넥트 이미지: 예전처럼 HTML로 붙여넣는다 (다음 조각에 그대로 들어감)
        pending += html_src[pos:m.start()]
        pos = m.end()
        index = len(images) + 1
        try:
            got = _image_bytes(src)
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(f"이미지 {index}을 가져오지 못했습니다: {e}") from e
        if got is None:
            log.warning("쓸 수 없는 이미지 주소라 뺍니다: %s", src[:80])
            continue
        data, ext = _uploadable(*got)
        path = work_dir / f"image_{index:02d}.{ext}"
        path.write_bytes(data)
        images.append({"path": path, "caption": _tag_attr(tag, "data-nb-caption")})
        parts.append(pending)
        pending = _open_anchor_tags(pending)  # 잘린 링크는 다음 조각에서 다시 연다
    pending += html_src[pos:]
    parts.append(pending)
    return parts, images


# 브랜드커넥트 상품 이미지 크기: 네이버 쇼핑 이미지(pstatic.net) 주소의 type 값.
# m320 → 가로세로 320px 안에 맞춤. (f320·w320은 없는 크기라 404가 난다. 바꾸기 전에 주소가 열리는지 확인한다)
BRAND_IMAGE_TYPE = "m320"


def _url_ok(url: str) -> bool:
    try:
        req = urllib.request.Request(_ascii_url(url), headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status == 200 and resp.headers.get_content_type().startswith("image/")
    except Exception:  # noqa: BLE001
        return False


def resize_brand_images(body_html: str) -> str:
    """링크 안의 네이버 쇼핑 이미지(브랜드커넥트 상품 이미지) 주소를 BRAND_IMAGE_TYPE 크기로 바꾼다.
    네이버 에디터는 붙여넣은 이미지의 스타일 크기를 무시하고 이미지 원래 크기로 넣는다.
    원본 주소(o1000 = 1000px)면 본문 너비만큼 크게 나오므로, 이미지 자체를 원하는 크기로 받는다."""

    def repl(m: re.Match) -> str:
        tag = m.group(0)
        src = re.search(r"""\bsrc\s*=\s*(["'])(https?://[^"']+)\1""", tag, re.IGNORECASE)
        if not src or not re.match(r"https?://[^/]*\.pstatic\.net/", src.group(2), re.IGNORECASE):
            return tag
        if not _open_anchor_tags(m.string[:m.start()]):
            return tag  # 링크 밖의 이미지는 브랜드커넥트 상품 이미지가 아니다
        old_url = html_lib.unescape(src.group(2))
        if re.search(r"[?&]type=", old_url):
            new_url = re.sub(r"([?&])type=[^&]*", rf"\g<1>type={BRAND_IMAGE_TYPE}", old_url)
        else:
            new_url = old_url + ("&" if "?" in old_url else "?") + f"type={BRAND_IMAGE_TYPE}"
        if new_url == old_url or not _url_ok(new_url):
            return tag
        q = src.group(1)
        return tag.replace(src.group(0), f"src={q}{html_lib.escape(new_url)}{q}", 1)

    return IMG_TAG_RE.sub(repl, body_html)


def remove_theme_labels(body_html: str) -> str:
    """글 디자인(테마)이 넣는 영어 장식 글자를 뺀다: 'Editorial'(기본), 'FEATURE'·'Cover Image'(매거진),
    'PREMIUM EDITION'(다크모드). 블로그 글에서는 본문과 상관없는 글자로 보인다."""
    body_html = re.sub(
        r"""<(div|span)\b[^>]*\bclass\s*=\s*(["'])[^"']*\b(?:minimal-mark|premium-top|badge)\b[^"']*\2[^>]*>.*?</\1>""",
        "",
        body_html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    return re.sub(
        r"<figcaption\b[^>]*>\s*Cover Image\s*</figcaption>",
        "",
        body_html,
        flags=re.IGNORECASE,
    )


def remove_subheading_numbers(body_html: str) -> str:
    """소제목 앞 순서 번호(01, 02 …)를 뺀다. 글 HTML은 테마에 따라 <span class="h2-mark">01</span>이나
    <span class="section-num">01</span>로 번호를 붙이는데, 에디터에서는 번호가 소제목 글자에 붙어
    '0230억 손실'처럼 보인다."""
    body_html = re.sub(
        r"""<span\b[^>]*\bclass\s*=\s*(["'])[^"']*\b(?:h2-mark|section-num)\b[^"']*\1[^>]*>.*?</span>""",
        "",
        body_html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    # 그 밖의 형태: 소제목 맨 앞의 숫자만 든 span (예: <h2><span>03</span>제목</h2>)
    return re.sub(
        r"(<h[2-6]\b[^>]*>\s*)<span\b[^>]*>\s*\d{1,2}[.)]?\s*</span>",
        r"\1",
        body_html,
        flags=re.IGNORECASE,
    )


def add_gap_before_first_subheading(body_html: str, lines: int = 2) -> str:
    """첫 번째 소제목(h2~h6) 위에 빈 줄을 넣는다. 에디터에 붙여넣으면 소제목 위 여백(CSS)이 없어져
    바로 윗줄과 붙어 보이기 때문이다. (다른 소제목 위에는 구분선이 있어 간격이 있다)"""
    m = re.search(r"<h[2-6]\b", body_html, re.IGNORECASE)
    if not m:
        return body_html
    return body_html[:m.start()] + "<p>&nbsp;</p>" * lines + body_html[m.start():]


BRAND_CARD_RE = re.compile(
    r"""<div\b[^>]*\bclass\s*=\s*(["'])[^"']*\bbrand-og-card\b[^"']*\1[^>]*>.*?</a>\s*</div>""",
    re.IGNORECASE | re.DOTALL,
)


def simplify_brand_cards(body_html: str) -> str:
    """브랜드커넥트 카드를 '링크 걸린 상품 이미지' + '링크 걸린 상품명 한 줄'로 바꾸고 가운데 정렬한다.
    카드 아래 글 3줄(상품명·스토어명·naver.me) 중 상품명만 남긴다.
    상품명 줄 뒤에는 빈 줄을 둔다: 링크만 있는 줄 바로 뒤에 구분선(<hr>) 등이 오면
    네이버 에디터가 그 링크로 미리보기 카드를 하나 더 만든다."""

    def repl(m: re.Match) -> str:
        card = m.group(0)
        anchor = re.search(r"<a\b[^>]*>", card, re.IGNORECASE)
        img = IMG_TAG_RE.search(card)
        if not anchor or not img:
            return card
        center = ' align="center" style="text-align:center;"'  # 가운데 정렬 (에디터가 이 정렬을 따른다)
        out = f'<div class="brand-og-card"{center}>{anchor.group(0)}{img.group(0)}</a></div>'
        title = re.search(
            r"""<div\b[^>]*\bclass\s*=\s*(["'])[^"']*\bbrand-og-title\b[^"']*\1[^>]*>(.*?)</div>""",
            card,
            re.IGNORECASE | re.DOTALL,
        )
        if title and clean_text(title.group(2)):
            out += f'<p class="brand-og-title"{center}>{anchor.group(0)}{title.group(2).strip()}</a></p>'
            out += "<p>&nbsp;</p>"  # 링크 미리보기 카드가 생기지 않게
        return out

    return BRAND_CARD_RE.sub(repl, body_html)


def avoid_link_preview_cards(body_html: str) -> str:
    """링크만 있는 문단 바로 뒤에 구분선(<hr>)이 오면 사이에 빈 줄을 넣는다.
    그대로 붙여넣으면 네이버 에디터가 그 링크로 미리보기 카드를 하나 더 만든다."""
    return re.sub(
        r"(<p\b[^>]*>\s*<a\b[^>]*>(?:(?!</?p\b).)*?</a>\s*</p>)(\s*<hr\b)",
        r"\1<p>&nbsp;</p>\2",
        body_html,
        flags=re.IGNORECASE | re.DOTALL,
    )


def clean_text(fragment: str) -> str:
    text = re.sub(r"<[^>]+>", " ", fragment)
    text = html_lib.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def html_to_text(body_html: str) -> str:
    text = re.sub(r"(?i)<br\s*/?>", "\n", body_html)
    text = re.sub(r"(?i)</(p|div|h[1-6]|li|tr)>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html_lib.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_tags(raw_html: str, max_tags: int) -> list[str]:
    tags: list[str] = []
    # 1순위: 본문 끝 태그 영역의 #태그
    for m in re.finditer(r">#([^<\s·]+)<", raw_html):
        tag = html_lib.unescape(m.group(1)).strip()
        if tag and tag not in tags:
            tags.append(tag)
    # 2순위: meta keywords
    if not tags:
        m = re.search(
            r"""<meta[^>]+name=["']keywords["'][^>]+content=["']([^"']+)["']""",
            raw_html,
            re.IGNORECASE,
        )
        if m:
            for part in re.split(r"[,·]", m.group(1)):
                tag = part.strip().lstrip("#")
                if tag and tag not in tags:
                    tags.append(tag)
    return tags[:max_tags]


def fetch_published_titles(blog_id: str) -> set[str]:
    """네이버 블로그 RSS에서 최근 발행 글 제목을 가져온다 (중복 방지 보조)."""
    titles: set[str] = set()
    try:
        xml = http_get(
            f"https://rss.blog.naver.com/{blog_id}.xml", accept="application/rss+xml"
        ).decode("utf-8", errors="replace")
        found = re.findall(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", xml, re.DOTALL)
        for t in found[1:]:  # 첫 번째는 채널 제목
            titles.add(normalize_title(html_lib.unescape(t)))
        log.info("발행 글 제목 %d개를 RSS에서 확인했습니다.", len(titles))
    except Exception as e:  # noqa: BLE001
        log.warning("RSS 제목 확인 실패 (계속 진행): %s", e)
    return titles


# ---------------------------------------------------------------------------
# 브라우저 (Playwright)
# ---------------------------------------------------------------------------

def launch_context(playwright, cfg: dict):
    """사용자 PC의 실제 Chrome + 전용 프로필로 실행. 실패하면 내장 Chromium 시도."""
    profile_dir = BASE_DIR / cfg.get("profileDir", "chrome-profile")
    profile_dir.mkdir(parents=True, exist_ok=True)
    common = dict(
        user_data_dir=str(profile_dir),
        headless=bool(cfg.get("headless", False)),
        locale="ko-KR",
        args=["--disable-blink-features=AutomationControlled"],
    )
    try:
        ctx = playwright.chromium.launch_persistent_context(channel="chrome", **common)
        log.info("시스템 Chrome으로 실행했습니다. (프로필: %s)", profile_dir)
        return ctx
    except Exception as e:  # noqa: BLE001
        log.warning("시스템 Chrome 실행 실패, 내장 Chromium으로 시도합니다: %s", e)
        fallback_dir = BASE_DIR / cfg.get("fallbackProfileDir", "chromium-profile")
        fallback_dir.mkdir(parents=True, exist_ok=True)
        common["user_data_dir"] = str(fallback_dir)
        ctx = playwright.chromium.launch_persistent_context(**common)
        log.info("내장 Chromium으로 실행했습니다. (프로필: %s)", fallback_dir)
        return ctx


def cookie_names(context) -> set[str]:
    try:
        return {c["name"] for c in context.cookies()}
    except Exception:  # noqa: BLE001
        return set()


def is_logged_in(context, page=None) -> bool:
    # 브라우저를 새로 켠 직후에는 쿠키가 아직 안 읽힐 수 있어
    # 네이버 페이지를 한 번 열고 나서 확인한다.
    if page is not None:
        try:
            page.goto("https://www.naver.com", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1500)
        except Exception:  # noqa: BLE001
            pass
    names = cookie_names(context)
    log.info("로그인 쿠키 확인: NID_AUT=%s, NID_SES=%s", "NID_AUT" in names, "NID_SES" in names)
    return "NID_AUT" in names or "NID_SES" in names


def save_login_state(context) -> None:
    """로그인 쿠키를 파일로도 저장해 둔다 (프로필에 안 남는 경우 대비)."""
    try:
        context.storage_state(path=str(LOGIN_STATE_PATH))
        log.info("로그인 상태를 파일에 저장했습니다.")
    except Exception as e:  # noqa: BLE001
        log.warning("로그인 상태 저장 실패: %s", e)


def restore_login_state(context) -> None:
    """저장해 둔 로그인 쿠키를 브라우저에 다시 넣어 준다."""
    if not LOGIN_STATE_PATH.exists():
        return
    try:
        import json

        with open(LOGIN_STATE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        cookies = data.get("cookies", [])
        if cookies:
            context.add_cookies(cookies)
            log.info("저장된 로그인 쿠키 %d개를 복원했습니다.", len(cookies))
    except Exception as e:  # noqa: BLE001
        log.warning("로그인 상태 복원 실패: %s", e)


def load_login_account() -> str:
    """지금 크롬 프로필에 로그인된 네이버 아이디. 모르면 ""."""
    try:
        with open(LOGIN_ACCOUNT_PATH, encoding="utf-8") as f:
            return str(json.load(f).get("user_id", "")).strip()
    except Exception:  # noqa: BLE001
        return ""


def save_login_account(user_id: str) -> None:
    """로그인에 성공한 아이디를 적어 둔다. 아이디를 모르면(직접 로그인) 기록을 지운다."""
    user_id = (user_id or "").strip()
    try:
        if not user_id:
            LOGIN_ACCOUNT_PATH.unlink(missing_ok=True)
            return
        with open(LOGIN_ACCOUNT_PATH, "w", encoding="utf-8") as f:
            json.dump({"user_id": user_id}, f, ensure_ascii=False)
    except OSError as e:
        log.warning("로그인 아이디 기록 실패: %s", e)


def switch_account_if_needed(context, page, want_id: str, when_unknown: bool) -> bool:
    """크롬에 로그인된 계정이 want_id와 다르면 로그아웃하고 로그인 쿠키를 지운다.
    로그인된 계정을 모를 때(기록 없음)는 when_unknown이 True일 때만 로그아웃한다.
    반환: 로그아웃했으면 True."""
    want_id = (want_id or "").strip()
    current = load_login_account()
    if not want_id or current.lower() == want_id.lower():
        return False
    if not current and not when_unknown:
        return False
    log.info(
        "로그인된 계정(%s)과 사용할 아이디(%s)가 달라 로그아웃 후 다시 로그인합니다.",
        mask_user_id(current) if current else "알 수 없음",
        mask_user_id(want_id),
    )
    try:
        page.goto("https://nid.naver.com/nidlogin.logout", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1000)
    except Exception:  # noqa: BLE001
        pass
    try:
        context.clear_cookies()
    except Exception as e:  # noqa: BLE001
        log.warning("쿠키 삭제 실패: %s", e)
    try:
        LOGIN_STATE_PATH.unlink(missing_ok=True)
    except OSError:
        pass
    save_login_account("")
    return True


def login_challenge_present(page) -> bool:
    """로그인 화면에서 CAPTCHA/보안 확인이 떠 있는지 확인한다.

    로그인 페이지 자체(nidlogin URL)는 도전으로 보지 않는다.
    """
    try:
        if "captcha" in page.url.lower():
            return True
        for selector in (
            "#captcha",
            "img[src*='captcha']",
            "input[name*='captcha']",
            "input[id*='captcha']",
        ):
            if find_visible(page, selector, timeout_ms=400) is not None:
                return True
        text = page_text(page)
        keywords = ["보안 확인", "자동입력 방지 문자", "캡차", "본인 확인이 필요"]
        return any(k in text for k in keywords)
    except Exception:  # noqa: BLE001
        return False


def _human_pause(page, min_ms: int, max_ms: int) -> None:
    """사람이 잠깐 멈추는 것처럼 무작위 시간만큼 쉰다."""
    page.wait_for_timeout(random.randint(min_ms, max_ms))


def _move_mouse_to(page, locator) -> None:
    """요소 위치로 마우스를 옮긴다. 실패해도 클릭 자체는 계속 시도한다."""
    try:
        box = locator.bounding_box(timeout=2000)
        if not box:
            return
        # 정중앙만 반복해서 찍지 않도록 요소 안쪽에서 위치를 조금 바꾼다.
        x = box["x"] + box["width"] * random.uniform(0.35, 0.65)
        y = box["y"] + box["height"] * random.uniform(0.35, 0.65)
        page.mouse.move(x, y, steps=random.randint(8, 18))
    except Exception:  # noqa: BLE001
        pass


def _human_click(page, locator, timeout_ms: int = 3000) -> None:
    """마우스를 요소로 옮기고 짧게 쉰 뒤 클릭한다."""
    _move_mouse_to(page, locator)
    _human_pause(page, 150, 450)
    locator.click(timeout=timeout_ms)


def _human_type(page, locator, text: str) -> None:
    """
    입력칸을 마우스로 클릭한 뒤 한 글자씩 입력한다.

    fill()이나 붙여넣기로 한 번에 채우지 않는다. 입력값 자체는 로그에 남기지 않는다.
    """
    _human_click(page, locator, timeout_ms=3000)
    _human_pause(page, 200, 500)

    # 브라우저 자동완성 등으로 기존 값이 있으면 사람이 지우듯 비운다.
    try:
        existing = locator.input_value(timeout=1000)
    except Exception:  # noqa: BLE001
        existing = ""
    if existing:
        page.keyboard.press("Control+A")
        _human_pause(page, 120, 300)
        page.keyboard.press("Backspace")
        _human_pause(page, 200, 450)

    for char in text:
        page.keyboard.type(char)
        # 평소에는 60~220ms, 가끔은 조금 더 길게 쉰다.
        if random.random() < 0.08:
            _human_pause(page, 300, 700)
        else:
            _human_pause(page, 60, 220)


def _visit_naver_main_before_login(page) -> None:
    """로그인 페이지로 바로 가지 않고 네이버 메인을 먼저 거친다."""
    page.goto("https://www.naver.com", wait_until="domcontentloaded", timeout=60000)
    _human_pause(page, 1000, 2000)


def _show_id_password_form(page) -> None:
    """로그인 화면이 QR 로그인으로 떠 있으면 '아이디·비밀번호 로그인'을 눌러 입력 화면으로 바꾼다.
    네이버는 로그아웃 뒤나 QR로 로그인한 적이 있으면 QR 화면을 먼저 보여 준다."""
    if find_visible(page, "#id", timeout_ms=1500) is not None:
        return
    for selector in (
        "a:has-text('비밀번호 로그인')",
        "button:has-text('비밀번호 로그인')",
        "a:has-text('ID 로그인')",
        "a:has-text('아이디 로그인')",
    ):
        el = find_visible(page, selector, timeout_ms=1000)
        if el is None:
            continue
        try:
            log.info("QR 로그인 화면이 떠서 '아이디·비밀번호 로그인'으로 바꿉니다.")
            _human_click(page, el, timeout_ms=3000)
            _human_pause(page, 800, 1500)
            return
        except Exception:  # noqa: BLE001
            continue


def _visit_blog_home_after_login(page, blog_id: str) -> None:
    """로그인 직후 글쓰기로 직행하지 않고 블로그 홈을 잠깐 거친다."""
    try:
        page.goto(
            f"https://blog.naver.com/{blog_id}",
            wait_until="domcontentloaded",
            timeout=60000,
        )
        _human_pause(page, 2000, 4000)
    except Exception as e:  # noqa: BLE001
        # 이미 로그인에 성공했으므로, 홈 방문 실패 때문에 실패로 처리하지 않는다.
        log.warning("로그인 후 블로그 홈 방문 실패 (계속 진행): %s", type(e).__name__)


def _check_keep_login(page) -> None:
    """로그인 화면의 '로그인 상태 유지'를 항상 켠다. 실패해도 계속 진행."""
    checkbox = None
    for selector in ("#keep", "input[name='keep']", "input[id*='keep']"):
        # 체크박스 자체는 숨겨져 있고 라벨만 보이는 경우가 있어,
        # 보이는지와 관계없이 찾아서 현재 켜짐/꺼짐을 먼저 확인한다.
        for frame in frames_of(page):
            try:
                candidate = frame.locator(selector).first
                if candidate.count() > 0:
                    checkbox = candidate
                    break
            except Exception:  # noqa: BLE001
                continue
        if checkbox is not None:
            break

    if checkbox is not None:
        try:
            if checkbox.is_checked(timeout=800):
                log.info("'로그인 상태 유지'가 이미 켜져 있습니다.")
                return
        except Exception:  # noqa: BLE001
            pass

    # 사람이 누르듯 라벨을 마우스로 클릭하는 방식을 먼저 시도한다.
    label = find_visible(page, "label:has-text('로그인 상태 유지')", timeout_ms=800)
    if label is not None:
        try:
            _human_click(page, label, timeout_ms=1500)
            _human_pause(page, 200, 500)
            if checkbox is None or checkbox.is_checked(timeout=800):
                log.info("'로그인 상태 유지'를 켰습니다.")
                return
        except Exception:  # noqa: BLE001
            pass

    # 라벨 클릭으로 확인되지 않으면 체크박스를 직접 켠다.
    if checkbox is not None:
        try:
            if not checkbox.is_checked(timeout=800):
                checkbox.check(timeout=1500)
            log.info("'로그인 상태 유지'를 켰습니다.")
        except Exception:  # noqa: BLE001
            log.warning("'로그인 상태 유지'를 켜지 못했습니다. 계속 진행합니다.")


def attempt_auto_login(
    context, page, user_id: str, password: str, blog_id: str = "makeccm"
) -> str:
    """
    아이디/비밀번호로 자동 로그인을 한 번 시도한다.
    반환: "success" | "captcha" | "failed"
    비밀번호는 로그에 남기지 않는다. 반복 시도는 하지 않는다.

    네이버 메인을 먼저 거치고, 입력칸과 버튼은 마우스로 클릭하며,
    아이디/비밀번호는 한 글자씩 입력한다. 성공하면 블로그 홈을 잠깐 거친다.
    """
    if not user_id or not password:
        return "failed"
    log.info("자동 로그인을 시도합니다. (아이디: %s)", mask_user_id(user_id))
    try:
        _visit_naver_main_before_login(page)
        page.goto(
            "https://nid.naver.com/nidlogin.login",
            wait_until="domcontentloaded",
            timeout=60000,
        )
        # 페이지가 뜨자마자 입력하지 않고 잠깐 기다린다.
        _human_pause(page, 1000, 2000)
        # QR 로그인 화면이 떠 있으면 사람처럼 '아이디·비밀번호 로그인'을 눌러 넘어간다.
        _show_id_password_form(page)

        id_input = None
        for selector in ("#id", "input[name='id']", "input[placeholder*='아이디']"):
            id_input = find_visible(page, selector, timeout_ms=2500)
            if id_input is not None:
                break
        pw_input = None
        for selector in ("#pw", "input[name='pw']", "input[type='password']"):
            pw_input = find_visible(page, selector, timeout_ms=2500)
            if pw_input is not None:
                break
        if id_input is None or pw_input is None:
            log.warning("로그인 입력칸을 찾지 못해 자동 로그인을 중단합니다.")
            return "failed"

        _human_type(page, id_input, user_id)
        _human_pause(page, 500, 1200)
        _human_type(page, pw_input, password)
        _human_pause(page, 400, 900)

        _check_keep_login(page)
        _human_pause(page, 400, 900)

        clicked = False
        for selector in (
            "#log\\.login",
            "button[type='submit']",
            "input[type='submit']",
            "button:has-text('로그인')",
            "a:has-text('로그인')",
        ):
            el = find_visible(page, selector, timeout_ms=1500)
            if el is None:
                continue
            try:
                _human_click(page, el, timeout_ms=3000)
                clicked = True
                break
            except Exception:  # noqa: BLE001
                continue
        if not clicked:
            log.warning("로그인 버튼을 찾지 못해 자동 로그인을 중단합니다.")
            return "failed"

        # NID_AUT 쿠키가 생길 때까지 최대 30초 대기
        for _ in range(30):
            page.wait_for_timeout(1000)
            if "NID_AUT" in cookie_names(context):
                log.info("자동 로그인 성공 (로그인 상태 유지 확인)")
                _visit_blog_home_after_login(page, blog_id)
                return "success"
            if login_challenge_present(page):
                log.warning("자동 로그인 중 보안 확인(CAPTCHA)이 떴습니다.")
                return "captcha"
            text = page_text(page)
            if "아이디 또는 비밀번호" in text and "잘못" in text:
                log.warning("자동 로그인 실패: 아이디/비밀번호를 확인해 주세요.")
                return "failed"
        if "NID_AUT" in cookie_names(context):
            log.info("자동 로그인 성공 (로그인 상태 유지 확인)")
            _visit_blog_home_after_login(page, blog_id)
            return "success"
        log.warning("자동 로그인 후 로그인 상태 유지를 확인하지 못했습니다.")
        return "failed"
    except Exception as e:  # noqa: BLE001
        # 예외 메시지에 비밀번호가 섞일 수 있어 종류만 남긴다.
        log.warning("자동 로그인 중 오류 (%s)", type(e).__name__)
        return "failed"


def page_has_security_challenge(page) -> bool:
    try:
        url = page.url.lower()
        if "captcha" in url or "nidlogin" in url:
            return True
        text = page_text(page)
        keywords = ["보안 확인", "자동입력 방지", "캡차", "본인 확인이 필요"]
        return any(k in text for k in keywords)
    except Exception:  # noqa: BLE001
        return False


def screenshot(page, name: str) -> None:
    try:
        path = LOG_DIR / f"{datetime.now(KST):%Y%m%d_%H%M%S}_{name}.png"
        page.screenshot(path=str(path))
        log.info("화면 캡처 저장: %s", path)
    except Exception:  # noqa: BLE001
        pass


def frames_of(page) -> list:
    """메인 프레임을 포함한 모든 프레임. 에디터가 iframe 안에 있을 수 있다."""
    try:
        frames = list(page.frames)
        return frames if frames else [page.main_frame]
    except Exception:  # noqa: BLE001
        return [page.main_frame]


def find_visible(page, selector: str, timeout_ms: int = 1500):
    """모든 프레임에서 selector에 맞는 보이는 요소를 찾는다. 없으면 None."""
    for frame in frames_of(page):
        try:
            el = frame.locator(selector).first
            if el.is_visible(timeout=timeout_ms):
                return el
        except Exception:  # noqa: BLE001
            continue
    return None


def page_text(page) -> str:
    """모든 프레임의 본문 텍스트를 합친다."""
    parts = []
    for frame in frames_of(page):
        try:
            parts.append(frame.inner_text("body", timeout=2000))
        except Exception:  # noqa: BLE001
            continue
    return "\n".join(parts)


def editor_frame(page):
    """스마트에디터 본문이 있는 프레임을 찾는다 (블로그 글쓰기는 PostWriteForm iframe 안에 있다)."""
    for frame in frames_of(page):
        try:
            if frame.locator(".se-main-container, .se-component.se-text, .se-documentTitle").count() > 0:
                return frame
        except Exception:  # noqa: BLE001
            continue
    return page.main_frame


def click_button_with_text(page, texts: list[str], timeout_ms: int = 3000) -> bool:
    """텍스트가 일치하는 버튼/링크를 모든 프레임에서 찾아 클릭. 못 찾으면 False."""
    per_try = max(600, timeout_ms // 2)
    for text in texts:
        for frame in frames_of(page):
            for locator in (
                frame.get_by_role("button", name=text, exact=True),
                frame.locator(f"button:has-text('{text}')"),
                frame.locator(f"a:has-text('{text}')"),
            ):
                try:
                    el = locator.first
                    if el.is_visible(timeout=per_try):
                        el.click(timeout=timeout_ms)
                        return True
                except Exception:  # noqa: BLE001
                    continue
    return False


def dismiss_draft_popup(page) -> None:
    """'작성 중인 글이 있습니다' 팝업이 뜨면 항상 '취소'를 눌러 새 글로 시작."""
    try:
        page.wait_for_timeout(1500)
        text = page_text(page)
        if "작성 중인 글" in text:
            log.info("'작성 중인 글' 팝업 발견 → '취소' 클릭 (새 글로 시작)")
            if click_button_with_text(page, ["취소"]):
                page.wait_for_timeout(1000)
            else:
                log.warning("팝업의 '취소' 버튼을 찾지 못했습니다.")
    except Exception as e:  # noqa: BLE001
        log.warning("팝업 확인 중 오류 (계속 진행): %s", e)


def scan_draft_titles(page) -> set[str]:
    """임시저장 목록 제목을 읽어본다. 실패하면 빈 집합 (방어적)."""
    titles: set[str] = set()
    try:
        # 임시저장 개수 버튼 클릭 시도
        btn = find_visible(page, "button:has-text('임시저장')", timeout_ms=3000)
        if btn is None:
            return titles
        btn.click(timeout=3000)
        page.wait_for_timeout(1500)
        text = page_text(page)
        if "임시저장" in text and ("삭제" in text or "목록" in text or "개" in text):
            for line in text.splitlines():
                line = line.strip()
                if len(line) >= 5:
                    titles.add(normalize_title(line))
        # 목록 닫기 (X 버튼 또는 ESC)
        if not click_button_with_text(page, ["닫기"], timeout_ms=1500):
            page.keyboard.press("Escape")
        page.wait_for_timeout(800)
        log.info("임시저장 목록에서 제목 후보 %d개를 읽었습니다.", len(titles))
    except Exception as e:  # noqa: BLE001
        log.warning("임시저장 목록 확인 실패 (계속 진행): %s", e)
        try:
            page.keyboard.press("Escape")
        except Exception:  # noqa: BLE001
            pass
    return titles


def _focus_editor_body(page) -> bool:
    """본문 첫 문단을 클릭해 커서를 둔다."""
    for selector in (
        ".se-component.se-text .se-text-paragraph",
        ".se-main-container .se-text-paragraph",
        ".se-main-container",
    ):
        el = find_visible(page, selector, timeout_ms=3000)
        if el is not None:
            try:
                el.click(timeout=3000)
                return True
            except Exception:  # noqa: BLE001
                continue
    return False


def _paste_html(page, frame, html: str) -> bool:
    """HTML 조각을 클립보드에 쓰고 커서 자리에 Ctrl+V 한다."""
    try:
        frame.evaluate(_WRITE_HTML_JS, {"html": html, "text": html_to_text(html)})
    except Exception as e:  # noqa: BLE001
        log.error("클립보드 쓰기 실패: %s", e)
        return False
    page.keyboard.press("Control+V")
    page.wait_for_timeout(1500)
    return True


def _upload_with_photo_button(page, file_path: Path) -> bool:
    """도구막대 '사진' 버튼을 눌러 파일을 올린다 (커서 자리에 들어간다).
    버튼을 누르기 전에 파일 선택 창을 기다리게 걸어 두고, 뜨면 파일을 넣는다."""
    candidates = []
    for selector in ("button.se-image-toolbar-button", "button[data-name='image']"):
        btn = find_visible(page, selector, timeout_ms=1500)
        if btn is not None:
            candidates.append((selector, btn))
    if not candidates:
        for frame in frames_of(page):
            try:
                btn = frame.get_by_role("button", name="사진", exact=True).first
                if btn.is_visible(timeout=800):
                    candidates.append(("'사진' 버튼", btn))
                    break
            except Exception:  # noqa: BLE001
                continue
    for name, btn in candidates:
        try:
            with page.expect_file_chooser(timeout=10000) as fc_info:
                btn.click(timeout=3000)
            fc_info.value.set_files(str(file_path))
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("사진 올리기 실패 (%s): %s", name, e)
    return False


def _upload_image(page, frame, image: dict, index: int, total: int) -> bool:
    """이미지 파일 하나를 올리고, 에디터의 이미지 수가 늘어날 때까지 기다린다 (최대 60초)."""
    before = _editor_image_count(frame)
    if not _upload_with_photo_button(page, image["path"]):
        log.error("본문 이미지 %d/%d: 사진 버튼으로 올리지 못했습니다.", index, total)
        return False
    for _ in range(60):
        page.wait_for_timeout(1000)
        if _editor_image_count(frame) > before:
            log.info("본문 이미지 %d/%d 올림 (%s)", index, total, image["path"].name)
            page.wait_for_timeout(1500)
            return True
    log.error("본문 이미지 %d/%d: 올렸지만 에디터에 나타나지 않았습니다.", index, total)
    return False


_BLOCK_TAG_RE = re.compile(r"<(?:p|h[1-6]|ul|ol|li|table|figure|blockquote|section|article)\b", re.IGNORECASE)


def _pin_body_text_style(html_part: str) -> str:
    """일반 글 태그에 글씨 크기·굵기가 없으면 기본 글씨를 적어 넣는다.
    대상: p, li, figcaption, td, th, 그리고 안에 다른 블록 태그가 없는 가장 안쪽 div
    (상품명, 해시태그 묶음 등). 소제목(h1~h6)과 그 안의 span은 건드리지 않는다.
    네이버 에디터는 붙여넣는 글에 크기가 적혀 있지 않으면 커서 자리의 글씨 모양을 따른다."""

    def pinned_open_tag(tag: str, attrs: str) -> str:
        style = re.search(r"""\bstyle\s*=\s*(["'])(.*?)\1""", attrs, re.IGNORECASE | re.DOTALL)
        add = ""
        current = style.group(2) if style else ""
        if not re.search(r"font-size\s*:", current, re.IGNORECASE):
            add += "font-size:16px;"
        if not re.search(r"font-weight\s*:", current, re.IGNORECASE):
            add += "font-weight:normal;"
        if not add:
            return f"<{tag}{attrs}>"
        if style:
            q = style.group(1)
            sep = "" if current.strip().endswith(";") or not current.strip() else ";"
            attrs = attrs.replace(style.group(0), f"style={q}{current}{sep}{add}{q}", 1)
        else:
            attrs = f'{attrs} style="{add}"'
        return f"<{tag}{attrs}>"

    html_part = re.sub(
        r"<(p|li|figcaption|td|th)\b([^>]*)>",
        lambda m: pinned_open_tag(m.group(1), m.group(2)),
        html_part,
        flags=re.IGNORECASE,
    )

    def fix_div(m: re.Match) -> str:
        inner = m.group(3)
        if not html_to_text(inner).strip() or _BLOCK_TAG_RE.search(inner):
            return m.group(0)
        return pinned_open_tag(m.group(1), m.group(2)) + inner + "</div>"

    # 가장 안쪽 div: 여는 태그와 첫 </div> 사이에 다른 <div가 없는 것
    return re.sub(
        r"<(div)\b([^>]*)>((?:(?!<div\b|</div>).)*)</div>",
        fix_div,
        html_part,
        flags=re.IGNORECASE | re.DOTALL,
    )


def write_duration_seconds(cfg: dict) -> float:
    """글 1개를 쓰는 데 쓸 시간(초): writeMinMinutes~writeMaxMinutes 사이 무작위. 0이면 속도를 늦추지 않는다."""
    try:
        low = float(cfg.get("writeMinMinutes", 3))
        high = float(cfg.get("writeMaxMinutes", 5))
    except (TypeError, ValueError):
        low, high = 3.0, 5.0
    low, high = max(0.0, low), max(0.0, high)
    if high < low:
        low, high = high, low
    return random.uniform(low, high) * 60


def _pace_pause(page, pace_until: float | None, gaps_left: int) -> None:
    """본문 조각 사이에서 쉰다. pace_until(time.monotonic 기준)까지 남은 시간을 남은 틈 수로 나눠 쓴다."""
    if not pace_until or gaps_left <= 0:
        return
    remaining = pace_until - time.monotonic()
    if remaining <= 0:
        return
    wait = remaining if gaps_left == 1 else min(remaining, remaining / gaps_left * random.uniform(0.7, 1.3))
    page.wait_for_timeout(int(wait * 1000))


def write_body(page, post: dict, parts: list[str], images: list[dict],
               pace_until: float | None = None) -> bool:
    """본문 조각과 이미지를 차례로 넣는다: [조각0] 이미지1 [캡션1][조각1] 이미지2 ... [마지막 조각].
    본문 전체를 한 번에 붙여넣지 않는다. 이미지 하나라도 실패하면 그 자리에서 멈추고 False.
    pace_until을 주면 그 시각(time.monotonic 기준)까지 조각 사이사이에 나눠 쉬며 천천히 넣는다."""
    try:
        page.context.grant_permissions(
            ["clipboard-read", "clipboard-write"], origin="https://blog.naver.com"
        )
    except Exception as e:  # noqa: BLE001
        log.warning("클립보드 권한 부여 실패 (계속 시도): %s", e)
    if not _focus_editor_body(page):
        log.error("에디터 본문 영역을 찾지 못했습니다.")
        return False

    frame = editor_frame(page)
    before_len = len(page_text(page))

    for i, part in enumerate(parts):
        if i > 0:
            _pace_pause(page, pace_until, len(parts) - i)
            image = images[i - 1]
            if not _upload_image(page, frame, image, i, len(images)):
                return False
            page.keyboard.press("Enter")  # 커서를 이미지 아래로
            page.wait_for_timeout(500)
            if image["caption"]:
                part = f"<p>{html_lib.escape(image['caption'])}</p>" + part
        if html_to_text(part).strip() or IMG_TAG_RE.search(part):
            # 이미지 뒤 커서 자리의 글씨 모양(바로 앞 소제목의 굵게·크게)을 이어받지 않도록
            # 일반 글 태그에 기본 글씨를 직접 적어 둔다. (소제목 h1~h6은 태그대로 들어간다)
            if i > 0:
                part = _pin_body_text_style(part)
            if not _paste_html(page, frame, part):
                return False

    # 붙여넣기 검증: 화면 텍스트에서 본문 일부가 보이는지 + 텍스트가 얼마나 늘었는지로 확인한다.
    plain = re.sub(r"\s+", " ", post["plain_text"]).strip()
    probe = ""
    if len(plain) > 60:
        start = len(plain) // 3
        probe = plain[start : start + 20]
    expected_growth = max(100, int(len(plain) * 0.3))
    growth = 0
    found = False
    for _ in range(12):
        text_now = page_text(page)
        growth = len(text_now) - before_len
        if probe and probe in re.sub(r"\s+", " ", text_now):
            found = True
            break
        if growth >= expected_growth:
            break
        page.wait_for_timeout(1000)
    log.info(
        "붙여넣기 검증: 본문 일부 발견=%s, 텍스트 증가=%d자 (기대 최소 %d자)",
        found,
        growth,
        expected_growth,
    )
    if found or growth >= expected_growth:
        return True
    if growth >= 500:
        log.warning("본문이 기대보다 짧지만 %d자 늘었습니다. 계속 진행합니다.", growth)
        return True
    return False


_WRITE_HTML_JS = """async ({ html, text }) => {
    const item = new ClipboardItem({
        'text/html': new Blob([html], { type: 'text/html' }),
        'text/plain': new Blob([text], { type: 'text/plain' }),
    });
    await navigator.clipboard.write([item]);
}"""


def _editor_image_count(frame) -> int:
    """에디터 본문에 들어간 이미지 수."""
    try:
        return frame.locator(".se-component.se-image").count()
    except Exception:  # noqa: BLE001
        return 0


def _wait_image_count(page, expected: int, seconds: int = 20) -> int:
    """에디터 이미지 수가 expected가 될 때까지 최대 seconds초 기다린다. 마지막으로 센 수를 돌려준다."""
    frame = editor_frame(page)
    count = _editor_image_count(frame)
    for _ in range(seconds):
        if count >= expected:
            break
        page.wait_for_timeout(1000)
        count = _editor_image_count(frame)
    return count


def open_publish_panel(page) -> bool:
    """상단 '발행' 버튼을 눌러 발행 설정 패널을 연다. 성공 여부 반환."""
    if not click_button_with_text(page, ["발행"], timeout_ms=4000):
        log.warning("발행 설정 패널을 여는 버튼을 찾지 못했습니다.")
        return False
    page.wait_for_timeout(1500)
    if page_has_security_challenge(page):
        log.error("보안 확인 화면이 감지되어 중단합니다.")
        return False
    return True


def close_publish_panel(page) -> None:
    """발행 설정 패널을 닫는다. 발행 버튼은 누르지 않는다."""
    try:
        if not click_button_with_text(page, ["닫기"], timeout_ms=1500):
            page.keyboard.press("Escape")
        page.wait_for_timeout(800)
    except Exception:  # noqa: BLE001
        pass


PUBLISH_PANEL_SELECTOR = "[class*='layer_content_set_publish']"
FINAL_PUBLISH_SELECTORS = (
    "[data-testid='seOnePublishBtn']",
    "button[data-click-area='tpb*i.publish']",
    "button[class*='confirm_btn']",
)


def _publish_panel(page):
    """열려 있는 발행 설정 패널의 (프레임, 패널 locator). 없으면 (None, None)."""
    for frame in frames_of(page):
        try:
            panel = frame.locator(PUBLISH_PANEL_SELECTOR).first
            if panel.count() and panel.is_visible(timeout=500):
                return frame, panel
        except Exception:  # noqa: BLE001
            continue
    return None, None


def ensure_publish_panel_open(page) -> bool:
    """발행 설정 패널이 닫혀 있으면 (떠 있는 다른 메뉴를 닫고) 상단 '발행' 버튼으로 다시 연다."""
    _frame, panel = _publish_panel(page)
    if panel is not None:
        return True
    log.info("발행 설정 패널이 닫혀 있어 다시 엽니다.")
    try:
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
    except Exception:  # noqa: BLE001
        pass
    for frame in frames_of(page):
        try:
            top = frame.locator("button[data-click-area='tpb.publish']").first
            if top.count() and top.is_visible(timeout=800):
                top.click(timeout=3000)
                page.wait_for_timeout(1500)
                break
        except Exception:  # noqa: BLE001
            continue
    _frame, panel = _publish_panel(page)
    if panel is None:
        log.warning("발행 설정 패널을 다시 열지 못했습니다.")
        return False
    return True


def apply_category_and_tags(page, cfg: dict, tags: list[str]) -> dict:
    """
    열려 있는 발행 설정 패널 안에서만 태그를 넣는다. 카테고리는 기본값을 그대로 둔다.
    (패널 밖 요소를 누르면 패널이 닫히므로 패널 안으로 범위를 좁힌다.)
    패널을 닫지 않는다. 실패해도 예외 없이 결과만 반환.
    """
    result = {"category": False, "tags": 0}
    frame, panel = _publish_panel(page)
    if panel is None:
        log.warning("발행 설정 패널을 찾지 못해 카테고리/태그를 설정하지 않습니다.")
        return result

    # 카테고리: 바꾸지 않고 발행 창에 기본으로 선택된 값을 그대로 쓴다 (사용자 요청).
    # 어떤 카테고리로 나가는지만 로그에 남긴다.
    try:
        button = panel.locator("button[data-click-area='tpb*i.category'], button[aria-label*='카테고리']").first
        current = re.sub(r"\s+", " ", button.inner_text(timeout=2000).replace("\xa0", " ")).strip()
        result["category"] = True
        log.info("카테고리: 기본값 '%s' 그대로 사용", current)
    except Exception as e:  # noqa: BLE001
        log.info("카테고리: 기본값 그대로 사용 (이름 확인 실패: %s)", e)

    # 태그: 패널 안 태그 입력칸에 하나씩 입력하고 Enter
    try:
        if not ensure_publish_panel_open(page):
            return result
        frame, panel = _publish_panel(page)
        tag_input = panel.locator("#tag-input, input[placeholder*='태그']").first
        if tag_input.count() and tag_input.is_visible(timeout=2000):
            for tag in tags[: cfg.get("maxTags", 30)]:
                tag = re.sub(r"\s+", "", tag.lstrip("#"))  # 네이버 태그는 띄어쓰기를 받지 않는다
                if not tag:
                    continue
                tag_input.click(timeout=2000)
                tag_input.press_sequentially(tag, delay=20, timeout=5000)
                page.wait_for_timeout(150)
                tag_input.press("Enter")
                page.wait_for_timeout(250)
                result["tags"] += 1
            log.info("태그 %d개 입력 완료", result["tags"])
        else:
            log.warning("태그 입력칸을 찾지 못했습니다.")
    except Exception as e:  # noqa: BLE001
        log.warning("태그 입력 실패 (계속 진행): %s", e)
    return result


def set_private_visibility(page) -> bool:
    """열려 있는 발행 패널에서 공개 설정을 '비공개'로 바꾼다. (테스트 글 보호용)"""
    for selector in (
        "label:has-text('비공개')",
        "button:has-text('비공개')",
        "a:has-text('비공개')",
        "span:has-text('비공개')",
    ):
        el = find_visible(page, selector, timeout_ms=1500)
        if el is None:
            continue
        try:
            el.click(timeout=2000)
            page.wait_for_timeout(600)
            log.info("공개 설정을 '비공개'로 바꿨습니다.")
            return True
        except Exception:  # noqa: BLE001
            continue
    log.warning("공개 설정 '비공개' 항목을 찾지 못했습니다.")
    return False


def click_publish_button(page) -> bool:
    """
    발행 패널 안의 최종 '발행' 버튼을 클릭한다.
    상단 '발행' 버튼은 패널을 여닫기만 하므로, 패널 안 확인 버튼을 먼저 찾는다.
    찾지 못하면 '발행' 글자 버튼 중 보이는 것의 마지막 것을 클릭한다.
    """
    ensure_publish_panel_open(page)
    for frame in frames_of(page):
        for selector in FINAL_PUBLISH_SELECTORS:
            try:
                el = frame.locator(selector).first
                if el.count() and el.is_visible(timeout=800):
                    el.click(timeout=4000)
                    log.info("발행 패널의 최종 발행 버튼 클릭")
                    return True
            except Exception:  # noqa: BLE001
                continue
    log.warning("발행 패널의 최종 발행 버튼을 찾지 못해, '발행' 글자 버튼으로 찾습니다.")
    candidates = []
    for frame in frames_of(page):
        for selector in ("button", "a"):
            try:
                loc = frame.locator(selector)
                for i in range(loc.count()):
                    el = loc.nth(i)
                    try:
                        label = (el.inner_text(timeout=500) or "").strip()
                    except Exception:  # noqa: BLE001
                        continue
                    if label == "발행":
                        candidates.append(el)
            except Exception:  # noqa: BLE001
                continue
    visible = []
    for el in candidates:
        try:
            if el.is_visible(timeout=800):
                visible.append(el)
        except Exception:  # noqa: BLE001
            continue
    if not visible:
        log.warning("발행 버튼을 찾지 못했습니다.")
        return False
    try:
        visible[-1].click(timeout=4000)
        log.info("발행 버튼 클릭 (후보 %d개 중 마지막)", len(visible))
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("발행 버튼 클릭 실패: %s", e)
        return False


def format_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds}초"
    minutes, rest = divmod(seconds, 60)
    return f"{minutes}분 {rest}초" if rest else f"{minutes}분"


def sleep_with_log(total_seconds: float, reason: str) -> None:
    """브라우저 없이 기다릴 때 사용. 시작/종료와 남은 시간을 로그에 남긴다."""
    if total_seconds <= 0:
        return
    log.info("%s: %s 기다립니다.", reason, format_duration(total_seconds))
    remaining = total_seconds
    while remaining > 0:
        chunk = min(60.0, remaining)
        time.sleep(chunk)
        remaining -= chunk
        if remaining > 0:
            log.info("%s: %s 남았습니다.", reason, format_duration(remaining))
    log.info("%s: 대기가 끝났습니다.", reason)


def page_wait_with_log(page, total_seconds: float, reason: str) -> None:
    """브라우저가 열린 상태에서 기다릴 때 사용. 시작/종료 로그를 남긴다."""
    if total_seconds <= 0:
        return
    log.info("%s: %s 기다립니다.", reason, format_duration(total_seconds))
    remaining = total_seconds
    while remaining > 0:
        chunk = min(60.0, remaining)
        page.wait_for_timeout(int(chunk * 1000))
        remaining -= chunk
        if remaining > 60:
            log.info("%s: %s 남았습니다.", reason, format_duration(remaining))
    log.info("%s: 대기가 끝났습니다.", reason)


def review_body_slowly(page, until: float | None = None) -> None:
    """
    붙여넣은 본문을 20~60초 동안 천천히 스크롤하며 훑어본다.
    발행 패널을 열기 전에 사람이 한 번 확인하는 정도의 속도를 낸다.
    until(time.monotonic 기준)을 주면 그 시각까지는 계속 훑어본다 (글 쓰는 시간 맞추기).
    """
    total = random.uniform(20, 60)
    if until:
        total = max(total, until - time.monotonic())
    log.info("본문을 천천히 확인합니다. (약 %s)", format_duration(total))
    elapsed = 0.0
    while elapsed < total:
        step_wait = min(random.uniform(2, 5), total - elapsed)
        try:
            roll = random.random()
            if roll < 0.15:
                page.mouse.wheel(0, -random.randint(200, 500))  # 가끔 위로 다시 올려 본다
            elif roll < 0.75:
                page.mouse.wheel(0, random.randint(300, 700))
            else:
                page.keyboard.press("PageDown")
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_timeout(int(step_wait * 1000))
        elapsed += step_wait
    log.info("본문 확인이 끝났습니다.")


def wait_and_publish(page, delay_minutes: int) -> dict:
    """
    발행 패널이 열린 상태에서 delay_minutes만큼 기다렸다가 발행한다.
    대기 중 프로세스가 종료되면(GUI 실행 중지 등) 발행되지 않는다.
    반환: {"published": bool, "url": str|None}
    """
    if delay_minutes > 0:
        # 고른 시간에 0~5분 무작위를 더해 매번 같은 시각에 발행되지 않게 한다.
        extra_seconds = random.uniform(0, 5 * 60)
        total_seconds = delay_minutes * 60 + extra_seconds
        log.info(
            "%d분 뒤 발행으로 설정됐고, 무작위 대기 %s를 더해 총 %s 뒤에 자동 발행합니다. "
            "대기 중에는 크롬 창을 닫지 마세요. (취소하려면 GUI에서 '실행 중지'를 누르세요)",
            delay_minutes,
            format_duration(extra_seconds),
            format_duration(total_seconds),
        )
        page_wait_with_log(page, total_seconds, "발행 대기")
    else:
        # 즉시 발행이어도 발행 버튼을 누르기 전 0~20초 무작위로 기다린다.
        wait_seconds = random.uniform(0, 20)
        log.info("즉시 발행으로 설정됐습니다. 발행 전 %s 기다립니다.", format_duration(wait_seconds))
        page_wait_with_log(page, wait_seconds, "발행 전 대기")

    if page_has_security_challenge(page):
        log.error("보안 확인 화면이 감지되어 발행을 중단합니다.")
        return {"published": False, "url": None}

    if not click_publish_button(page):
        return {"published": False, "url": None}

    # 발행 완료 확인: 글 주소로 이동했는지 / 성공 문구가 보이는지 최대 30초 확인
    for _ in range(30):
        page.wait_for_timeout(1000)
        url = page.url
        if "logNo=" in url or re.search(r"blog\.naver\.com/[^/]+/\d{6,}", url):
            log.info("발행 완료: %s", url)
            return {"published": True, "url": url}
        text = page_text(page)
        if "발행되었습니다" in text or "등록되었습니다" in text:
            log.info("발행 완료 메시지 확인 (주소: %s)", url)
            return {"published": True, "url": url}
    log.warning("발행 완료를 확인하지 못했습니다. 블로그에서 직접 확인해 주세요. (현재 주소: %s)", page.url)
    return {"published": False, "url": None}


# 네이버 예약 발행의 분 선택칸은 00/10/20/30/40/50 (10분 단위)이다.
RESERVE_MINUTE_STEP = 10


def reserve_target_time(delay_minutes: int, now: datetime | None = None) -> datetime:
    """지금 시각 + delay_minutes를 네이버가 고를 수 있는 다음 10분 단위로 올린 예약 시각.
    예: 21:00 + 10분 → 21:10, 21:03 + 10분 → 21:20, 23:55 + 10분 → 다음 날 00:10"""
    now = now or datetime.now(KST)
    target = now + timedelta(minutes=delay_minutes)
    hour_start = target.replace(minute=0, second=0, microsecond=0)
    elapsed = target - hour_start
    step = timedelta(minutes=RESERVE_MINUTE_STEP)
    slots = -(-elapsed // step)  # 올림 나눗셈
    return hour_start + slots * step


def _reserve_section(page):
    """발행 패널의 '발행 시간' 영역이 있는 프레임을 찾는다."""
    for frame in frames_of(page):
        try:
            if frame.locator("select[class*='hour_option']").count() > 0 or \
                    frame.locator("input#radio_time2").count() > 0:
                return frame
        except Exception:  # noqa: BLE001
            continue
    return None


def _date_digits(text: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", text or "")[:3])


def set_reservation(page, target: datetime) -> bool:
    """열려 있는 발행 패널에서 '예약'을 고르고 날짜·시·분을 target으로 맞춘다. 성공 여부 반환."""
    ensure_publish_panel_open(page)
    frame = _reserve_section(page)
    if frame is None:
        log.warning("발행 패널에서 '발행 시간' 예약 항목을 찾지 못했습니다.")
        return False
    try:
        # 1) '예약' 선택
        for selector in ("label[for='radio_time2']", "[data-testid='preTimeRadioBtn']", "label:has-text('예약')"):
            el = frame.locator(selector).first
            try:
                if el.count() and el.is_visible(timeout=1000):
                    el.click(timeout=2000)
                    break
            except Exception:  # noqa: BLE001
                continue
        page.wait_for_timeout(800)
        hour_sel = frame.locator("select[class*='hour_option']").first
        minute_sel = frame.locator("select[class*='minute_option']").first
        date_input = frame.locator("input[class*='input_date']").first
        if not (hour_sel.is_visible(timeout=2000) and minute_sel.is_visible(timeout=2000)):
            log.warning("예약 시각 선택칸이 나타나지 않았습니다.")
            return False

        # 2) 날짜 (오늘이 아니면 달력에서 고른다)
        want_date = (target.year, target.month, target.day)
        if _date_digits(date_input.input_value(timeout=2000)) != want_date:
            date_input.click(timeout=2000)
            page.wait_for_timeout(800)
            picker = frame.locator(".ui-datepicker").first
            for _ in range(2):  # 보이는 달이 다르면 다음 달로 (최대 2번)
                shown_year = int(picker.locator(".ui-datepicker-year").inner_text(timeout=2000))
                shown_month = int(re.sub(r"\D", "", picker.locator(".ui-datepicker-month").inner_text(timeout=2000)))
                if (shown_year, shown_month) == (target.year, target.month):
                    break
                picker.locator(".ui-datepicker-next").click(timeout=2000)
                page.wait_for_timeout(500)
            picker.locator("td:not(.ui-state-disabled) button").filter(
                has_text=re.compile(rf"^\s*{target.day}\s*$")).first.click(timeout=2000)
            page.wait_for_timeout(800)

        # 3) 시·분
        hour_sel.select_option(value=f"{target.hour:02d}", timeout=2000)
        page.wait_for_timeout(300)
        minute_sel.select_option(value=f"{target.minute:02d}", timeout=2000)
        page.wait_for_timeout(500)

        # 4) 확인
        got_date = _date_digits(date_input.input_value(timeout=2000))
        got_hour = hour_sel.input_value(timeout=2000)
        got_minute = minute_sel.input_value(timeout=2000)
        if got_date != want_date or got_hour != f"{target.hour:02d}" or got_minute != f"{target.minute:02d}":
            log.warning(
                "예약 시각이 맞게 들어가지 않았습니다. (원하는 값 %s, 화면 값 %s %s:%s)",
                target.strftime("%Y-%m-%d %H:%M"), got_date, got_hour, got_minute,
            )
            return False
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("예약 시각 설정 실패: %s", e)
        return False


def reserve_and_publish(page, delay_minutes: int) -> dict:
    """
    네이버 예약 발행: 발행 패널에서 '예약'을 고르고 (지금 + delay_minutes)를 10분 단위로 올린
    시각을 넣은 뒤 발행 버튼을 누른다. 이후 발행은 네이버가 그 시각에 하므로 크롬을 닫아도 된다.
    예약을 걸지 못하면 발행하지 않는다 (호출한 쪽에서 임시저장으로 대신).
    반환: {"published": bool(예약 등록 여부), "url": str|None, "reserved_at": str|None, "reserve_failed": bool}
    """
    # 발행 버튼을 누르기 전 사람처럼 잠시 머문다.
    page_wait_with_log(page, random.uniform(5, 20), "예약 설정 전 대기")
    now = datetime.now(KST)
    target = reserve_target_time(delay_minutes, now)
    log.info(
        "네이버 예약 발행: 지금 %s + %d분 → 10분 단위로 올려 %s에 발행되도록 예약합니다.",
        now.strftime("%H:%M"), delay_minutes, target.strftime("%Y-%m-%d %H:%M"),
    )
    if not set_reservation(page, target):
        return {"published": False, "url": None, "reserved_at": None, "reserve_failed": True}
    log.info("예약 시각 입력 완료: %s", target.strftime("%Y-%m-%d %H:%M"))

    if page_has_security_challenge(page):
        log.error("보안 확인 화면이 감지되어 예약 발행을 중단합니다.")
        return {"published": False, "url": None, "reserved_at": None, "reserve_failed": False}
    if not click_publish_button(page):
        return {"published": False, "url": None, "reserved_at": None, "reserve_failed": False}

    # 예약 등록 확인: 글 주소/완료 문구가 보이거나, 글쓰기 화면을 벗어났는지 최대 30초 확인
    reserved_at = target.isoformat(timespec="minutes")
    for _ in range(30):
        page.wait_for_timeout(1000)
        url = page.url
        if "logNo=" in url or re.search(r"blog\.naver\.com/[^/]+/\d{6,}", url):
            log.info("예약 발행 등록 완료 (%s 발행 예정): %s", target.strftime("%m-%d %H:%M"), url)
            return {"published": True, "url": url, "reserved_at": reserved_at, "reserve_failed": False}
        text = page_text(page)
        if "예약" in text and ("발행되었습니다" in text or "등록되었습니다" in text or "예약되었습니다" in text):
            log.info("예약 발행 등록 완료 메시지 확인 (%s 발행 예정)", target.strftime("%m-%d %H:%M"))
            return {"published": True, "url": url, "reserved_at": reserved_at, "reserve_failed": False}
        still_editing = False
        for frame in frames_of(page):
            try:
                if frame.locator(".se-main-container").count() > 0:
                    still_editing = True
                    break
            except Exception:  # noqa: BLE001
                continue
        if not still_editing and "Redirect=Write" not in url and "PostWriteForm" not in url:
            log.info("글쓰기 화면을 벗어나 예약 발행이 등록된 것으로 봅니다 (%s 발행 예정, 주소: %s)",
                     target.strftime("%m-%d %H:%M"), url)
            return {"published": True, "url": url, "reserved_at": reserved_at, "reserve_failed": False}
    log.warning("예약 발행 등록을 확인하지 못했습니다. 블로그의 예약 글 목록에서 직접 확인해 주세요. (현재 주소: %s)", page.url)
    return {"published": False, "url": None, "reserved_at": None, "reserve_failed": False}


def save_draft(page) -> bool:
    """임시저장 버튼 클릭 후 저장 신호 확인."""
    clicked = False
    # '임시저장' 텍스트 버튼들 중 목록 열기가 아닌 저장 버튼을 우선 시도
    # (상단 '저장' 버튼도 후보에 포함)
    try:
        buttons = None
        for frame in frames_of(page):
            cand = frame.locator("button:has-text('임시저장'), button:has-text('저장')")
            try:
                if cand.count() > 0:
                    buttons = cand
                    break
            except Exception:  # noqa: BLE001
                continue
        count = buttons.count() if buttons is not None else 0
        for i in range(count):
            btn = buttons.nth(i)
            try:
                label = (btn.inner_text(timeout=1000) or "").strip()
            except Exception:  # noqa: BLE001
                label = ""
            # 숫자만 붙은 개수 버튼은 목록을 열 수 있으므로 뒤로 미룬다
            if re.fullmatch(r"임시저장\s*\d*", label) and count > 1 and i == 0:
                continue
            if btn.is_visible(timeout=1500):
                btn.click(timeout=3000)
                clicked = True
                log.info("임시저장 버튼 클릭 (라벨: %r)", label)
                break
    except Exception as e:  # noqa: BLE001
        log.warning("임시저장 버튼 탐색 오류: %s", e)

    if not clicked:
        log.warning("임시저장 버튼을 찾지 못해 Ctrl+S를 시도합니다.")
        try:
            page.keyboard.press("Control+S")
            clicked = True
        except Exception:  # noqa: BLE001
            return False

    # 저장 완료 신호 대기 (토스트 메시지 또는 개수 변화)
    for _ in range(10):
        page.wait_for_timeout(700)
        text = page_text(page)
        if "임시저장되었습니다" in text or "저장되었습니다" in text:
            log.info("임시저장 완료 메시지 확인")
            return True
        # 목록 레이어가 열렸다면 닫고 실패로 처리하지 않고 계속 확인
        if "임시저장 글" in text and "삭제" in text:
            log.warning("임시저장 목록이 열렸습니다. 닫고 Ctrl+S로 다시 시도합니다.")
            if not click_button_with_text(page, ["닫기"], timeout_ms=1500):
                page.keyboard.press("Escape")
            page.wait_for_timeout(800)
            page.keyboard.press("Control+S")
    # 신호를 못 봐도, 본문이 에디터에 남아 있으면 자동저장됐을 수 있어 경고만 남김
    log.warning("임시저장 완료 신호를 확인하지 못했습니다. 임시저장 목록을 직접 확인해 주세요.")
    return False


def process_post(
    page,
    cfg: dict,
    post: dict,
    title_prefix: str = "",
    publish_delay: int = -1,
    test_mode: bool = False,
) -> dict:
    """
    글 1개를 에디터에 넣고 발행 방식대로 처리한다.
    publish_delay: -1=임시저장만, 0=즉시 발행, >0=그만큼(분) 뒤 발행.
    테스트 모드에서 발행하면 비공개로 발행한다.
    결과 dict 반환: {title, saved, published, url, settings}
    """
    blog_id = cfg["blogId"]
    title = f"{title_prefix}{post['title']}"
    log.info("처리 시작: %s (폴더 %s)", title, post["folder"])
    # 글마다 3~5분씩 걸려 여러 개면 30분을 넘을 수 있다. 잠금 파일 시각을 새로 해
    # 다른 실행이 '오래된 잠금'으로 보고 같이 돌지 않게 한다.
    try:
        if LOCK_PATH.exists():
            LOCK_PATH.touch()
    except OSError:
        pass

    # 본문의 이미지를 모두 파일로 만들고 본문을 이미지 기준으로 조각낸다 (에디터를 열기 전에)
    parts, images = build_post_parts(post["body_html"], post["folder"])
    log.info("이미지 %d개 추출, 본문 %d조각", len(images), len(parts))

    # 글 쓰는 시간: 에디터를 연 뒤 발행 창을 열기 전까지를 3~5분(설정)에 맞춘다.
    # 앞 70%는 본문 조각 사이에 나눠 쉬고, 나머지는 본문을 천천히 훑어보며 채운다.
    write_seconds = write_duration_seconds(cfg)
    write_started = time.monotonic()
    pace_until = write_started + write_seconds * 0.7 if write_seconds > 0 else None
    review_until = write_started + write_seconds if write_seconds > 0 else None
    if write_seconds > 0:
        log.info("이 글은 약 %s 동안 천천히 씁니다.", format_duration(write_seconds))

    page.goto(
        f"https://blog.naver.com/{blog_id}?Redirect=Write",
        wait_until="domcontentloaded",
        timeout=60000,
    )
    page.wait_for_timeout(2500)

    if page_has_security_challenge(page):
        raise RuntimeError("보안 확인/CAPTCHA 화면이 감지되어 중단합니다.")
    if "nidlogin" in page.url:
        raise RuntimeError("로그인이 풀려 있습니다. UI의 2번 네이버 로그인을 다시 실행해 주세요.")

    dismiss_draft_popup(page)

    # 제목 입력 (에디터 로딩을 기다리며 프레임 전체에서 탐색)
    title_done = False
    title_selectors = (
        ".se-title-text .se-text-paragraph",
        ".se-title-text",
        "[class*='title'] [contenteditable='true']",
        ".se-documentTitle .se-text-paragraph",
    )
    for _ in range(10):
        for selector in title_selectors:
            el = find_visible(page, selector, timeout_ms=1200)
            if el is not None:
                try:
                    el.click(timeout=3000)
                    page.keyboard.type(title, delay=random.randint(80, 180))
                    title_done = True
                    break
                except Exception:  # noqa: BLE001
                    continue
        if title_done:
            break
        page.wait_for_timeout(1500)
    if not title_done:
        log.error("프레임 목록: %s", [f.url for f in frames_of(page)])
        screenshot(page, "title_fail")
        raise RuntimeError("제목 입력 영역을 찾지 못했습니다.")
    log.info("제목 입력 완료")

    # 본문 조각 + 이미지를 차례로 넣는다 (실패 시 타이핑 폴백 없이 중단, 처리 완료로 표시하지 않음)
    # 넣어야 할 이미지 = 사진으로 올린 이미지 + HTML로 붙여넣은 브랜드커넥트 이미지
    linked_images = sum(len(IMG_TAG_RE.findall(part)) for part in parts)
    expected_images = len(images) + linked_images
    try:
        written = write_body(page, post, parts, images, pace_until=pace_until)
        image_count = _wait_image_count(page, expected_images) if written else 0
    finally:
        shutil.rmtree(post_image_dir(post["folder"]), ignore_errors=True)
    if not written:
        screenshot(page, "paste_fail")
        raise RuntimeError("본문/이미지 넣기에 실패했습니다. 발행하지 않고 멈춥니다. (처리 완료로 표시하지 않음)")
    # 임시저장/발행 전에 에디터 안 이미지 수가 넣어야 할 이미지 수와 같은지 확인한다.
    log.info("에디터 이미지 %d개 / 넣어야 할 이미지 %d개 (사진 %d + 브랜드커넥트 %d)",
             image_count, expected_images, len(images), linked_images)
    if image_count != expected_images:
        screenshot(page, "image_mismatch")
        raise RuntimeError(
            f"에디터 이미지 수({image_count})가 넣어야 할 이미지 수({expected_images})와 다릅니다. "
            "발행하지 않고 멈춥니다. (처리 완료로 표시하지 않음)"
        )
    log.info("본문 넣기 완료")

    # 바로 발행 패널을 열지 않고, 본문을 천천히 한 번 훑어본다.
    review_body_slowly(page, until=review_until)
    if write_seconds > 0:
        log.info("글 쓰기에 %s 걸렸습니다.", format_duration(time.monotonic() - write_started))

    # 발행 패널을 한 번 열고 카테고리/태그 설정 (실패해도 다음 단계는 진행)
    settings = {"category": False, "tags": 0}
    panel_open = open_publish_panel(page)
    if panel_open:
        settings = apply_category_and_tags(page, cfg, post["tags"])

    if publish_delay >= 0:
        # 발행 모드: 패널을 열어둔 채 대기 후 발행
        if not panel_open:
            log.error("발행 패널을 열지 못해 발행할 수 없습니다. 임시저장으로 대신합니다.")
            saved = save_draft(page)
            if not saved:
                screenshot(page, "save_unconfirmed")
            return {
                "title": title,
                "saved": saved,
                "published": False,
                "url": None,
                "settings": settings,
            }
        if test_mode:
            log.info("테스트 모드이므로 비공개로 발행합니다. (공개되지 않습니다)")
            set_private_visibility(page)
        if publish_delay > 0:
            # 네이버 예약 발행 (발행 시간 '예약' + 지금+N분을 10분 단위로 올린 시각)
            outcome = reserve_and_publish(page, publish_delay)
            if outcome["reserve_failed"]:
                screenshot(page, "reserve_fail")
                log.error("예약 시각을 넣지 못해 발행하지 않고 임시저장으로 대신합니다.")
                close_publish_panel(page)
                saved = save_draft(page)
                if not saved:
                    screenshot(page, "save_unconfirmed")
                return {
                    "title": title,
                    "saved": saved,
                    "published": False,
                    "url": None,
                    "settings": settings,
                }
        else:
            outcome = wait_and_publish(page, publish_delay)
        if not outcome["published"]:
            screenshot(page, "publish_unconfirmed")
        return {
            "title": title,
            "saved": False,
            "published": outcome["published"],
            "url": outcome["url"],
            "reserved_at": outcome.get("reserved_at"),
            "settings": settings,
        }

    # 임시저장 모드: 패널 닫고 임시저장
    if panel_open:
        close_publish_panel(page)
    saved = save_draft(page)
    if not saved:
        screenshot(page, "save_unconfirmed")
    return {
        "title": title,
        "saved": saved,
        "published": False,
        "url": None,
        "settings": settings,
    }


# ---------------------------------------------------------------------------
# 실행 모드
# ---------------------------------------------------------------------------

def read_gui_credentials() -> tuple[str, str, bool | None]:
    """
    GUI가 표준입력 첫 줄로 보낸 로그인 정보를 읽는다.
    비밀번호를 명령줄 인자로 넘기지 않기 위한 방식이다.
    반환: (아이디, 비밀번호, 저장 여부) — 저장 여부는 True/False/None(지정 없음)
    """
    if os.environ.get("NAVER_CREDENTIALS_VIA_STDIN") != "1":
        return "", "", None
    try:
        line = sys.stdin.readline()
        data = json.loads(line) if line.strip() else {}
        return (
            str(data.get("user_id", "")).strip(),
            str(data.get("password", "")),
            bool(data.get("save_credentials")) if "save_credentials" in data else None,
        )
    except Exception:  # noqa: BLE001
        return "", "", None


def run_login(cfg: dict) -> int:
    from playwright.sync_api import sync_playwright

    entered_id, entered_password, save_flag = read_gui_credentials()
    saved = load_credentials()

    # 저장 체크를 끄고 로그인하면 저장된 자격증명 파일을 삭제한다.
    if save_flag is False:
        delete_credentials()
        saved = None

    # 사용할 자격증명 결정: 입력값 우선, 비밀번호가 비어 있으면 저장된 값 사용
    use_id, use_password = entered_id, entered_password
    if not use_password and saved is not None and (not use_id or use_id == saved[0]):
        use_id, use_password = saved
    entered_new_password = bool(entered_id and entered_password)

    print("=" * 60)
    print("네이버 로그인 모드입니다.")
    if use_id and use_password:
        print("입력된 아이디/비밀번호로 자동 로그인을 시도합니다.")
        print("보안 확인(CAPTCHA)이 뜨면 열린 크롬에서 직접 풀어 주세요.")
    else:
        print("열리는 크롬 창에서 네이버에 직접 로그인해 주세요.")
    print("로그인할 때 '로그인 상태 유지'를 꼭 체크해 주세요.")
    print("체크하지 않으면 창을 닫을 때 로그인이 풀립니다.")
    if save_flag:
        print("저장이 켜져 있어, 로그인에 성공하면 비밀번호를 Windows 계정으로 암호화해 저장합니다.")
    print("=" * 60)

    def finish_success(context, account: str | None = None) -> int:
        """account: 로그인된 아이디. None이면 이번에 쓴 아이디(use_id)."""
        if save_flag and entered_new_password:
            save_credentials(entered_id, entered_password)
        save_login_state(context)
        save_login_account(use_id if account is None else account)
        context.close()
        return 0

    def wait_manual(context, page, prompt: str) -> bool:
        """사용자가 직접 로그인/보안 확인을 마칠 때까지 기다리고 유지 여부를 확인."""
        try:
            input(prompt)
        except EOFError:
            pass
        # 로그인 직후 쿠키가 자리 잡을 시간을 준다.
        for _ in range(10):
            if "NID_AUT" in cookie_names(context):
                _visit_blog_home_after_login(page, cfg.get("blogId", "makeccm"))
                return True
            page.wait_for_timeout(1000)
        if "NID_AUT" in cookie_names(context):
            _visit_blog_home_after_login(page, cfg.get("blogId", "makeccm"))
            return True
        return False

    with sync_playwright() as p:
        context = launch_context(p, cfg)
        page = context.pages[0] if context.pages else context.new_page()
        restore_login_state(context)
        # 아이디를 바꿨으면 예전 계정 로그인을 지우고 새 아이디로 로그인한다.
        # 어느 계정인지 기록이 없을 때는(이 기능 전에 로그인한 경우) 비밀번호가 있어 자동 로그인할 수
        # 있을 때만 한 번 다시 로그인한다.
        switch_account_if_needed(context, page, use_id, when_unknown=bool(use_id and use_password))
        already = is_logged_in(context, page)

        if already and "NID_AUT" in cookie_names(context):
            print("이미 로그인되어 있습니다. 그대로 사용하시면 됩니다.")
            # 다시 로그인하지 않았으므로 어느 계정인지에 대한 기록은 그대로 둔다.
            return finish_success(context, account=load_login_account())

        if already:
            # 세션 쿠키만 있으면 창을 닫을 때 로그인이 풀린다.
            print("주의: 로그인은 되어 있지만 '로그인 상태 유지'가 꺼져 있습니다.")
            if use_id and use_password:
                print("로그아웃 후 자동 로그인을 시도합니다.")
                try:
                    page.goto(
                        "https://nid.naver.com/nidlogin.logout",
                        wait_until="domcontentloaded",
                        timeout=30000,
                    )
                    page.wait_for_timeout(1000)
                except Exception:  # noqa: BLE001
                    pass
                result = attempt_auto_login(context, page, use_id, use_password, cfg.get("blogId", "makeccm"))
                if result == "success":
                    print("로그인 유지 확인 완료! 이제 테스트 실행을 눌러 보세요.")
                    return finish_success(context)
                print("자동 로그인이 끝나지 않았습니다. 열린 크롬에서 직접 로그인해 주세요.")
                print("'로그인 상태 유지'를 꼭 체크해 주세요.")
            else:
                print("이 상태로 창을 닫으면 로그인이 풀립니다.")
                print("열린 크롬에서 로그아웃한 뒤, '로그인 상태 유지'를 체크하고 다시 로그인해 주세요.")
            if wait_manual(context, page, "다시 로그인 완료 후 엔터: "):
                print("로그인 유지 확인 완료! 이제 테스트 실행을 눌러 보세요.")
                return finish_success(context)
            print("아직 '로그인 상태 유지'가 확인되지 않았습니다.")
            print("로그아웃 후 유지 체크하고 다시 로그인해 주세요.")
            context.close()
            return 1

        # 로그인 안 된 상태
        if use_id and use_password:
            result = attempt_auto_login(context, page, use_id, use_password, cfg.get("blogId", "makeccm"))
            if result == "success":
                print("로그인 확인 완료! 이제 테스트 실행을 눌러 보세요.")
                return finish_success(context)
            if result == "captcha":
                print("보안 확인(CAPTCHA)이 떴습니다. 열린 크롬에서 직접 풀어 주세요.")
            else:
                print("자동 로그인이 끝나지 않았습니다. 열린 크롬에서 직접 로그인해 주세요.")
            print("'로그인 상태 유지'를 꼭 체크해 주세요.")
        else:
            _visit_naver_main_before_login(page)
            page.goto(
                "https://nid.naver.com/nidlogin.login",
                wait_until="domcontentloaded",
                timeout=60000,
            )
            _human_pause(page, 1000, 2000)

        if wait_manual(context, page, "로그인 완료 후 엔터: "):
            print("로그인 확인 완료! 이제 테스트 실행을 눌러 보세요.")
            return finish_success(context)
        if is_logged_in(context, page):
            print("주의: '로그인 상태 유지'가 체크되지 않은 것 같습니다.")
            print("창을 닫으면 로그인이 풀립니다. 로그아웃 후 유지 체크하고 다시 로그인해 주세요.")
        else:
            print("로그인이 확인되지 않았습니다. 다시 시도해 주세요.")
        context.close()
        return 1

def collect_target_posts(cfg: dict, state: dict, force: bool, test_mode: bool) -> list[dict]:
    folders = github_list_post_folders(cfg)
    log.info("GitHub 글 폴더 %d개 확인", len(folders))

    if test_mode:
        if not folders:
            log.warning("테스트할 글이 없습니다.")
            return []
        latest = folders[-1]
        log.info("테스트 모드: 가장 최근 글 1개 사용 (%s)", latest["folder"])
        return [fetch_post(cfg, latest)]

    today = datetime.now(KST).strftime("%Y%m%d")
    todays = [f for f in folders if f["date"] == today]
    log.info("오늘(%s) 날짜 글: %d개", today, len(todays))
    if not todays:
        return []

    published = fetch_published_titles(cfg["blogId"])
    targets = []
    for folder_info in todays:
        if not force and folder_info["folder"] in state["processed"]:
            log.info("이미 처리한 글 건너뜀: %s", folder_info["folder"])
            continue
        post = fetch_post(cfg, folder_info)
        if normalize_title(post["title"]) in published:
            log.info("이미 발행된 글 건너뜀: %s", post["title"])
            state["processed"][folder_info["folder"]] = {
                "title": post["title"],
                "status": "already_published",
                "checked_at": datetime.now(KST).isoformat(timespec="seconds"),
            }
            save_state(state)
            continue
        targets.append(post)
    return targets


def describe_publish_delay(publish_delay: int) -> str:
    if publish_delay < 0:
        return "임시저장만 (발행 안 함)"
    if publish_delay == 0:
        return "즉시 발행"
    return f"네이버 예약 발행 (지금 + {publish_delay}분, 10분 단위로 올림)"


def run(
    cfg: dict,
    test_mode: bool = False,
    force: bool = False,
    publish_delay: int = -1,
) -> int:
    from playwright.sync_api import sync_playwright

    log.info("발행 방식: %s", describe_publish_delay(publish_delay))
    if not test_mode:
        # 매번 정각/같은 간격으로 확인하지 않도록 시작 전에 무작위로 기다린다.
        # 테스트 모드와 로그인 모드에서는 기다리지 않는다.
        try:
            jitter_max = max(0, int(cfg.get("scheduleJitterSeconds", 20)))
        except (TypeError, ValueError):
            jitter_max = 20
        if jitter_max > 0:
            wait_seconds = random.uniform(0, jitter_max)
            log.info(
                "실행 시간 흔들기: 확인 시작 전 0~%d초 중 %s 기다립니다. "
                "(config.json의 scheduleJitterSeconds로 조절, 0이면 대기 없음)",
                jitter_max,
                format_duration(wait_seconds),
            )
            sleep_with_log(wait_seconds, "실행 시작 대기")
    state = load_state()
    try:
        targets = collect_target_posts(cfg, state, force, test_mode)
    except urllib.error.URLError as e:
        log.error("GitHub 조회 실패 (인터넷 연결 확인): %s", e)
        return 1
    except Exception as e:  # noqa: BLE001
        log.error("글 수집 중 오류: %s", e)
        return 1

    if not targets:
        log.info("처리할 글이 없습니다. 종료합니다.")
        return 0

    max_posts = max_posts_from_env()
    if max_posts is not None and not test_mode and len(targets) > max_posts:
        # news-bot이 계정 여러 개에 글을 나눠 쓸 때: 가장 최근 글부터 정한 수만 쓰고,
        # 나머지는 처리 기록에 남기지 않아 다음 계정이 쓴다.
        log.info("이번 실행에서는 %d개만 씁니다 (나머지 %d개는 다음 계정이 씁니다).",
                 max_posts, len(targets) - max_posts)
        targets = targets[-max_posts:]

    log.info("처리 대상 %d개: %s", len(targets), [t["title"] for t in targets])

    with sync_playwright() as p:
        context = launch_context(p, cfg)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.on("dialog", lambda d: d.accept())
            restore_login_state(context)
            # 저장된 아이디가 지금 로그인된 계정과 다르면(아이디를 바꿔 저장한 경우) 로그아웃해서
            # 아래에서 저장된 아이디로 다시 로그인하게 한다. 어느 계정인지 모르면 그대로 쓴다.
            saved_for_switch = load_credentials()
            if saved_for_switch is not None:
                switch_account_if_needed(context, page, saved_for_switch[0], when_unknown=False)
            if not is_logged_in(context, page):
                # 저장된 자격증명이 있으면 자동 로그인을 한 번만 시도한다.
                saved = load_credentials()
                if saved is None:
                    log.error("네이버 로그인이 되어 있지 않습니다. UI의 2번 네이버 로그인을 먼저 실행해 주세요.")
                    return 1
                log.info("로그인이 풀려 있어 저장된 정보로 자동 로그인을 한 번 시도합니다.")
                result = attempt_auto_login(context, page, saved[0], saved[1], cfg.get("blogId", "makeccm"))
                if result == "captcha":
                    log.error("자동 로그인 중 보안 확인(CAPTCHA)이 떠서 중단합니다. UI의 2번 네이버 로그인에서 직접 풀어 주세요.")
                    return 1
                if result != "success":
                    log.error("자동 로그인에 실패했습니다. UI의 2번 네이버 로그인을 다시 실행해 주세요.")
                    return 1
                save_login_state(context)
                save_login_account(saved[0])

            # 임시저장 목록 제목 대조 (일반 모드에서만, 방어적)
            draft_titles: set[str] = set()
            if cfg.get("checkDraftList", True) and not test_mode:
                try:
                    page.goto(
                        f"https://blog.naver.com/{cfg['blogId']}?Redirect=Write",
                        wait_until="domcontentloaded",
                        timeout=60000,
                    )
                    page.wait_for_timeout(2500)
                    dismiss_draft_popup(page)
                    draft_titles = scan_draft_titles(page)
                except Exception as e:  # noqa: BLE001
                    log.warning("임시저장 목록 확인 단계 오류 (계속 진행): %s", e)

            success = 0
            for idx, post in enumerate(targets):
                if (
                    not test_mode
                    and not force
                    and normalize_title(post["title"]) in draft_titles
                ):
                    log.info("임시저장에 이미 있는 글 건너뜀: %s", post["title"])
                    state["processed"][post["folder"]] = {
                        "title": post["title"],
                        "status": "already_in_drafts",
                        "checked_at": datetime.now(KST).isoformat(timespec="seconds"),
                    }
                    save_state(state)
                    continue
                try:
                    result = process_post(
                        page,
                        cfg,
                        post,
                        title_prefix="[테스트] " if test_mode else "",
                        publish_delay=publish_delay,
                        test_mode=test_mode,
                    )
                except Exception as e:  # noqa: BLE001
                    log.error("글 처리 실패 (%s): %s", post["title"], e)
                    screenshot(page, "post_fail")
                    continue

                if publish_delay >= 0 and result.get("reserved_at") and result["published"]:
                    status = "reserved"
                elif publish_delay >= 0 and (result["published"] or not result["saved"]):
                    status = "published" if result["published"] else "publish_unconfirmed"
                else:
                    status = "draft_saved" if result["saved"] else "draft_unconfirmed"
                record = {
                    "folder": post["folder"],
                    "title": result["title"],
                    "status": status,
                    "publish_delay_minutes": publish_delay,
                    "category_set": result["settings"]["category"],
                    "tags_entered": result["settings"]["tags"],
                    "saved_at": datetime.now(KST).isoformat(timespec="seconds"),
                }
                if result.get("url"):
                    record["url"] = result["url"]
                if result.get("reserved_at"):
                    record["reserved_at"] = result["reserved_at"]
                if test_mode:
                    state["test"].append(record)
                else:
                    state["processed"][post["folder"]] = record
                save_state(state)
                success += 1
                if result["published"] and result.get("reserved_at"):
                    log.info("완료: %s (예약 발행: %s)", result["title"], result["reserved_at"].replace("T", " "))
                elif result["published"]:
                    log.info("완료: %s (발행됨: %s)", result["title"], result["url"])
                elif publish_delay >= 0 and not result["saved"]:
                    log.info("완료: %s (발행 확인 안 됨)", result["title"])
                else:
                    log.info("완료: %s (임시저장 확인: %s)", result["title"], result["saved"])

                if idx < len(targets) - 1:
                    # 여러 글을 연달아 처리할 때도 간격을 무작위로 둔다.
                    gap_seconds = random.uniform(60, 180)
                    log.info("다음 글까지 %s 기다립니다.", format_duration(gap_seconds))
                    page_wait_with_log(page, gap_seconds, "글 사이 대기")

            log.info("전체 완료: %d/%d개 처리 (%s)", success, len(targets), describe_publish_delay(publish_delay))
            return 0 if success == len(targets) else 1
        finally:
            context.close()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="네이버 블로그 자동화 (임시저장/지연 발행)")
    parser.add_argument("--login", action="store_true", help="네이버 로그인 모드")
    parser.add_argument("--test", action="store_true", help="가장 최근 글 1개로 테스트 (발행 모드면 비공개 발행)")
    parser.add_argument("--dry-run", action="store_true", help="브라우저 없이 오늘 글만 확인")
    parser.add_argument("--force", action="store_true", help="state.json 기록 무시")
    parser.add_argument(
        "--publish-delay",
        type=int,
        default=None,
        help="발행 방식: -1=임시저장만, 0=즉시 발행, >0=그만큼(분) 뒤로 네이버 예약 발행(10분 단위 올림). "
        "생략하면 config.json의 publishDelayMinutes 사용",
    )
    parser.add_argument("--clean-experience", metavar="목록.json", help="발행된 글에서 경험 문장 정리 (experience_cleanup.py)")
    parser.add_argument("--clean-from", default="", metavar="YYYY-MM-DD", help="이 날부터 발행된 글을 정리 (--clean-experience와 같이 쓰면 합친다)")
    parser.add_argument("--clean-to", default="", metavar="YYYY-MM-DD", help="이 날까지 (--clean-from과 같이 쓴다)")
    parser.add_argument("--clean-mode", choices=("check", "rehearse", "apply"), default="check",
                        help="check=확인만, rehearse=지워 보고 저장 안 함, apply=저장")
    parser.add_argument("--clean-limit", type=int, default=0, help="이만큼 정리하면 멈춤 (0이면 전부)")
    args = parser.parse_args()

    cfg = load_config()
    setup_logging()
    slot = apply_account_slot(cfg)
    if slot != 1:
        log.info("%d번 계정으로 실행합니다. (블로그: %s, 크롬 프로필: %s)", slot, cfg["blogId"], cfg["profileDir"])

    if args.login:
        return run_login(cfg)

    if args.clean_experience or args.clean_from:
        import experience_cleanup

        if not acquire_lock():
            return 1
        try:
            return experience_cleanup.run(
                sys.modules[__name__], cfg, args.clean_experience, args.clean_mode, args.clean_limit,
                args.clean_from, args.clean_to)
        finally:
            release_lock()

    if args.dry_run:
        state = load_state()
        targets = collect_target_posts(cfg, state, args.force, test_mode=False)
        log.info("오늘 처리 대상: %d개", len(targets))
        for t in targets:
            log.info("- %s (태그 %d개)", t["title"], len(t["tags"]))
        return 0

    publish_delay = (
        args.publish_delay
        if args.publish_delay is not None
        else int(cfg.get("publishDelayMinutes", -1))
    )

    if not acquire_lock():
        return 0
    try:
        return run(
            cfg,
            test_mode=args.test,
            force=args.force,
            publish_delay=publish_delay,
        )
    finally:
        release_lock()


if __name__ == "__main__":
    sys.exit(main())
