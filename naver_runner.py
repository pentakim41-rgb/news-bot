# -*- coding: utf-8 -*-
"""
naver_runner.py
----------------
네이버 블로그 자동화 프로그램(naver-draft-automation/naver_draft.py)을 실행한다.
화면은 gui.py의 "네이버작업" 탭이다.

- naver_draft.py는 고치지 않고 subprocess로 실행만 한다.
  * 글 넣기: `python naver_draft.py` (깃허브 업로드 성공 후)
  * 로그인: `python naver_draft.py --login`
  * news-bot을 exe로 실행 중이고 naver-draft-automation/naver_draft.exe가 있으면
    python 대신 그 exe를 같은 인자로 실행한다 (배포판: 회원 PC에 Python이 없어도 된다).
    naver-draft-automation의 gui.py와 같은 방식이다. 아이디/비밀번호는 명령줄에 넣지 않고,
    표준입력 첫 줄(JSON)로 넘긴다. 직접 로그인해야 할 때는 표준입력에 엔터를 보내
    "로그인 완료"를 알린다.
- 출력(표준 출력과 오류 출력)은 한 줄씩 log 함수로 넘기고, 끝나면 종료 코드를 남긴다.
- 계정은 3개까지 쓴다. 2번·3번 계정은 환경변수 NAVER_ACCOUNT_SLOT/NAVER_BLOG_ID로 알려 주고,
  naver_draft.py가 그 계정 전용 크롬 프로필과 로그인 파일을 쓴다. 체크된 계정을 차례로 실행하고,
  NAVER_MAX_POSTS로 계정마다 쓸 글 수를 정한다 (한 글은 한 계정에만 쓴다).
- 한 번에 하나만 실행한다 (처리 기록 state.json을 같이 쓴다). 실행 중에 글 넣기 요청이 오면
  지금 작업이 끝난 뒤 한 번 더 실행한다. naver_draft.py는 시작할 때 오늘 글 목록을 한 번만
  읽기 때문에, 실행 중에 새로 올라간 글은 다음 실행이 있어야 처리된다.
"""

import base64
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

import requests

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

NAVER_DIR = os.path.join(BASE_DIR, "naver-draft-automation")
SCRIPT_PATH = os.path.join(NAVER_DIR, "naver_draft.py")
# 배포 zip에 들어 있는 naver_draft.py 실행파일 (naver_draft.spec으로 빌드). 회원 PC에 Python이 없어도 된다.
EXE_PATH = os.path.join(NAVER_DIR, "naver_draft.exe")
# naver_draft.py가 실행하는 동안 만드는 잠금 파일. 내용은 그 프로세스 번호다.
LOCK_PATH = os.path.join(NAVER_DIR, ".run.lock")
# naver_draft.py --login이 저장하는 아이디와 암호화된 비밀번호 (Windows DPAPI)
CREDENTIALS_PATH = os.path.join(NAVER_DIR, "credentials.json")
# naver_draft.py의 설정과 처리 기록 (처리 기록에 있는 깃허브 글은 naver_draft.py가 건너뛴다)
NAVER_CONFIG_PATH = os.path.join(NAVER_DIR, "config.json")
STATE_PATH = os.path.join(NAVER_DIR, "state.json")
# naver_draft.py의 기본 설정과 같은 값 (config.json에 없을 때)
NAVER_DEFAULTS = {"repo": "pentakim41-rgb/navermake", "branch": "main", "postsDir": "posts"}
KST = timezone(timedelta(hours=9))
SKIP_STATUS = "skipped_older_by_newsbot"  # news-bot이 '최신 글만 쓰기'로 건너뛴 글

LOG_PREFIX = "[네이버]"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # 검은 콘솔 창을 띄우지 않는다

JOB_DRAFT = "draft"
JOB_LOGIN = "login"
JOB_CLEAN = "clean"  # 발행된 글의 경험 문장 정리 (naver_draft.py --clean-experience)

# 경험 문장 정리: 기본 목록 파일과 정리 기록 (experience_cleanup.py의 STATE_NAME)
CLEAN_LIST_PATH = os.path.join(NAVER_DIR, "dec-cleanup-list.json")
CLEAN_STATE_PATH = os.path.join(NAVER_DIR, "cleanup_state.json")
CLEAN_CHECK, CLEAN_ONE, CLEAN_ALL = "check", "one", "all"
CLEAN_NAMES = {CLEAN_CHECK: "확인만", CLEAN_ONE: "1편만 수정", CLEAN_ALL: "전체 수정"}


def clean_target_args(period: tuple | None, list_path: str) -> list:
    """경험 문장 정리의 대상 글을 고르는 인자. period는 (시작, 끝) 또는 None, list_path는 목록 파일 또는 "".
    둘 다 주면 합친 글이 대상이다."""
    args = ["--clean-from", period[0], "--clean-to", period[1]] if period else []
    return args + (["--clean-experience", list_path] if list_path else [])


def cleaned_count() -> int:
    """경험 문장을 지우고 저장까지 확인한 글 수."""
    try:
        with open(CLEAN_STATE_PATH, encoding="utf-8") as f:
            return sum(1 for r in json.load(f).values() if r.get("status") == "done")
    except (OSError, ValueError, AttributeError):
        return 0

# 네이버작업 탭의 계정 번호. 1번은 예전 파일(credentials.json, chrome-profile 등)을 그대로 쓰고,
# 2번·3번은 credentials_2.json, chrome-profile-2처럼 따로 쓴다 (naver_draft.py의 apply_account_slot).
ACCOUNT_SLOTS = (1, 2, 3)
# 다음에 글을 먼저 받을 계정 번호. 글이 모자라 못 받은 계정이 다음 실행에 먼저 받게 한다.
ACCOUNT_TURN_PATH = os.path.join(NAVER_DIR, "account_turn.json")


def credentials_path(slot: int = 1) -> str:
    """계정 번호의 아이디·암호화 비밀번호 파일."""
    return CREDENTIALS_PATH if slot == 1 else os.path.join(NAVER_DIR, f"credentials_{slot}.json")


def blog_id_key(slot: int = 1) -> str:
    """naver-draft-automation/config.json에서 계정 번호의 블로그 아이디를 담는 키."""
    return "blogId" if slot == 1 else f"blogId_{slot}"


def repo_key(slot: int = 1) -> str:
    """naver-draft-automation/config.json에서 계정이 글을 가져올 저장소("아이디/저장소")를 담는 키."""
    return "repo" if slot == 1 else f"repo_{slot}"


def topic_key(slot: int = 1) -> str:
    """naver-draft-automation/config.json에서 계정 저장소의 주제(구분용 메모)를 담는 키."""
    return "topic" if slot == 1 else f"topic_{slot}"


# 저장소 주제: 어떤 글을 모아 둔 저장소인지 구분하는 표시일 뿐, 글쓰기에는 쓰지 않는다.
# {저장하는 이름: 화면에 같이 보여 줄 영어 이름}
REPO_TOPICS = {
    "여행": "Travel",
    "요리·맛집": "Cooking & Food",
    "패션·뷰티": "Fashion & Beauty",
    "육아": "Parenting",
    "반려동물": "Pets",
    "재테크": "Personal Finance",
    "건강": "Health",
    "자동차": "Cars / Automobiles",
    "부동산": "Real Estate",
    "리빙": "Living",
}


def account_env(slot: int, blog_id: str) -> dict:
    """naver_draft.py가 그 계정의 파일·크롬 프로필·블로그를 쓰게 하는 환경변수.
    1번 계정은 아무것도 넘기지 않는다 (예전과 똑같이 config.json의 blogId와 기본 파일을 쓴다)."""
    if slot == 1:
        return {}
    return {"NAVER_ACCOUNT_SLOT": str(slot), "NAVER_BLOG_ID": blog_id}


def load_account_turn() -> int:
    try:
        with open(ACCOUNT_TURN_PATH, encoding="utf-8") as f:
            slot = int(json.load(f).get("next_slot", 1))
        return slot if slot in ACCOUNT_SLOTS else 1
    except Exception:  # noqa: BLE001 — 없거나 깨졌으면 1번부터
        return 1


def save_account_turn(slot: int) -> None:
    try:
        with open(ACCOUNT_TURN_PATH, "w", encoding="utf-8") as f:
            json.dump({"next_slot": int(slot)}, f)
    except OSError:
        pass


def order_from_turn(slots: list, start: int) -> list:
    """계정 번호 목록을 start번(없으면 그다음 번호)부터 돌아가는 순서로 늘어놓는다.
    예: [1, 2, 3], start=2 → [2, 3, 1] / [1, 3], start=2 → [3, 1]"""
    slots = sorted(slots)
    for i, slot in enumerate(slots):
        if slot >= start:
            return slots[i:] + slots[:i]
    return slots


def use_exe() -> bool:
    """news-bot을 exe로 실행 중이고 naver_draft.exe가 있으면 그것을 실행한다.
    소스(python)로 실행할 때는 예전처럼 항상 python naver_draft.py를 쓴다."""
    return getattr(sys, "frozen", False) and os.path.isfile(EXE_PATH)


def script_exists() -> bool:
    return use_exe() or os.path.isfile(SCRIPT_PATH)


def script_display_path() -> str:
    """화면 표시용 경로 (프로그램 폴더 기준)."""
    path = EXE_PATH if use_exe() else SCRIPT_PATH
    try:
        return os.path.relpath(path, BASE_DIR)
    except ValueError:  # 드라이브가 다르면 상대 경로를 만들 수 없다
        return path


def saved_credential_info(slot: int = 1) -> tuple[str, bool]:
    """credentials.json(2번·3번 계정은 credentials_2.json 등)에서 저장된 아이디와 비밀번호 저장 여부만 읽는다.
    비밀번호는 복호화하지 않는다 (naver-draft-automation의 gui.py와 같은 방식).
    반환: (저장된 아이디, 비밀번호 저장 여부)"""
    try:
        with open(credentials_path(slot), encoding="utf-8") as f:
            data = json.load(f)
        return str(data.get("user_id", "")).strip(), bool(data.get("password_dpapi_b64"))
    except Exception:  # noqa: BLE001 — 파일이 없거나 깨졌으면 저장된 정보가 없는 것으로 본다
        return "", False


def find_python() -> str | None:
    """`python` 명령(PATH의 python)으로 실행한다. 못 찾으면 이 프로그램을 돌리는 python을 쓴다."""
    found = shutil.which("python")
    if found:
        return found
    if getattr(sys, "frozen", False) or not sys.executable:
        return None  # exe로 실행 중이면 sys.executable은 python이 아니다
    exe = sys.executable
    if os.path.basename(exe).lower() == "pythonw.exe":
        console = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.isfile(console):
            return console
    return exe


def build_command(*args) -> list | None:
    if use_exe():
        return [EXE_PATH, *args]
    python = find_python()
    return [python, SCRIPT_PATH, *args] if python else None


def _child_env(extra: dict | None = None) -> dict:
    env = dict(os.environ)
    # 한글 출력이 깨지거나 몰아서 늦게 나오지 않게 한다 (naver-draft-automation의 gui.py와 같은 설정)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    if getattr(sys, "frozen", False):
        # exe의 런타임 훅이 넣은 exe 전용 브라우저 경로는 자식 python에 넘기지 않는다.
        bundled = os.path.join(os.path.dirname(sys.executable), "ms-playwright")
        current = env.get("PLAYWRIGHT_BROWSERS_PATH", "")
        if current and os.path.normcase(os.path.abspath(current)) == os.path.normcase(bundled):
            env.pop("PLAYWRIGHT_BROWSERS_PATH")
    if extra:
        env.update(extra)
    return env


def _terminate(proc) -> None:
    # naver-draft-automation의 gui.py "실행 중지"와 같은 방식.
    # python이 끝나면 Playwright가 자기가 띄운 크롬을 닫는다.
    if proc.poll() is None:
        try:
            proc.terminate()
        except OSError:
            pass


def _load_naver_config() -> dict:
    cfg = dict(NAVER_DEFAULTS)
    try:
        with open(NAVER_CONFIG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


def read_naver_config_file() -> dict:
    """naver-draft-automation/config.json에 저장된 내용만 그대로 읽는다 (기본값은 섞지 않는다).
    설정 내보내기에 쓴다. 없거나 읽지 못하면 빈 dict."""
    try:
        with open(NAVER_CONFIG_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        return {}


def export_account_ids() -> dict:
    """설정 내보내기용: {"1": 네이버 아이디, ...}. 비밀번호는 담지 않는다.
    저장된 아이디가 없으면(비밀번호 저장 없이 로그인) 로그인할 때 적어 둔 login_account.json의 아이디를 쓴다."""
    ids = {}
    for slot in ACCOUNT_SLOTS:
        user_id = saved_credential_info(slot)[0]
        if not user_id:
            name = "login_account.json" if slot == 1 else f"login_account_{slot}.json"
            try:
                with open(os.path.join(NAVER_DIR, name), encoding="utf-8") as f:
                    user_id = str(json.load(f).get("user_id", "")).strip()
            except Exception:  # noqa: BLE001 — 없거나 깨졌으면 아이디를 모르는 것으로 본다
                user_id = ""
        if user_id:
            ids[str(slot)] = user_id
    return ids


def import_account_ids(ids: dict) -> bool:
    """설정 불러오기용: 계정별 네이버 아이디를 credentials.json(2번·3번은 credentials_2.json 등)에 적는다.
    이미 같은 아이디가 있으면 저장된 비밀번호를 지키려고 그대로 두고, 다른 아이디면 비밀번호 없이 바꾼다.
    하나라도 저장하지 못하면 False."""
    ok = True
    for slot in ACCOUNT_SLOTS:
        user_id = str(ids.get(str(slot)) or "").strip()
        if not user_id or saved_credential_info(slot)[0].lower() == user_id.lower():
            continue
        target = credentials_path(slot)
        try:
            tmp = target + ".newsbot.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"user_id": user_id}, f, ensure_ascii=False, indent=2)
            os.replace(tmp, target)
        except OSError:
            ok = False
    return ok


def load_publish_delay() -> int:
    """naver_draft.py의 발행 방식(config.json의 publishDelayMinutes)을 읽는다.
    -1=임시저장만, 0=즉시 발행, 1 이상=그만큼(분) 뒤 발행. 없거나 읽지 못하면 -1."""
    try:
        return int(_load_naver_config().get("publishDelayMinutes", -1))
    except (TypeError, ValueError):
        return -1


def save_naver_config(updates: dict) -> bool:
    """naver-draft-automation/config.json에서 updates의 키만 바꿔 저장한다. 다른 설정은 그대로 둔다.
    naver-draft-automation의 gui.py(시작하기.bat)도 같은 파일을 쓰므로 두 화면이 같은 설정을 쓴다."""
    try:
        cfg = {}
        if os.path.exists(NAVER_CONFIG_PATH):
            with open(NAVER_CONFIG_PATH, encoding="utf-8") as f:
                cfg = json.load(f)
        if not isinstance(cfg, dict):
            return False
        cfg.update(updates)
        tmp = NAVER_CONFIG_PATH + ".newsbot.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, NAVER_CONFIG_PATH)
        return True
    except (OSError, ValueError, TypeError):
        return False


# 깃허브 아이디(소유자)와 저장소 이름에 쓸 수 있는 글자
_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


def is_valid_owner(owner: str) -> bool:
    return bool(_OWNER_RE.match(owner or ""))


def is_valid_repo(repo: str) -> bool:
    return bool(_REPO_RE.match(repo or "")) and repo not in (".", "..")


def source_repo_name(slot: int = 1, cfg: dict | None = None) -> str:
    """그 계정이 글을 가져올 저장소 "아이디/저장소". 정하지 않았으면 "".
    배포판에는 config.json이 없다. 없을 때 기본값(관리자 저장소)을 쓰면 관리자 글이 보이거나 쓰이므로
    저장하기 전에는 저장소가 없는 것으로 본다.
    2번·3번 저장소를 저장한 적이 없으면(저장소가 하나뿐이던 예전 설정) 예전처럼 repo를 같이 쓴다."""
    if cfg is None:
        cfg = read_naver_config_file()
    return str(cfg.get(repo_key(slot), cfg.get("repo", "")) or "").strip()


def source_repo_names() -> list:
    """계정들이 글을 가져오는 저장소 ["아이디/저장소", ...]. 같은 저장소는 한 번만 넣는다."""
    cfg = read_naver_config_file()
    names = {}
    for slot in ACCOUNT_SLOTS:
        name = source_repo_name(slot, cfg)
        if name:
            names.setdefault(name.lower(), name)
    return list(names.values())


def load_repo_topic(slot: int = 1) -> str:
    """그 계정 저장소의 주제. 고르지 않았으면 ""."""
    topic = str(read_naver_config_file().get(topic_key(slot), "") or "").strip()
    return topic if topic in REPO_TOPICS else ""


def blog_id_configured(slot: int = 1) -> bool:
    """글 쓸 블로그 아이디를 사용자가 저장했는지 (config.json에 blogId, 2번·3번은 blogId_2 등이 있는지)."""
    return bool(str(read_naver_config_file().get(blog_id_key(slot), "")).strip())


def load_source_repo(slot: int = 1) -> tuple[str, str]:
    """그 계정이 글을 가져오는 깃허브 저장소를 (아이디, 저장소)로 나눠 돌려준다. 없으면 ("", "")."""
    owner, _, repo = source_repo_name(slot).partition("/")
    return owner.strip(), repo.strip()


_BLOG_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,30}$")


def is_valid_blog_id(blog_id: str) -> bool:
    """네이버 블로그 아이디(blog.naver.com/ 뒤)에 쓸 수 있는 글자인지."""
    return bool(_BLOG_ID_RE.match(blog_id or ""))


def load_blog_id(slot: int = 1) -> str:
    """그 계정이 글을 쓰는 블로그 아이디(config.json의 blogId, 2번·3번은 blogId_2 등). 저장 안 했으면 ""."""
    if not blog_id_configured(slot):
        return ""  # 배포판 첫 실행: naver_draft.py 기본값(관리자 블로그)을 쓰지 않는다
    return str(read_naver_config_file().get(blog_id_key(slot), "")).strip()


def configured_accounts(enabled) -> list:
    """글을 쓸 계정 [(번호, 블로그 아이디), ...]. enabled는 계정별 체크 여부 [1번, 2번, 3번]
    (news-bot config.json의 naver_accounts_enabled). 체크했고 블로그 아이디를 저장한 계정만 넣는다."""
    if not isinstance(enabled, (list, tuple)):
        enabled = [True]
    accounts = []
    for i, slot in enumerate(ACCOUNT_SLOTS):
        if i < len(enabled) and enabled[i]:
            blog_id = load_blog_id(slot)
            if blog_id:
                accounts.append((slot, blog_id))
    return accounts


def _dpapi_protect(data: bytes) -> bytes | None:
    """Windows DPAPI(CryptProtectData)로 암호화한다. naver_draft.py의 _dpapi_transform과 같은 방식이라
    naver_draft.py가 그대로 풀 수 있다. 같은 PC의 같은 Windows 계정에서만 풀린다. 못 쓰면 None."""
    if os.name != "nt":
        return None
    try:
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]

        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        func = crypt32.CryptProtectData
        func.argtypes = [
            ctypes.POINTER(DATA_BLOB), wintypes.LPCWSTR, ctypes.POINTER(DATA_BLOB),
            ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DATA_BLOB),
        ]
        func.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p

        in_buffer = ctypes.create_string_buffer(data, len(data)) if data else ctypes.create_string_buffer(1)
        in_blob = DATA_BLOB(len(data), ctypes.cast(in_buffer, ctypes.POINTER(ctypes.c_byte)))
        out_blob = DATA_BLOB()
        if not func(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:  # noqa: BLE001
        return None


def save_credentials(user_id: str, password: str, slot: int = 1) -> bool:
    """네이버 아이디와 암호화한 비밀번호를 credentials.json(2번·3번 계정은 credentials_2.json 등)에
    저장한다 (naver_draft.py --login과 같은 형식).
    비밀번호 평문은 저장하지 않는다. 암호화를 못 쓰면 저장하지 않고 False."""
    target = credentials_path(slot)
    user_id = (user_id or "").strip()
    if not user_id or not password:
        return False
    encrypted = _dpapi_protect(password.encode("utf-8"))
    if encrypted is None:
        return False
    data = {
        "user_id": user_id,
        "password_dpapi_b64": base64.b64encode(encrypted).decode("ascii"),
        "save_credentials": True,
    }
    try:
        tmp = target + ".newsbot.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, target)
        return True
    except OSError:
        return False


def list_source_posts(repo: str, token: str = "") -> list:
    """글 가져올 저장소(repo = "아이디/저장소")의 posts/ 아래 글을 모두 돌려준다. 이름순(= 오래된 순).
    폴더 글(posts/<폴더>/글.html)과 바로 들어 있는 글 파일(posts/<글>.html) 둘 다 (naver_draft.py와 같은 규칙).
    이름은 YYYYMMDD_HHMMSS_로 시작해야 한다. 각 항목: {"name", "path", "is_file", "html_path"}.
    html_path는 글 HTML 파일 경로다 (폴더 글이면 폴더 바로 안의 .html, 못 찾으면 ""). 실패하면 예외."""
    cfg = _load_naver_config()
    prefix = str(cfg.get("postsDir", "posts")).rstrip("/") + "/"
    url = f"https://api.github.com/repos/{repo}/git/trees/{cfg.get('branch', 'main')}?recursive=1"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "news-bot"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    resp = requests.get(url, headers=headers, timeout=30)
    resp.raise_for_status()
    posts = []
    folder_html = {}  # 폴더 경로 -> 그 폴더 바로 안의 첫 .html 파일 경로
    tree = resp.json().get("tree", [])
    for item in tree:
        path = item.get("path", "")
        if item.get("type") == "blob" and path.startswith(prefix) and re.search(r"\.html?$", path, re.IGNORECASE):
            parent = path.rsplit("/", 1)[0]
            if parent != prefix.rstrip("/"):
                folder_html.setdefault(parent, path)
    for item in tree:
        path = item.get("path", "")
        kind = item.get("type")
        if kind not in ("tree", "blob") or not path.startswith(prefix):
            continue
        name = path[len(prefix):]
        if "/" in name:
            continue
        if kind == "blob":
            if not re.search(r"\.html?$", name, re.IGNORECASE):
                continue
            name = re.sub(r"\.html?$", "", name, flags=re.IGNORECASE)
        if re.match(r"^\d{8}_\d{6}_", name):
            posts.append({"name": name, "path": path, "is_file": kind == "blob",
                          "html_path": path if kind == "blob" else folder_html.get(path, "")})
    posts.sort(key=lambda p: p["name"])
    return posts


def list_today_folders(repo: str, token: str = "") -> list:
    """글 가져올 저장소의 글 중 오늘(한국 시간) 날짜 글 이름을 오래된 것부터 돌려준다.
    날짜는 naver_draft.py와 같이 이름 앞의 YYYYMMDD_HHMMSS로 판단한다. 실패하면 예외."""
    today = datetime.now(KST).strftime("%Y%m%d")
    return [p["name"] for p in list_source_posts(repo, token) if p["name"].startswith(today)]


def source_web_url(repo: str, path: str) -> str:
    """글 가져올 저장소의 파일·폴더를 깃허브 웹에서 여는 주소."""
    cfg = _load_naver_config()
    kind = "blob" if re.search(r"\.html?$", path, re.IGNORECASE) else "tree"
    return (f"https://github.com/{repo}/{kind}/{cfg.get('branch', 'main')}/"
            f"{urllib.parse.quote(path)}")


def source_preview_url(repo: str, html_path: str) -> str:
    """글 가져올 저장소의 HTML 파일을 브라우저에서 화면으로 보는 주소.
    업로드된 글 탭 '원본 리스트'와 같은 방식(htmlpreview.github.io + raw 주소)이다."""
    cfg = _load_naver_config()
    raw = (f"https://raw.githubusercontent.com/{repo}/{cfg.get('branch', 'main')}/"
           f"{urllib.parse.quote(html_path)}")
    return f"https://htmlpreview.github.io/?{raw}"


def load_processed() -> dict:
    """naver_draft.py의 처리 기록(state.json의 processed). {글 이름: 기록}. 못 읽으면 빈 dict."""
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            state = json.load(f)
        processed = state.get("processed", {}) if isinstance(state, dict) else {}
        return processed if isinstance(processed, dict) else {}
    except (OSError, ValueError):
        return {}


def today_processed() -> dict:
    """처리 기록 중 오늘(한국 시간) 글만 돌려준다. 글 이름이 "YYYYMMDD_..."로 시작한다.
    설정 내보내기에 담아 새 버전 폴더에서 오늘 쓴 글을 다시 쓰지 않게 한다."""
    today = datetime.now(KST).strftime("%Y%m%d")
    return {name: rec for name, rec in load_processed().items() if str(name).startswith(today + "_")}


def merge_processed(records: dict) -> bool:
    """처리 기록(state.json의 processed)에 records를 더한다. 이미 있는 글의 기록은 그대로 둔다.
    설정 불러오기에 쓴다. 실패하면 False."""
    if not records:
        return True
    try:
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                state = json.load(f)
        except FileNotFoundError:
            state = {}
        if not isinstance(state, dict):
            return False
        processed = state.setdefault("processed", {})
        if not isinstance(processed, dict):
            return False
        state.setdefault("test", [])
        for name, rec in records.items():
            processed.setdefault(str(name), rec)
        tmp = STATE_PATH + ".newsbot.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        os.replace(tmp, STATE_PATH)
        return True
    except (OSError, ValueError, TypeError):
        return False


# 처리 기록의 status → 화면 표시
PROCESSED_STATUS_TEXT = {
    "published": "발행됨",
    "reserved": "예약 발행",
    "publish_unconfirmed": "발행(확인 못 함)",
    "draft_saved": "임시저장",
    "draft_unconfirmed": "임시저장(확인 못 함)",
    "already_published": "이미 발행됨",
    "already_in_drafts": "이미 임시저장됨",
    SKIP_STATUS: "건너뜀",
}


def processed_status_text(record) -> str:
    if not record:
        return "안 씀"
    status = record.get("status", "") if isinstance(record, dict) else ""
    return PROCESSED_STATUS_TEXT.get(status, status or "처리됨")


def _title_from_folder(name: str) -> str:
    name = re.sub(r"^\d{8}_\d{6}_", "", name)
    name = re.sub(r"_\d{8}_\d{6}$", "", name)
    return name.replace("_", " ").strip()


def _remove_lock_left_by(pid: int) -> None:
    """중지로 끝낸 naver_draft.py는 잠금 파일을 지우지 못한다. 그대로 두면 naver_draft.py가
    30분 동안 '이미 실행 중'으로 보고 바로 끝나므로, 우리가 띄운 프로세스의 잠금 파일일 때만 지운다."""
    try:
        with open(LOCK_PATH, encoding="utf-8") as f:
            owner = f.read().strip()
        if owner == str(pid):
            os.remove(LOCK_PATH)
    except OSError:
        pass


class NaverDraftRunner:
    """naver_draft.py 실행기. log는 아무 스레드에서나 불러도 되는 함수여야 한다."""

    def __init__(self, log=print, get_github_token=None, get_accounts=None):
        self.log = log
        # 깃허브 글 목록을 읽을 때 쓸 토큰을 돌려주는 함수 (없거나 빈 값이면 토큰 없이 읽는다)
        self.get_github_token = get_github_token
        # 글을 쓸 계정 [(번호, 블로그 아이디), ...]을 돌려주는 함수 (저장된 설정에서 읽는다).
        # 없으면 1번 계정만 쓴다.
        self.get_accounts = get_accounts
        self.login_slot = 1           # 지금(또는 마지막) 로그인한 계정 번호
        self._lock = threading.Lock()
        self._running = False
        self._job = None              # 지금 하는 일: JOB_DRAFT / JOB_LOGIN / None
        self._pending = False         # 실행 중에 들어온 글 넣기 요청 → 끝난 뒤 한 번 더
        self._pending_limit = None    # 그 재실행 때 쓸 글 수 (None이면 제한 없음)
        self._stop_requested = False
        self._proc = None
        self.started_at = ""          # 지금(또는 마지막) 작업을 시작한 시각 "HH:MM:SS"
        # 마지막 글 넣기 결과: {"code": 종료 코드(실행 못 했으면 None), "finished_at": "HH:MM:SS", "stopped": bool}
        self.last_result = None
        # 마지막 로그인 결과 (모양은 last_result와 같다)
        self.last_login_result = None
        # 마지막 경험 문장 정리 결과 (모양은 last_result와 같다)
        self.last_clean_result = None

    def is_running(self) -> bool:
        return self._running

    def current_job(self):
        return self._job if self._running else None

    def has_pending(self) -> bool:
        return self._pending

    def request_run(self, reason: str, limit: int | None = None) -> None:
        """글 넣기(naver_draft.py)를 요청한다. 이미 무언가 실행 중이면 끝난 뒤 한 번 더 실행한다.
        limit을 주면 오늘 깃허브 글 중 네이버에 안 쓴 글을 가장 최근 것부터 limit개만 쓴다
        (더 오래된 안 쓴 글은 naver_draft.py의 처리 기록에 '건너뜀'으로 적어 쓰지 않게 한다).
        스케줄러 스레드에서 불러도 되고, 예외를 밖으로 내보내지 않는다."""
        with self._lock:
            if self._running:
                if not self._pending:
                    if self._job == JOB_LOGIN:
                        self._log(f"네이버 로그인이 끝나면 실행합니다. ({reason})")
                    else:
                        self._log(f"이미 실행 중이라, 끝나면 한 번 더 실행합니다. ({reason})")
                    self._pending_limit = limit
                elif limit is None or self._pending_limit is None:
                    self._pending_limit = None
                else:
                    self._pending_limit = max(self._pending_limit, limit)
                self._pending = True
                return
            self._start_locked(JOB_DRAFT, (reason, limit))

    def request_login(self, user_id: str, password: str, save_credentials: bool,
                      slot: int = 1, blog_id: str = "") -> bool:
        """`naver_draft.py --login`을 그 계정(slot)의 크롬 프로필로 실행한다.
        다른 작업이 실행 중이면 하지 않고 False.
        아이디/비밀번호는 표준입력으로만 넘기고 로그에 남기지 않는다."""
        payload = json.dumps(
            {"user_id": user_id, "password": password, "save_credentials": bool(save_credentials)},
            ensure_ascii=False,
        ) + "\n"
        with self._lock:
            if self._running:
                return False
            self.login_slot = slot
            return self._start_locked(JOB_LOGIN, (payload, slot, blog_id))

    def request_clean(self, target_args: list, action: str) -> bool:
        """발행된 글의 경험 문장 정리를 시작한다. target_args는 clean_target_args의 결과,
        action은 CLEAN_CHECK / CLEAN_ONE / CLEAN_ALL.
        다른 작업이 실행 중이면 하지 않고 False."""
        with self._lock:
            if self._running:
                return False
            return self._start_locked(JOB_CLEAN, (target_args, action))

    def send_login_done(self) -> bool:
        """직접 로그인(또는 보안 확인)을 마쳤다고 naver_draft.py --login에 알린다 (엔터 입력)."""
        with self._lock:
            proc = self._proc if self._job == JOB_LOGIN else None
        if proc is None or proc.stdin is None or proc.poll() is not None:
            return False
        try:
            proc.stdin.write("\n")
            proc.stdin.flush()
        except (OSError, ValueError):
            return False
        self._log("로그인 완료를 전달했습니다. 잠시 기다려 주세요...")
        return True

    def stop(self, job: str | None = None) -> bool:
        """실행 중인 작업을 끝내고 예약된 재실행도 취소한다.
        job을 주면 그 작업일 때만 끝낸다 (예약된 재실행은 어느 경우든 취소).
        끝낸 작업이 없으면 False."""
        with self._lock:
            self._pending = False
            if not self._running or (job is not None and self._job != job):
                return False
            self._stop_requested = True
            proc = self._proc
            stopping_login = self._job == JOB_LOGIN
        self._log("네이버 로그인을 중지합니다." if stopping_login else "중지합니다.")
        if proc is not None:
            _terminate(proc)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            else:
                _remove_lock_left_by(proc.pid)
        return True

    # ---------------------------------------------------------- 내부
    def _log(self, message: str) -> None:
        self.log(f"{LOG_PREFIX} {message}")

    def _start_locked(self, job: str, arg) -> bool:
        """self._lock을 잡은 상태에서 부른다."""
        self._running = True
        self._job = job
        self._pending = False
        self._stop_requested = False
        try:
            threading.Thread(target=self._worker, args=(job, arg), daemon=True).start()
        except RuntimeError as e:
            self._running = False
            self._job = None
            self._log(f"실행하지 못했습니다: {e}")
            return False
        return True

    def _worker(self, job: str, arg) -> None:
        while True:
            try:
                if job == JOB_LOGIN:
                    self._run_login(*arg)
                elif job == JOB_CLEAN:
                    self._run_clean(*arg)
                else:
                    self._run_draft(*arg)
            except Exception as e:  # 실행기 오류가 프로그램 전체를 멈추지 않게
                self._log(f"실행 중 오류가 났습니다: {e}")
                self._set_result(job, None)
            arg = None  # 로그인 정보는 더 들고 있지 않는다
            with self._lock:
                if self._pending:
                    self._pending = False
                    self._stop_requested = False
                    job = JOB_DRAFT
                    self._job = JOB_DRAFT
                    arg = ("실행 중에 추가로 들어온 요청", self._pending_limit)
                    self._pending_limit = None
                    continue
                self._running = False
                self._job = None
                return

    def _accounts(self) -> list:
        """글을 쓸 계정 [(번호, 블로그 아이디), ...]. get_accounts가 없으면 1번 계정만."""
        if self.get_accounts is None:
            blog_id = load_blog_id(1)
            return [(1, blog_id)] if blog_id else []
        try:
            return list(self.get_accounts() or [])
        except Exception as e:  # noqa: BLE001
            self._log(f"계정 설정을 읽지 못했습니다: {e}")
            return []

    def _run_draft(self, reason: str, limit: int | None = None) -> None:
        """체크된 계정마다 차례로 naver_draft.py를 실행한다. 계정마다 자기 저장소의 글을 limit개씩 쓴다.
        같은 저장소를 쓰는 계정끼리는 서로 다른 글을 나눠 쓴다 (한 글은 한 계정에만 쓴다).
        글이 모자라면 앞 순서 계정만 쓰고, 못 받은 계정이 다음 실행에 먼저 받는다."""
        def not_run():
            self.last_result = {"code": None, "finished_at": time.strftime("%H:%M:%S"), "stopped": False}

        accounts = self._accounts()
        if not accounts:
            self._log("글을 쓸 계정이 없어 실행하지 않습니다. 네이버작업 탭에서 계정을 체크하고 "
                      "블로그 아이디를 넣은 뒤 💾 설정 저장을 눌러 주세요.")
            return not_run()
        if not script_exists():
            self._log(f"실행 파일이 없어 실행하지 않습니다: {SCRIPT_PATH}")
            return not_run()

        per_account = max(1, int(limit)) if limit is not None else 1
        blog_of = dict(accounts)
        repo_of = {}
        groups = {}  # 저장소(소문자) → 그 저장소를 쓰는 계정 번호들
        for slot in blog_of:
            repo = source_repo_name(slot)
            if not repo:
                # 저장소 없이 실행하면 naver_draft.py가 다른 저장소의 글을 쓰므로 막는다
                self._log(f"{slot}번 계정은 글 가져올 저장소가 없어 쓰지 않습니다. "
                          "네이버작업 탭 ②에서 저장소 이름을 넣고 💾 설정 저장을 눌러 주세요.")
                continue
            repo_of[slot] = repo
            groups.setdefault(repo.lower(), []).append(slot)

        targets, waiting = [], []
        for slots in groups.values():
            available = self._keep_only_newest(per_account * len(slots), reason, repo_of[slots[0]])
            if available <= 0:
                continue
            order = order_from_turn(slots, load_account_turn())
            runs = min(len(order), -(-available // per_account))  # 올림 나눗셈
            targets += order[:runs]
            waiting += order[runs:]
            if len(order) > 1:
                # 못 받은 계정이 있으면 그 계정부터, 모두 받았으면 같은 순서로 다음에도 시작한다.
                # 계정이 3개라 저장소를 나눠 쓰는 묶음은 하나뿐이므로 순서 기록도 하나면 된다.
                save_account_turn(order[runs] if runs < len(order) else order[0])
        if not targets:
            return not_run()
        self._log("이번에 쓸 계정: " + ", ".join(f"{s}번({blog_of[s]} ← {repo_of[s]})" for s in targets)
                  + (" / 글이 모자라 다음에 먼저 쓸 계정: " + ", ".join(f"{s}번" for s in waiting)
                     if waiting else ""))

        # 깃허브 글을 읽을 때 같은 토큰을 쓰게 한다 (비공개 저장소도 읽고, 조회 횟수 제한도 넉넉해진다).
        # 토큰은 명령줄이 아니라 환경변수로만 넘기고 로그에 남기지 않는다.
        token = ""
        try:
            token = (self.get_github_token() if self.get_github_token else "") or ""
        except Exception:  # noqa: BLE001
            token = ""
        summary = None
        for slot in targets:
            with self._lock:
                if self._stop_requested:
                    break
            env = {"NAVER_MAX_POSTS": str(per_account), "NAVER_REPO": repo_of[slot]}
            if token.strip():
                env["NAVER_GITHUB_TOKEN"] = token.strip()
            env.update(account_env(slot, blog_of[slot]))
            self._run_process(
                JOB_DRAFT,
                build_command(),
                title=f"naver_draft.py 실행 시작 — {slot}번 계정 ({blog_of[slot]}) ({reason})",
                extra_env=env,
            )
            result = self.last_result or {}
            if summary is None or (summary.get("code") == 0 and result.get("code") != 0):
                summary = dict(result)  # 하나라도 실패하면 실패로 보인다
            summary["finished_at"] = result.get("finished_at", time.strftime("%H:%M:%S"))
            summary["stopped"] = bool(result.get("stopped"))
        if summary is not None:
            self.last_result = summary

    def _keep_only_newest(self, limit: int, reason: str, repo: str) -> int:
        """저장소(repo)의 오늘 깃허브 글 중 네이버에 안 쓴 글을 가장 최근 limit개만 남기고, 더 오래된 안 쓴 글은
        naver_draft.py의 처리 기록(state.json)에 '건너뜀'으로 적는다. naver_draft.py는 처리 기록에 있는
        글을 건너뛰므로, naver_draft.py를 고치지 않고도 최근 글만 쓰게 된다.
        반환: 이번에 쓸 글 수 (0이면 이 저장소의 글은 쓰지 않는다)."""
        limit = max(1, int(limit))
        try:
            if os.path.exists(LOCK_PATH) and time.time() - os.path.getmtime(LOCK_PATH) < 30 * 60:
                # 다른 곳(시작하기.bat 등)에서 naver_draft.py가 돌고 있다. 처리 기록을 건드리지 않는다.
                self._log("다른 곳에서 naver_draft.py가 실행 중이라 이번에는 쓰지 않습니다.")
                return 0
        except OSError:
            pass
        try:
            token = self.get_github_token() if self.get_github_token else ""
            today_folders = list_today_folders(repo, token or "")
        except Exception as e:  # noqa: BLE001 — 목록을 못 읽으면 오래된 글까지 다 쓸 수 있으므로 실행하지 않는다
            self._log(f"{repo} 글 목록을 읽지 못해 이번에는 이 저장소의 글을 쓰지 않습니다: {e}")
            return 0

        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                state = json.load(f)
            if not isinstance(state, dict):
                raise ValueError("형식이 다릅니다")
        except FileNotFoundError:
            state = {}
        except (OSError, ValueError) as e:
            self._log(f"처리 기록(state.json)을 읽지 못해 이번에는 네이버에 쓰지 않습니다: {e}")
            return 0
        processed = state.setdefault("processed", {})
        state.setdefault("test", [])

        unwritten = [name for name in today_folders if name not in processed]
        if not unwritten:
            self._log(f"{repo}: 오늘 글 {len(today_folders)}개 중 네이버에 안 쓴 글이 없어 쓰지 않습니다. ({reason})")
            return 0
        keep = unwritten[-limit:]
        older = unwritten[:-limit]
        self._log(f"{repo}: 오늘 글 {len(today_folders)}개 중 네이버에 안 쓴 글 {len(unwritten)}개 → "
                  f"가장 최근 {len(keep)}개만 씁니다: {[_title_from_folder(n) for n in keep]}")
        if older:
            now = datetime.now(KST).isoformat(timespec="seconds")
            for name in older:
                processed[name] = {
                    "title": _title_from_folder(name),
                    "status": SKIP_STATUS,
                    "checked_at": now,
                }
            tmp = STATE_PATH + ".newsbot.tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(state, f, ensure_ascii=False, indent=2)
                os.replace(tmp, STATE_PATH)
            except OSError as e:
                self._log(f"처리 기록(state.json)에 쓰지 못해 이번에는 네이버에 쓰지 않습니다: {e}")
                return 0
            self._log(f"더 오래된 안 쓴 글 {len(older)}개는 쓰지 않습니다 (처리 기록에 '건너뜀'으로 남김): "
                      f"{[_title_from_folder(n) for n in older]}")
        return len(keep)

    def _run_login(self, payload: str, slot: int = 1, blog_id: str = "") -> None:
        env = {"NAVER_CREDENTIALS_VIA_STDIN": "1"}
        env.update(account_env(slot, blog_id))
        self._run_process(
            JOB_LOGIN,
            build_command("--login"),
            title=f"{slot}번 계정 네이버 로그인 시작 (naver_draft.py --login)",
            stdin_text=payload,
            extra_env=env,
        )

    def _run_clean(self, target_args: list, action: str) -> None:
        """체크된 계정의 블로그마다 차례로 정리한다. 실패하거나 '1편만'에서 1편을 고치면 멈춘다."""
        accounts = self._accounts()
        if not accounts:
            self._log("정리할 계정이 없습니다. 네이버작업 탭 ②에서 계정을 체크하고 블로그 아이디를 넣은 뒤 💾 설정 저장을 눌러 주세요.")
            self._set_result(JOB_CLEAN, None)
            return
        args = [*target_args, "--clean-mode", "check" if action == CLEAN_CHECK else "apply"]
        if action == CLEAN_ONE:
            args += ["--clean-limit", "1"]
        before = cleaned_count()
        for slot, blog_id in accounts:
            with self._lock:
                if self._stop_requested:
                    return
            self._run_process(
                JOB_CLEAN,
                build_command(*args),
                title=f"경험 문장 정리 ({CLEAN_NAMES[action]}) — {slot}번 계정 ({blog_id})",
                extra_env=account_env(slot, blog_id),
            )
            if action != CLEAN_CHECK and (self.last_clean_result or {}).get("code") != 0:
                return
            if action == CLEAN_ONE and cleaned_count() > before:
                return

    def _run_process(self, job, cmd, title, stdin_text=None, extra_env=None) -> None:
        if not script_exists():
            self._log(f"실행 파일이 없어 실행하지 않습니다: {SCRIPT_PATH}")
            self._set_result(job, None)
            return
        if cmd is None:
            self._log("python을 찾지 못해 실행하지 않습니다. Python 설치와 PATH 등록을 확인하세요.")
            self._set_result(job, None)
            return

        self.started_at = time.strftime("%H:%M:%S")
        self._log(f"===== {title} =====")
        self._log(f"명령: {subprocess.list2cmdline(cmd)}")
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=NAVER_DIR,
                stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=_child_env(extra_env),
                creationflags=CREATE_NO_WINDOW,
            )
        except OSError as e:
            self._log(f"실행하지 못했습니다: {e}")
            self._set_result(job, None)
            return

        with self._lock:
            self._proc = proc
            stop_now = self._stop_requested
        if stop_now:  # 프로세스를 띄우는 사이에 중지를 눌렀다
            _terminate(proc)

        if stdin_text is not None:
            # 표준입력은 닫지 않는다: 나중에 "로그인 완료"(엔터)를 보내야 한다.
            try:
                proc.stdin.write(stdin_text)
                proc.stdin.flush()
            except (OSError, ValueError):
                self._log("로그인 정보 전달에 실패했습니다.")  # 내용은 남기지 않는다
            stdin_text = None
            self._stream_with_prompts(proc)
        else:
            for line in proc.stdout:
                self._log(line.rstrip("\r\n"))
        code = proc.wait()

        with self._lock:
            self._proc = None
            stopped = self._stop_requested
        if proc.stdin is not None:
            try:
                proc.stdin.close()
            except (OSError, ValueError):
                pass
        if stopped and job in (JOB_DRAFT, JOB_CLEAN):
            _remove_lock_left_by(proc.pid)
        self._set_result(job, code, stopped)

    def _stream_with_prompts(self, proc) -> None:
        """로그인 모드 출력 읽기. "로그인 완료 후 엔터: " 같은 입력 안내는 줄바꿈 없이 나오므로,
        한 글자씩 읽어 안내가 나오면 바로 보여 준다."""
        buf = ""
        while True:
            ch = proc.stdout.read(1)
            if not ch:
                break
            if ch == "\n":
                self._log(buf.rstrip("\r"))
                buf = ""
                continue
            buf += ch
            if buf.endswith("엔터: "):
                self._log(f"{buf.strip()}  ← 크롬에서 로그인을 마친 뒤 [로그인 완료]를 누르세요.")
                buf = ""
        if buf.strip():
            self._log(buf.rstrip("\r"))

    def _set_result(self, job, code, stopped: bool = False) -> None:
        result = {
            "code": code,
            "finished_at": time.strftime("%H:%M:%S"),
            "stopped": stopped,
        }
        if job == JOB_LOGIN:
            self.last_login_result = result
            name = "네이버 로그인"
        elif job == JOB_CLEAN:
            self.last_clean_result = result
            name = "경험 문장 정리"
        else:
            self.last_result = result
            name = "naver_draft.py"
        if code is None:
            return  # 실행하지 못한 이유는 이미 로그에 남겼다
        if stopped:
            self._log(f"===== {name} 중지됨 (종료 코드 {code}) =====")
        elif code == 0:
            self._log(f"===== {name} 끝 (종료 코드 0, 정상 종료) =====")
        else:
            self._log(f"===== {name} 끝 (종료 코드 {code}, 실패: 위 출력에서 원인을 확인하세요) =====")
