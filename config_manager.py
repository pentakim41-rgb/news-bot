# -*- coding: utf-8 -*-
"""
config_manager.py
------------------
설정값(config.json)을 저장/불러오는 모듈.
API 키는 base64로 가볍게 인코딩해서 저장하고(완전한 암호화는 아님),
화면에 보여줄 때는 뒤 4자리만 노출하고 나머지는 '*' 처리한다.
"""

import json
import os
import re
import sys
import base64

if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

# 예전 버전에서 쓰던 이미지 모델명 -> 지금 드롭다운에 있는 값으로 자동 변환.
# "자동 (무료 우선)"은 다른 모델로 넘어가지 않도록 HF FLUX 단일 모델로 고정한다.
LEGACY_IMAGE_MODELS = {
    "자동 (무료 우선)": "Hugging Face (FLUX Schnell, 자동 제공자)",
    "Pollinations (무료, Flux)": "Hugging Face (FLUX Schnell, 자동 제공자)",
    "Pollinations (무료, Z-Image)": "Pollinations (크레딧, Z-Image)",
    "Pollinations (무료, Klein)": "Pollinations (크레딧, Klein)",
    "Hugging Face (무료, SDXL)": "Hugging Face (SDXL, 자동 제공자)",
    "Hugging Face (무료, FLUX Schnell)": "Hugging Face (FLUX Schnell, 자동 제공자)",
    "Imagen 4 Fast Generate": "Gemini 2.5 Flash Image",
    "Imagen 4 Generate": "Gemini 2.5 Flash Image",
    "Imagen 4 Ultra Generate": "Gemini 2.5 Flash Image",
}

LEGACY_TEXT_MODELS = {
    "Gemini 3 Flash": "Gemini 3 Flash preview",
    # Gemini 2.5 계열은 신규 사용자에게 제공 중단(404) → 구글 권장 모델로
    "Gemini 2.5 Flash Lite": "Gemini 3.8 Flash",
    "Gemini 2.5 Flash": "Gemini 3.8 Flash",
}

DEFAULT_CONFIG = {
    "text_ai_api_key": "",
    "text_ai_model": "Gemini 3.8 Flash",
    "image_ai_api_key": "",
    "image_ai_model": "Hugging Face (FLUX Schnell, 자동 제공자)",
    "blog_style": "정보성",
    "exposure_strategy": "홈판",
    "design_style": "미니멀 클린형",
    "image_style": "실사",
    # 크롤링 소스: "네이트온"(네이트 뉴스 카테고리) / "구글"(구글 트렌드 실시간 인기) /
    #             "직접입력"(크롤링 없이 manual_article_text를 원본 글로 사용)
    "news_source": "네이트온",
    "news_category": "경제",
    "google_trend_menu": "구글 트랜드",
    "google_trend_hours": 4,
    "google_trend_show_browser": False,
    "manual_article_text": "",
    # 브랜드커넥트 링크 (1줄 1개, 최대 50개) / 그중 글에 삽입할 체크된 링크 (최대 3개)
    "brand_connect_links": [],
    "brand_connect_checked": [],
    # { "https://naver.me/xxx": {"image": "...", "title": "..."} }
    "brand_connect_previews": {},
    "schedule_hour": 1,
    "schedule_minute": 0,
    "api_call_delay_sec": 8,
    "max_articles_per_cycle": 3,
    # 로그인 DB (관리자 GitHub). 공개 저장소라 위치는 비밀이 아니며, 읽기(로그인)는 토큰 없이 된다.
    # 토큰은 관리자 기능(계정 추가·삭제·비밀번호 변경)에만 필요하다.
    "github_login_owner": "pentakim41-rgb",
    "github_login_repo": "navermake",
    "github_login_token": "",
    # HTML·이미지 업로드 (각 사용자 본인 GitHub)
    "github_upload_owner": "",
    "github_upload_token": "",
    "github_upload_repo1": "",
    "github_upload_repo2": "",
    "github_upload_repo3": "",
    # 이 프로그램(news-bot) 소스를 푸시할 저장소 / 릴리스를 올리고 새 버전을 확인할 저장소 ("아이디/저장소").
    # 비어 있으면 이 기본값을 쓴다 (get_program_repo)
    "program_push_repo": "pentakim41-rgb/news-bot",
    "program_release_repo": "pentakim41-rgb/news-bot",
    # 예전 설정: 깃허브 업로드 성공 후 네이버작업 자동 실행. 이제 쓰지 않고, 예전 config를 읽을 때만 본다.
    "naver_auto_run_after_upload": True,
    # 네이버작업 탭 '네이버에 글 쓰는 방법': interval(확인 간격) / manual(수동).
    # 예전 값 chain(업로드 후 진행)은 interval로 읽는다. 비어 있으면 예전 설정으로 정한다.
    "naver_write_mode": "",
    # '깃허브 확인후 블로그에 글쓰기 간격'(분, 10~60). 0이면 아직 고른 적 없음(기본 30분)
    "naver_source_check_minutes": 0,
    # 네이버작업 탭 '한번 실행시 글쓰는 수' (1~20). 설정 탭의 max_articles_per_cycle과 따로 쓴다.
    "naver_max_articles_per_run": 1,
    # 네이버작업 탭 계정 1·2·3번 체크 (체크한 계정의 블로그에만 글을 쓴다). 블로그 아이디는
    # naver-draft-automation/config.json의 blogId / blogId_2 / blogId_3에 있다.
    "naver_accounts_enabled": [True, False, False],
    # 블로그글 수정 탭 '경험 문장 정리': 적용 여부, 고칠 글 (기간·목록 파일 체크, 둘 다면 합침),
    # 기간 (YYYY-MM-DD), 목록 파일 경로, 실행 방식 (check / one / all)
    "blog_edit_experience_enabled": False,
    "blog_edit_experience_use_period": True,
    "blog_edit_experience_use_list": False,
    "blog_edit_experience_from": "",
    "blog_edit_experience_to": "",
    "blog_edit_experience_list": "",
    "blog_edit_experience_action": "check",
    # 깃허브 저장소 용량 알림을 어디까지 띄웠는지 {"아이디/저장소": 800 또는 900} (repo_size_monitor)
    "github_size_alerts": {},
    # 깃허브 저장소 용량을 마지막으로 확인한 시각(유닉스 초). 3일에 한 번 확인한다
    "github_size_checked_at": 0,
    # 네이버작업 탭 바탕색 ("#rrggbb"). 비어 있으면 다른 탭과 같은 기본색
    "naver_tab_bg_color": "",
    # 업로드된 글 탭 '외부에서 수정한 리스트'에서 [선택 삭제]로 목록에서 지운 글 ("아이디/저장소/글 이름")
    "external_list_hidden": [],
    # 설정 탭 '컴퓨터 자동종료': 마지막에 고른 남은 시간, 예약된 종료 시각(유닉스 초, 0이면 예약 없음)
    "auto_shutdown_hours": 1,
    "auto_shutdown_minutes": 0,
    "auto_shutdown_at": 0,
}

_GITHUB_TOKEN_KEYS = ("github_login_token", "github_upload_token")


def _migrate_github_config(raw: dict, cfg: dict) -> None:
    """예전 github_owner/repo1/token 필드를 login/upload 설정으로 이전."""
    login_owner = raw.get("github_login_owner") or raw.get("github_owner", "")
    login_repo = raw.get("github_login_repo") or raw.get("github_repo1", "")
    login_token = _decode(raw.get("github_login_token", "")) or raw.get("github_login_token", "")
    if not login_token:
        login_token = raw.get("github_token", "")

    cfg["github_login_owner"] = login_owner or DEFAULT_CONFIG["github_login_owner"]
    cfg["github_login_repo"] = login_repo or DEFAULT_CONFIG["github_login_repo"]
    cfg["github_login_token"] = login_token

    upload_owner = raw.get("github_upload_owner", "")
    upload_token = _decode(raw.get("github_upload_token", "")) or raw.get("github_upload_token", "")
    upload_repo1 = raw.get("github_upload_repo1", "")
    upload_repo2 = raw.get("github_upload_repo2", "")
    upload_repo3 = raw.get("github_upload_repo3", "")

    # 예전 설정: repo1=로그인 DB, repo2/3=업로드였을 수 있음 → repo1은 업로드에 넣지 않음
    if not upload_owner and (raw.get("github_repo2") or raw.get("github_repo3")):
        upload_owner = raw.get("github_owner", "")
        upload_token = raw.get("github_token", "")
        upload_repo1 = raw.get("github_repo2", "")
        upload_repo2 = raw.get("github_repo3", "")
        upload_repo3 = ""

    cfg["github_upload_owner"] = upload_owner
    cfg["github_upload_token"] = upload_token
    cfg["github_upload_repo1"] = upload_repo1
    cfg["github_upload_repo2"] = upload_repo2
    cfg["github_upload_repo3"] = upload_repo3


def get_github_login_config() -> dict:
    """로그인 DB용 GitHub 설정 (관리자 저장소)."""
    cfg = load_config()
    return {
        "owner": cfg.get("github_login_owner", ""),
        "repo": cfg.get("github_login_repo", ""),
        "token": cfg.get("github_login_token", ""),
    }


def get_github_upload_config() -> dict:
    """HTML·이미지 업로드용 GitHub 설정 (사용자 본인 저장소)."""
    cfg = load_config()
    repos = [
        r for r in [
            cfg.get("github_upload_repo1", ""),
            cfg.get("github_upload_repo2", ""),
            cfg.get("github_upload_repo3", ""),
        ] if r
    ]
    return {
        "owner": cfg.get("github_upload_owner", ""),
        "token": cfg.get("github_upload_token", ""),
        "repos": repos,
    }


def parse_repo(text: str) -> str:
    """"아이디/저장소" 또는 깃허브 주소를 "아이디/저장소"로 바꾼다. 형식이 틀리면 ""."""
    text = re.sub(r"^(?:https?://)?(?:www\.)?github\.com/", "", (text or "").strip(), flags=re.IGNORECASE)
    text = re.sub(r"\.git$", "", text.rstrip("/"))
    m = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9._-]{1,100})", text)
    return text if m and m.group(2) not in (".", "..") else ""


def get_program_repo(kind: str) -> str:
    """이 프로그램의 저장소 "아이디/저장소". kind: "push"(소스 푸시) / "release"(릴리스·업데이트 확인)."""
    key = f"program_{kind}_repo"
    return parse_repo(str(load_config().get(key) or "")) or DEFAULT_CONFIG[key]


def _encode(raw: str) -> str:
    if not raw:
        return ""
    return base64.b64encode(raw.encode("utf-8")).decode("utf-8")


def _decode(enc: str) -> str:
    if not enc:
        return ""
    try:
        return base64.b64decode(enc.encode("utf-8")).decode("utf-8")
    except Exception:
        return ""


def load_config() -> dict:
    """config.json을 읽어서 dict로 반환. 없으면 기본값 생성."""
    if not os.path.exists(CONFIG_PATH):
        save_config(DEFAULT_CONFIG)
        return dict(DEFAULT_CONFIG)

    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        raw = json.load(f)

    cfg = dict(DEFAULT_CONFIG)
    cfg.update(raw)
    cfg["text_ai_api_key"] = _decode(raw.get("text_ai_api_key", ""))
    cfg["image_ai_api_key"] = _decode(raw.get("image_ai_api_key", ""))
    for key in _GITHUB_TOKEN_KEYS:
        decoded = _decode(raw.get(key, ""))
        cfg[key] = decoded if decoded else raw.get(key, "")
    _migrate_github_config(raw, cfg)
    cfg["text_ai_model"] = LEGACY_TEXT_MODELS.get(
        cfg.get("text_ai_model", ""),
        cfg.get("text_ai_model", DEFAULT_CONFIG["text_ai_model"]),
    )
    cfg["image_ai_model"] = LEGACY_IMAGE_MODELS.get(
        cfg.get("image_ai_model", ""),
        cfg.get("image_ai_model", DEFAULT_CONFIG["image_ai_model"]),
    )
    return cfg


def save_config(cfg: dict) -> None:
    """dict를 config.json에 저장. API 키는 base64로 인코딩해서 저장."""
    to_save = dict(cfg)
    to_save["text_ai_api_key"] = _encode(cfg.get("text_ai_api_key", ""))
    to_save["image_ai_api_key"] = _encode(cfg.get("image_ai_api_key", ""))
    for key in _GITHUB_TOKEN_KEYS:
        to_save[key] = _encode(cfg.get(key, ""))
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(to_save, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------- 내 설정 내보내기 / 불러오기
# 새 버전 zip을 받으면 config.json이 빈 배포용으로 바뀐다. 사용자가 자기 설정을 파일 하나로
# 내보내 두었다가 새 버전에서 불러오면 다시 입력하지 않아도 된다.
USER_SETTINGS_FORMAT = "news-bot-user-settings"
USER_SETTINGS_FILENAME = "news-bot_내설정.json"

# 내보내지 않는(불러와도 무시하는) 키.
# - 로그인 DB(github_login_*)는 관리자가 배포판 config에 넣어 주는 값이라 새 배포판 값을 그대로 쓴다
#   (예전 토큰이 폐기됐을 수 있다).
# - 프로그램 푸시·릴리스 저장소(program_*)는 소스로 실행할 때만 내보내고 불러온다. 배포용 exe에서는
#   새 배포판 값을 쓴다 (예전 파일이 업데이트 확인 저장소를 옛 저장소로 되돌리지 않게).
# - 프로그램 로그인 저장값, 예약된 자동종료 시각은 설정 파일에 담지 않는다.
USER_SETTINGS_EXCLUDED_KEYS = {
    "github_login_owner", "github_login_repo", "github_login_token",
    "saved_id", "saved_pw",
    "auto_shutdown_at",
}
if getattr(sys, "frozen", False):
    USER_SETTINGS_EXCLUDED_KEYS |= {"program_push_repo", "program_release_repo"}
# 파일에 평문으로 남지 않도록 config.json과 같은 방식(base64)으로 적는 키
_SECRET_KEYS = ("text_ai_api_key", "image_ai_api_key") + _GITHUB_TOKEN_KEYS


def _user_setting_keys() -> set:
    return (set(DEFAULT_CONFIG) | {"window_geometry"}) - USER_SETTINGS_EXCLUDED_KEYS


def export_user_settings(path: str, naver_config: dict | None = None, app_version: str = "",
                         naver_processed: dict | None = None, naver_account_ids: dict | None = None) -> list:
    """지금 설정을 파일 하나로 저장한다. naver_config는 naver-draft-automation/config.json 내용,
    naver_processed는 오늘 네이버에 쓴 글 기록(state.json의 processed 중 오늘 것),
    naver_account_ids는 계정별 네이버 아이디 {"1": 아이디, ...} (비밀번호는 담지 않는다).
    반환: 저장한 프로그램 설정 키 목록"""
    cfg = load_config()
    keys = sorted(k for k in _user_setting_keys() if k in cfg)
    settings = {k: cfg[k] for k in keys}
    for key in _SECRET_KEYS:
        if key in settings:
            settings[key] = _encode(settings.get(key, ""))
    data = {
        "format": USER_SETTINGS_FORMAT,
        "version": 1,
        "app_version": app_version,
        "settings": settings,
        "naver_config": dict(naver_config or {}),
        "naver_processed": dict(naver_processed or {}),
        "naver_account_ids": dict(naver_account_ids or {}),
    }
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return keys


def read_user_settings_file(path: str) -> tuple[dict, dict, dict, dict]:
    """내보낸 설정 파일을 읽는다. 반환: (프로그램 설정, 네이버작업 설정, 네이버에 쓴 글 기록, 계정별 네이버 아이디).
    프로그램 설정은 비밀값이 풀린 상태이고, 불러올 수 있는 키만 남긴다.
    형식이 맞지 않으면 ValueError."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or data.get("format") != USER_SETTINGS_FORMAT:
        raise ValueError("news-bot에서 내보낸 설정 파일이 아닙니다.")
    raw = data.get("settings")
    naver = data.get("naver_config") or {}
    processed = data.get("naver_processed") or {}  # 예전 파일에는 없다
    account_ids = data.get("naver_account_ids") or {}  # 예전 파일에는 없다
    if not all(isinstance(d, dict) for d in (raw, naver, processed, account_ids)):
        raise ValueError("설정 파일 내용이 올바르지 않습니다.")
    allowed = _user_setting_keys()
    settings = {k: v for k, v in raw.items() if k in allowed}
    for key in _SECRET_KEYS:
        if key in settings:
            settings[key] = _decode(settings.get(key, "")) if settings.get(key) else ""
    return settings, naver, processed, account_ids


def apply_user_settings(settings: dict) -> None:
    """read_user_settings_file로 읽은 프로그램 설정을 config.json에 덮어쓴다.
    로그인 DB 등 제외 키는 지금 config.json 값을 그대로 둔다."""
    cfg = load_config()
    allowed = _user_setting_keys()
    cfg.update({k: v for k, v in settings.items() if k in allowed})
    save_config(cfg)


def mask_key(raw: str) -> str:
    """API 키를 마스킹 처리: 끝 4자리만 노출, 나머지는 * 처리."""
    if not raw:
        return "(설정되지 않음)"
    if len(raw) <= 4:
        return "*" * len(raw)
    return "*" * (len(raw) - 4) + raw[-4:]