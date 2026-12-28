# -*- coding: utf-8 -*-
"""
gui.py
-------
좌측: 설정 패널 (설정 / API설정 / 깃허브 / 업로드된 글 / 네이버작업 탭)
우측: 실시간 로그 패널
두 패널을 동시에 볼 수 있도록 좌우로 배치한다.
"""

import json
import os
from datetime import datetime, timedelta
import queue
import re
import sys
import threading
import time
import webbrowser
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox, filedialog, colorchooser

import auto_shutdown
import config_manager
import html_builder
import message_board
import naver_runner
import repo_size_monitor
import updater
from scheduler import NewsScheduler
from github_uploader import load_upload_log, save_upload_log
from tkinter import messagebox
from login_window import AdminLoginDialog
from auth_manager import GitHubDB, get_github_auth_config
from input_windows import (
    ManualArticleDialog,
    BrandConnectDialog,
    MAX_BRAND_LINKS,
    MAX_BRAND_CHECKED,
)


GITHUB_UPLOAD_LOG_PATH = "github_uploaded_log.json"  # 업로드 완료된 html 경로를 기록해두는 파일
MESSAGE_BOARD_APP_NAME = "네이버블로그AI자동글쓰기"  # 메세지 게시판에 '어느 프로그램에서 온 글인지' 표시되는 이름

# 깃허브 탭 '③ 프로그램 저장소'(푸시·릴리스)를 보일지. 배포용 exe에서는 숨긴다.
SHOW_PROGRAM_REPOS = not getattr(sys, "frozen", False)
# 블로그글 수정 탭을 쓸 수 있는지. False면 탭 이름은 흐리게 보이고 눌러도 열리지 않는다.
BLOG_EDIT_TAB_ENABLED = False

HOURS = [str(h) for h in range(0, 24)]          # 0~23시 (24시간제)
MINUTES = ["00", "10", "20", "30", "40", "50"]  # 10분 단위

# Gemini 2.5 계열은 신규 사용자에게 제공 중단(404)되어 목록에서 뺐다.
TEXT_MODELS = ["Gemini 3.8 Flash", "Gemini 3.5 Flash Lite", "Gemini 3.1 Flash Lite",
               "Gemini 3 Flash preview"]
IMAGE_MODELS = [
    "Hugging Face (FLUX Schnell, 자동 제공자)",
    "Hugging Face (SDXL, 자동 제공자)",
    "ChatGPT (GPT Image 2)",
    "ChatGPT (GPT Image 1.5)",
    "ChatGPT (GPT Image 1)",
    "ChatGPT (GPT Image 1 Mini)",
    "Kling (Text-to-Image)",
    "HeyGen (Prompt-to-Avatar)",
    "Pollinations (크레딧, Z-Image)",
    "Pollinations (크레딧, Klein)",
    "Pollinations (API 키)",
    "Gemini 3.1 Flash Image",
    "Gemini 2.5 Flash Image",
]
NEWS_CATEGORIES = ["경제", "사회", "스포츠", "연예"]
NEWS_SOURCES = ["네이트온", "구글", "직접입력"]
GOOGLE_TREND_MENUS = ["구글 트랜드"]
DESIGN_STYLES = [
    ("미니멀 클린형", "세리프 제목, 도입 리드 단락, 얇은 구분선"),
    ("매거진/카드형", "번호 소제목, 좌측 강조 단락, 굵은 테두리 프레임"),
    ("다크모드 프리미엄형", "골드 장식선, 인용형 도입문, ◆ 프리미엄 헤더"),
]
EXPOSURE_STRATEGIES = [
    ("SEO", "검색 노출 — 키워드·구조·스니펫(직접답변) 최적화"),
    ("홈판", "홈피드 노출 — 후킹·체류·완독률·클릭 유도 최적화"),
    ("GEO", "AI 인용 — ChatGPT·Perplexity 등 생성형 AI 인용 최적화"),
]

# 네이버작업 탭 계정 저장소의 주제를 고르지 않았을 때 드롭박스에 보이는 글자 (저장값은 "")
NAVER_NO_TOPIC = "주제 선택"
# 드롭박스에 보이는 "1. 여행 (Travel)" → 저장하는 주제 이름 "여행" (순서가 바뀌어도 저장값은 그대로 맞는다)
NAVER_TOPIC_LABELS = {f"{i}. {name} ({english})": name
                      for i, (name, english) in enumerate(naver_runner.REPO_TOPICS.items(), 1)}

# 네이버작업 탭 '깃허브 확인후 블로그에 글쓰기 간격'(분)
NAVER_CHECK_MINUTES = [10, 20, 30, 40, 50, 60]
NAVER_CHECK_DEFAULT = 30
NAVER_DESC_WRAP = 310  # 네이버작업 탭 ③ 설명 글 줄바꿈 폭(px)
NAVER_MAX_ARTICLES_LIMIT = 20  # 네이버작업 탭 '한번 실행시 글쓰는 수'의 최댓값
NAVER_FIXED_ARTICLES = 1  # 네이버작업 탭 '한번 실행시 글쓰는 수'를 이 값으로 고정한다 (칸은 비활성화)
# 네이버작업 탭 '탭 바탕색'에서 고를 수 있는 색 (이름, 색 코드). 색 코드 ""는 다른 탭과 같은 기본색.
NAVER_BG_PRESETS = [
    ("기본 (다른 탭과 같음)", ""),
    ("연한 초록", "#e8f5e9"),
    ("연한 파랑", "#e3f2fd"),
    ("연한 노랑", "#fff8e1"),
    ("연한 분홍", "#fce4ec"),
    ("연한 보라", "#f3e5f5"),
    ("연한 회색", "#eceff1"),
]
NAVER_BG_CUSTOM = "직접 고른 색"
# 바탕색을 바꿀 ttk 위젯 종류. 이 탭의 위젯에만 "Naver." 스타일을 붙여 다른 탭은 그대로 둔다.
NAVER_BG_WIDGET_CLASSES = ("TFrame", "TLabel", "TLabelframe", "TRadiobutton", "TCheckbutton")

# 네이버작업 탭 '네이버에 글 쓰는 방법' (둘 중 하나만).
# 네이버작업은 다른 탭과 따로 움직이는 프로그램이라, 예전의 '깃허브 업로드 성공 후 네이버작업까지 진행'
# (설정 탭 실행에 이어서 쓰기, 저장값 "chain")은 없앴다. 저장값이 "chain"이면 간격 확인으로 읽는다.
NAVER_MODE_INTERVAL = "interval"  # 깃허브 확인후 블로그에 글쓰기 간격
NAVER_MODE_MANUAL = "manual"      # 수동으로 깃허브글 네이버에 글쓰기
NAVER_MODES = (NAVER_MODE_INTERVAL, NAVER_MODE_MANUAL)
NAVER_MODE_NAMES = {
    NAVER_MODE_INTERVAL: "깃허브 확인후 블로그에 글쓰기 간격",
    NAVER_MODE_MANUAL: "수동으로 깃허브글 네이버에 글쓰기",
}


def resolve_naver_write_mode(cfg: dict) -> str:
    """저장된 '네이버에 글 쓰는 방법'. 예전 설정(체크박스 + 확인 간격)만 있으면 그것으로 정한다."""
    mode = cfg.get("naver_write_mode", "")
    if mode in NAVER_MODES:
        return mode
    if (not mode and cfg.get("naver_source_check_minutes", 0) not in NAVER_CHECK_MINUTES
            and not cfg.get("naver_auto_run_after_upload", True)):
        return NAVER_MODE_MANUAL  # 예전에 자동 실행을 꺼 두었던 설정
    return NAVER_MODE_INTERVAL

# 설정 탭 '컴퓨터 자동종료'에서 고를 수 있는 최대 시간
AUTO_SHUTDOWN_MAX_HOURS = 72

# 네이버작업 탭 '예약저장'에서 고를 수 있는 시간(분). 네이버 예약 시각은 10분 단위다.
NAVER_RESERVE_MINUTES = [10, 20, 30]

# 화면 드롭다운 목록에 더 이상 존재하지 않는 예전(레거시) 모델명 -> 새 모델명 매핑.
# "자동 (무료 우선)"은 다른 모델로 넘기지 않도록 HF FLUX로 고정한다.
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


class MainApp(tk.Tk):
    def __init__(self, login_user: str = ""):
        super().__init__()
        self.title(updater.APP_NAME)
        self.login_user = login_user  # 메세지 게시판 글쓰기 이름 칸에 미리 넣을 로그인 아이디

        self.config_data = config_manager.load_config()
        self.log_queue = queue.Queue()

        # 네이버작업 탭 전용 로그 (오른쪽 로그 칸은 네이버작업 탭을 열었을 때 이 로그를 보여 준다)
        self.naver_log_queue = queue.Queue()

        # 네이버작업: naver_draft.py 실행기. 네이버작업 탭의 버튼과 타이머로만 움직인다.
        self.naver_runner = naver_runner.NaverDraftRunner(
            log=self._naver_log_from_thread,
            # 오늘 깃허브 글 목록을 읽을 때 업로드 토큰을 쓴다 (없으면 토큰 없이 읽는다)
            get_github_token=lambda: config_manager.get_github_upload_config().get("token", ""),
            # 글을 쓸 계정: 💾 설정 저장으로 저장한 체크와 블로그 아이디만 쓴다 (화면 값은 보지 않는다)
            get_accounts=lambda: naver_runner.configured_accounts(
                config_manager.load_config().get("naver_accounts_enabled")),
        )
        # 지금 적용 중인 '네이버에 글 쓰는 방법'과 확인 간격(분). 화면에서 바꿔도 💾 설정 저장을 눌러야 바뀐다.
        self.naver_write_mode = resolve_naver_write_mode(self.config_data)
        saved_minutes = self.config_data.get("naver_source_check_minutes", 0)
        self.naver_check_minutes = saved_minutes if saved_minutes in NAVER_CHECK_MINUTES else NAVER_CHECK_DEFAULT
        # 네이버작업 탭 '한번 실행시 글쓰는 수' (적용 중인 값. 설정 탭의 같은 이름 칸과 따로 쓴다)
        self.naver_max_articles = self._saved_naver_max_articles()
        # 네이버작업 탭 ▶ 실행으로 켜지고 ■ 실행 중지로 꺼진다. 프로그램을 켜면 항상 꺼진 상태다.
        # 꺼져 있으면 저장소 간격 확인을 하지 않는다. 다른 탭의 버튼은 네이버작업을 켜거나 끄지 않는다.
        self.naver_active = False
        # 깃허브 확인을 요청한 뒤 그 글쓰기가 끝나기를 기다리는 중이면 True.
        # 글쓰기 간격은 마지막 글쓰기가 끝난 때부터 센다 (_poll_naver_status가 끝난 것을 보고 타이머를 건다).
        self._naver_wait_run_end = False

        # 저장된 창 크기가 있으면 그 크기로, 없으면 기본값으로 시작
        # (화면보다 크면 화면 안에 들어오게 줄인다. 배율 125%·150% PC에서 아래 버튼이 잘리는 문제)
        saved_geometry = self.config_data.get("window_geometry", "1200x900")
        self.geometry(self._fit_geometry_to_screen(saved_geometry))
        self.minsize(900, 600)

        self._build_layout()
        self._load_values_into_widgets()
        self.after_idle(self._apply_pane_ratio)

        self.scheduler = NewsScheduler(
            get_config_func=self._get_current_config,
            log=self._log_from_thread,
            on_github_uploaded=self._on_github_uploaded,
        )

        self.after(200, self._poll_log_queue)
        self.after(500, self._poll_naver_status)
        self.after(0, self._poll_shutdown_status)
        # 깃허브 저장소 용량 확인: 3일에 한 번 (켤 때와 업로드 성공 때, 마지막 확인에서 3일이 지났으면)
        self._repo_size_checking = False
        self.after(15000, self._check_repo_sizes)

        # 창을 닫을 때 현재 크기를 저장
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _fit_geometry_to_screen(self, geometry: str) -> str:
        """'가로x세로+X+Y' 창 크기가 화면보다 크거나 창이 화면 밖에 있으면 화면 안으로 맞춘다.
        글씨·버튼 크기는 바뀌지 않고 창 크기와 위치만 바뀐다."""
        m = re.match(r"^\s*(\d+)x(\d+)(?:\+(-?\d+)\+(-?\d+))?\s*$", str(geometry))
        w, h = (int(m.group(1)), int(m.group(2))) if m else (1200, 900)

        # 작업 표시줄(약 48)과 창 제목 줄(약 31)이 들어갈 자리를 뺀다
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        max_w = max(screen_w - 20, 600)
        max_h = max(screen_h - 90, 400)
        w, h = min(w, max_w), min(h, max_h)

        if m and m.group(3) is not None:
            x, y = int(m.group(3)), int(m.group(4))
        else:
            x, y = (screen_w - w) // 2, (max_h - h) // 2
        # 가로는 보조 모니터까지 포함한 전체 화면 안, 세로는 주 모니터 높이 안으로
        vx, vw = self.winfo_vrootx(), self.winfo_vrootwidth()
        x = min(max(x, vx), max(vx + vw - w, vx))
        y = min(max(y, 0), max(max_h - h, 0))
        return f"{w}x{h}+{x}+{y}"

    def _on_close(self):
        """창을 닫을 때 현재 크기를 config에 저장해서 다음 실행 때 복원."""
        if self.naver_runner.is_running():
            if not messagebox.askyesno(
                "네이버작업 실행 중",
                "네이버작업(naver_draft.py 실행 또는 네이버 로그인)이 실행 중입니다.\n"
                "창을 닫으면 네이버작업도 함께 중지됩니다. 닫을까요?",
            ):
                return
            self.naver_runner.stop()
        cfg = config_manager.load_config()
        cfg["window_geometry"] = self.geometry()
        config_manager.save_config(cfg)
        self.destroy()

    def _apply_pane_ratio(self):
        """설정 탭 영역 : 로그 영역 = 1 : 2 비율로 분할."""
        self.update_idletasks()
        total = self.paned_container.winfo_width()
        if total > 1:
            self.paned_container.sashpos(0, max(self.paned_container.pane(0)["minsize"], total // 3))

    # ---------------------------------------------------------- 레이아웃
    def _build_layout(self):
        self.paned_container = tk.PanedWindow(self, orient=tk.HORIZONTAL, sashrelief=tk.RAISED)
        self.paned_container.pack(fill=tk.BOTH, expand=True)

        settings_frame = ttk.Frame(self.paned_container, padding=12)
        log_frame = ttk.Frame(self.paned_container, padding=12)
        self.paned_container.add(settings_frame, minsize=280)
        self.paned_container.add(log_frame, minsize=400)

        settings_notebook = ttk.Notebook(settings_frame)
        settings_notebook.pack(fill="both", expand=True)

        settings_tab = ttk.Frame(settings_notebook)
        api_tab = ttk.Frame(settings_notebook)
        github_tab = ttk.Frame(settings_notebook)
        uploaded_tab = ttk.Frame(settings_notebook)
        naver_tab = ttk.Frame(settings_notebook)
        blog_edit_tab = ttk.Frame(settings_notebook)
        settings_notebook.add(settings_tab, text="⚙ 설정")
        settings_notebook.add(api_tab, text="🔑 API설정")
        settings_notebook.add(github_tab, text="🐙 깃허브")
        settings_notebook.add(uploaded_tab, text="📋 업로드된 글")
        settings_notebook.add(naver_tab, text="네이버작업")
        settings_notebook.add(blog_edit_tab, text="블로그글 수정",
                              state="normal" if BLOG_EDIT_TAB_ENABLED else "disabled")
        settings_notebook.select(settings_tab)
        self.settings_notebook = settings_notebook
        self.naver_tab_frame = naver_tab
        self.blog_edit_tab_frame = blog_edit_tab

        # 탭 줄 맨 오른쪽 끝에 [메세지] 버튼 (누르면 웹 게시판이 브라우저로 열림)
        message_board.add_to_notebook(
            settings_notebook,
            app=MESSAGE_BOARD_APP_NAME,
            user=lambda: self.login_user,
        )

        self._build_settings_panel(settings_tab)
        self._build_api_panel(api_tab)
        self._build_github_panel(github_tab)
        self._build_uploaded_list_panel(uploaded_tab)
        self._build_naver_panel(naver_tab)
        self._build_blog_edit_panel(blog_edit_tab)
        self._build_log_panel(log_frame)

    def _build_scrollable_panel(self, parent):
        """스크롤 가능한 내부 프레임을 만들어 (canvas, scroll_frame) 튜플로 반환."""
        canvas = tk.Canvas(parent, highlightthickness=0)
        scrollbar = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        scroll_frame = ttk.Frame(canvas)

        def _on_frame_configure(event):
            canvas.configure(scrollregion=canvas.bbox("all"))

        def _on_canvas_configure(event):
            canvas.itemconfigure(canvas_window, width=event.width)

        scroll_frame.bind("<Configure>", _on_frame_configure)
        canvas_window = canvas.create_window((0, 0), window=scroll_frame, anchor="nw")
        canvas.bind("<Configure>", _on_canvas_configure)
        canvas.configure(yscrollcommand=scrollbar.set)

        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        def _bind_mousewheel(widget):
            widget.bind("<MouseWheel>", _on_mousewheel, add="+")
            for child in widget.winfo_children():
                _bind_mousewheel(child)

        canvas.bind("<MouseWheel>", _on_mousewheel)
        canvas.bind("<Enter>", lambda _e: canvas.bind_all("<MouseWheel>", _on_mousewheel))
        canvas.bind("<Leave>", lambda _e: canvas.unbind_all("<MouseWheel>"))
        _bind_mousewheel(scroll_frame)

        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        return canvas, scroll_frame

    def _build_api_panel(self, parent):
        _, scroll_frame = self._build_scrollable_panel(parent)

        api_box = ttk.LabelFrame(scroll_frame, text="① AI API 설정", padding=10)
        api_box.pack(fill="x", pady=6)

        ttk.Label(api_box, text="뉴스 재작성 AI API 키 (예: Anthropic Claude)").pack(anchor="w")
        link_label = ttk.Label(api_box, text="API 발급받기", foreground="blue", cursor="hand2")
        link_label.pack(anchor="w", pady=(0, 6))
        link_label.bind("<Button-1>", lambda e: webbrowser.open("https://aistudio.google.com/api-keys?project=gen-lang-client-0636498628"))
        self.text_api_entry = ttk.Entry(api_box, show="*", width=42)
        self.text_api_entry.pack(fill="x")
        self.text_api_mask_label = ttk.Label(api_box, text="현재 저장된 키: -", foreground="#666")
        self.text_api_mask_label.pack(anchor="w", pady=(0, 6))

        ttk.Label(api_box, text="뉴스 재작성 AI 모델명").pack(anchor="w")
        self.text_model_combo = ttk.Combobox(api_box, values=TEXT_MODELS, width=40, state="readonly")
        self.text_model_combo.pack(fill="x", pady=(0, 10))

        ttk.Label(
            api_box,
            text="이미지 생성 AI API 키\n"
                 "(HF: hf_… / OpenAI: sk-… / Google: AIza… /\n"
                 "Pollinations: sk_… / Kling: 액세스키:시크릿키 / HeyGen: API키)",
            justify="left",
        ).pack(anchor="w")
        pollinations_link = ttk.Label(api_box, text="Pollinations 키 발급 (enter.pollinations.ai)", foreground="blue", cursor="hand2")
        pollinations_link.pack(anchor="w")
        pollinations_link.bind("<Button-1>", lambda e: webbrowser.open("https://enter.pollinations.ai/keys"))
        hf_link = ttk.Label(api_box, text="Hugging Face 토큰 발급 (Inference Providers 권한 필요)", foreground="blue", cursor="hand2")
        hf_link.pack(anchor="w")
        hf_link.bind("<Button-1>", lambda e: webbrowser.open("https://huggingface.co/settings/tokens"))
        openai_link = ttk.Label(api_box, text="OpenAI(ChatGPT) API 키 발급", foreground="blue", cursor="hand2")
        openai_link.pack(anchor="w")
        openai_link.bind("<Button-1>", lambda e: webbrowser.open("https://platform.openai.com/api-keys"))
        kling_link = ttk.Label(api_box, text="Kling API 키 발급 (액세스키:시크릿키 형식으로 입력)", foreground="blue", cursor="hand2")
        kling_link.pack(anchor="w")
        kling_link.bind("<Button-1>", lambda e: webbrowser.open("https://app.klingai.com/global/dev"))
        heygen_link = ttk.Label(api_box, text="HeyGen API 키 발급", foreground="blue", cursor="hand2")
        heygen_link.pack(anchor="w", pady=(0, 6))
        heygen_link.bind("<Button-1>", lambda e: webbrowser.open("https://app.heygen.com/settings/api"))
        self.image_api_entry = ttk.Entry(api_box, show="*", width=42)
        self.image_api_entry.pack(fill="x")
        self.image_api_mask_label = ttk.Label(api_box, text="현재 저장된 키: -", foreground="#666")
        self.image_api_mask_label.pack(anchor="w", pady=(0, 6))

        ttk.Label(api_box, text="이미지 생성 AI 모델명").pack(anchor="w")
        self.image_model_combo = ttk.Combobox(api_box, values=IMAGE_MODELS, width=40, state="readonly")
        self.image_model_combo.pack(fill="x")

        btn_box = ttk.Frame(scroll_frame, padding=(0, 12))
        btn_box.pack(fill="x")
        ttk.Button(btn_box, text="💾 설정저장", command=self._on_api_save_clicked).pack(fill="x", pady=4)

    def _build_settings_panel(self, parent):
        _, scroll_frame = self._build_scrollable_panel(parent)

        # --- 노출 전략 ---
        exposure_box = ttk.LabelFrame(scroll_frame, text="① 노출전략", padding=10)
        exposure_box.pack(fill="x", pady=6)
        self.exposure_strategy_var = tk.StringVar()
        for name, desc in EXPOSURE_STRATEGIES:
            row = ttk.Frame(exposure_box)
            row.pack(fill="x", anchor="w", pady=2)
            ttk.Radiobutton(row, text=name, value=name, variable=self.exposure_strategy_var).pack(side="left")
            ttk.Label(row, text=f"— {desc}", foreground="#666", wraplength=280, justify="left").pack(
                side="left", padx=(4, 0)
            )

        # --- 디자인 스타일 ---
        design_box = ttk.LabelFrame(scroll_frame, text="② 디자인 스타일", padding=10)
        design_box.pack(fill="x", pady=6)
        self.design_style_var = tk.StringVar()
        for name, desc in DESIGN_STYLES:
            row = ttk.Frame(design_box)
            row.pack(fill="x", anchor="w", pady=2)
            ttk.Radiobutton(row, text=name, value=name, variable=self.design_style_var).pack(side="left")
            ttk.Label(row, text=f"— {desc}", foreground="#666", wraplength=280, justify="left").pack(
                side="left", padx=(4, 0)
            )

        # --- 글 스타일 ---
        style_box = ttk.LabelFrame(scroll_frame, text="③ 블로그 글 스타일", padding=10)
        style_box.pack(fill="x", pady=6)
        self.blog_style_var = tk.StringVar()
        for style in ["블로그", "정보성", "전문성"]:
            ttk.Radiobutton(style_box, text=style, value=style, variable=self.blog_style_var).pack(side="left", padx=(0, 15))

        # --- 이미지 스타일 ---
        img_style_box = ttk.LabelFrame(scroll_frame, text="④ 썸네일 이미지 스타일", padding=10)
        img_style_box.pack(fill="x", pady=6)
        self.image_style_var = tk.StringVar()
        for style in ["실사", "차비", "영화", "스틱맨", "동양로맨스 2D", "텍스트 썸네일", "이미지 없음"]:
            ttk.Radiobutton(img_style_box, text=style, value=style, variable=self.image_style_var).pack(anchor="w")

        # --- 뉴스 카테고리 ---
        category_box = ttk.LabelFrame(scroll_frame, text="⑤ 크롤링할 뉴스 카테고리", padding=10)
        category_box.pack(fill="x", pady=6)
        self.news_source_var = tk.StringVar(value=NEWS_SOURCES[0])

        nate_row = ttk.Frame(category_box)
        nate_row.pack(fill="x", anchor="w", pady=2)
        ttk.Radiobutton(
            nate_row, text="네이트온", value="네이트온", width=9,
            variable=self.news_source_var, command=self._on_news_source_changed,
        ).pack(side="left")
        self.news_category_combo = ttk.Combobox(nate_row, values=NEWS_CATEGORIES, width=15, state="readonly")
        self.news_category_combo.pack(side="left", padx=(8, 0))

        google_row = ttk.Frame(category_box)
        google_row.pack(fill="x", anchor="w", pady=2)
        ttk.Radiobutton(
            google_row, text="구글", value="구글", width=9,
            variable=self.news_source_var, command=self._on_news_source_changed,
        ).pack(side="left")
        self.google_menu_combo = ttk.Combobox(google_row, values=GOOGLE_TREND_MENUS, width=15, state="readonly")
        self.google_menu_combo.pack(side="left", padx=(8, 0))
        # 글을 모으는 구글 트렌드 페이지(실시간 인기, 대한민국, 지난 N시간)를 브라우저로 연다
        trends_link = ttk.Label(google_row, text="페이지 열기", foreground="blue", cursor="hand2")
        trends_link.pack(side="left", padx=(8, 0))
        trends_link.bind("<Button-1>", lambda e: self._open_google_trends_page())

        manual_row = ttk.Frame(category_box)
        manual_row.pack(fill="x", anchor="w", pady=2)
        ttk.Radiobutton(
            manual_row, text="직접입력", value="직접입력", width=9,
            variable=self.news_source_var, command=self._on_news_source_changed,
        ).pack(side="left")
        self.manual_input_button = ttk.Button(
            manual_row, text="✏ 직접입력", width=17, command=self._on_manual_input_clicked,
        )
        self.manual_input_button.pack(side="left", padx=(8, 0))

        self.manual_status_label = ttk.Label(category_box, text="", foreground="#666")
        self.manual_status_label.pack(anchor="w", pady=(2, 0))

        ttk.Label(
            category_box,
            text="구글 트랜드: 실시간 인기 ▸ '지난 4시간' 상위 검색어를 클릭해\n"
                 "우측에 나오는 관련 뉴스 3건을 수집합니다.\n"
                 "직접입력: 크롤링하지 않고 직접 쓴 글에 노출전략·디자인 스타일·\n"
                 "글 스타일 옵션을 적용해 새 글을 작성합니다.",
            foreground="#666",
            wraplength=300,
            justify="left",
        ).pack(anchor="w", pady=(4, 0))

        # --- 브랜드커넥트 링크 ---
        brand_box = ttk.LabelFrame(scroll_frame, text="🔗 브랜드커넥트 링크", padding=10)
        brand_box.pack(fill="x", pady=6)
        ttk.Button(
            brand_box, text="🔗 브랜드커넥트 링크 넣기", command=self._on_brand_connect_clicked,
        ).pack(fill="x")
        self.brand_link_status_label = ttk.Label(brand_box, text="", foreground="#666")
        self.brand_link_status_label.pack(anchor="w", pady=(6, 0))

        # --- 실행 주기 ---
        schedule_box = ttk.LabelFrame(scroll_frame, text="⑥ 기사 생성 실행 주기", padding=10)
        schedule_box.pack(fill="x", pady=6)

        row1 = ttk.Frame(schedule_box)
        row1.pack(fill="x")
        ttk.Label(row1, text="시간(0~23시)").pack(side="left")
        self.hour_combo = ttk.Combobox(row1, values=HOURS, width=6, state="readonly")
        self.hour_combo.pack(side="left", padx=8)

        ttk.Label(row1, text="분(10분 단위)").pack(side="left", padx=(12, 0))
        self.minute_combo = ttk.Combobox(row1, values=MINUTES, width=6, state="readonly")
        self.minute_combo.pack(side="left", padx=8)

        row2 = ttk.Frame(schedule_box)
        row2.pack(fill="x", pady=(10, 0))
        ttk.Label(row2, text="API 호출 간 딜레이(초)").pack(side="left")
        self.delay_entry = ttk.Entry(row2, width=8)
        self.delay_entry.pack(side="left", padx=8)

        row3 = ttk.Frame(schedule_box)
        row3.pack(fill="x", pady=(10, 0))
        ttk.Label(row3, text="한번 실행시 글쓰는 수").pack(side="left")
        self.max_articles_entry = ttk.Entry(row3, width=8)
        self.max_articles_entry.pack(side="left", padx=8)

        # --- 컴퓨터 자동종료 ---
        shutdown_box = ttk.LabelFrame(scroll_frame, text="⑦ 컴퓨터 자동종료", padding=10)
        shutdown_box.pack(fill="x", pady=6)
        time_row = ttk.Frame(shutdown_box)
        time_row.pack(fill="x")
        ttk.Label(time_row, text="남은 시간").pack(side="left")
        self.shutdown_hours_spin = ttk.Spinbox(time_row, from_=0, to=AUTO_SHUTDOWN_MAX_HOURS, width=4)
        self.shutdown_hours_spin.pack(side="left", padx=(8, 2))
        ttk.Label(time_row, text="시간").pack(side="left")
        self.shutdown_minutes_spin = ttk.Spinbox(time_row, from_=0, to=59, width=4)
        self.shutdown_minutes_spin.pack(side="left", padx=(8, 2))
        ttk.Label(time_row, text="분 뒤 종료").pack(side="left")
        shutdown_btn_row = ttk.Frame(shutdown_box)
        shutdown_btn_row.pack(fill="x", pady=(8, 0))
        ttk.Button(shutdown_btn_row, text="자동종료 예약",
                   command=self._on_shutdown_schedule_clicked).pack(
            side="left", fill="x", expand=True, padx=(0, 4))
        self.shutdown_cancel_button = ttk.Button(
            shutdown_btn_row, text="예약 취소", command=self._on_shutdown_cancel_clicked)
        self.shutdown_cancel_button.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self.shutdown_status_label = ttk.Label(shutdown_box, text="", justify="left")
        self.shutdown_status_label.pack(anchor="w", pady=(6, 0))
        ttk.Label(
            shutdown_box,
            text="정한 시간이 지나면 컴퓨터를 끕니다. 프로그램을 닫아도 예약은\n"
                 "유지되고, 꺼질 때 열린 프로그램은 저장하지 않고 닫힙니다.",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(4, 0))

        # --- 내 설정 파일 (새 버전으로 바꿀 때 설정을 옮긴다) ---
        backup_box = ttk.LabelFrame(scroll_frame, text="내 설정 파일 (새 버전으로 바꿀 때)", padding=10)
        backup_box.pack(fill="x", pady=6)
        backup_btn_row = ttk.Frame(backup_box)
        backup_btn_row.pack(fill="x")
        ttk.Button(backup_btn_row, text="📤 내 설정 내보내기",
                   command=self._on_export_settings_clicked).pack(side="left", fill="x", expand=True, padx=(0, 4))
        ttk.Button(backup_btn_row, text="📥 내 설정 불러오기",
                   command=self._on_import_settings_clicked).pack(side="left", fill="x", expand=True, padx=(4, 0))
        ttk.Label(
            backup_box,
            text="모든 탭의 설정(API 키, 깃허브, 네이버 아이디·블로그 아이디 등)과\n"
                 "오늘 네이버에 쓴 글 기록을 파일 하나로 저장합니다. 새 버전에서 [불러오기]로\n"
                 "그 파일을 고르면 다시 입력하지 않아도 되고, 오늘 쓴 글을\n"
                 "다시 쓰지 않습니다. API 키와 토큰이 들어 있으니\n"
                 "다른 사람에게 주지 마세요. (네이버 비밀번호는 담지 않습니다)",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(6, 0))

        # --- 버튼 영의 ---
        btn_box = ttk.Frame(scroll_frame, padding=(0, 12))
        btn_box.pack(fill="x")
        ttk.Button(btn_box, text="💾 설정 저장", command=self._on_save_clicked).pack(fill="x", pady=4)
        self.run_button = ttk.Button(btn_box, text="▶ 실행 시작", command=self._on_run_clicked)
        self.run_button.pack(fill="x", pady=4)
        self.stop_button = ttk.Button(btn_box, text="■ 실행 중지", command=self._on_stop_clicked)
        self.stop_button.pack(fill="x", pady=4)
        
        # 관리자모드 버튼 추가 (팝업창 연동)
        self.admin_button = ttk.Button(btn_box, text="🛠 관리자모드", command=self._on_admin_clicked)
        self.admin_button.pack(fill="x", pady=4)

        self.status_label = ttk.Label(scroll_frame, text="상태: 중지", foreground="#666", justify="left")
        self.status_label.pack(anchor="w", pady=(4, 0))

    # ---------------------------------------------------------- 내 설정 내보내기 / 불러오기
    def _on_export_settings_clicked(self):
        """저장된 설정(config.json + naver-draft-automation/config.json)을 파일 하나로 내보낸다.
        화면에서 바꾸고 아직 💾 저장을 누르지 않은 값은 들어가지 않는다."""
        path = filedialog.asksaveasfilename(
            parent=self,
            title="내 설정 내보내기",
            initialdir=updater.default_download_dir(),
            initialfile=config_manager.USER_SETTINGS_FILENAME,
            defaultextension=".json",
            filetypes=[("설정 파일", "*.json"), ("모든 파일", "*.*")],
        )
        if not path:
            return
        try:
            config_manager.export_user_settings(
                path, naver_runner.read_naver_config_file(), updater.APP_VERSION,
                naver_runner.today_processed(), naver_runner.export_account_ids())
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("내보내기 실패", f"설정 파일을 저장하지 못했습니다.\n{e}")
            return
        self._append_log(f"[설정] 내 설정 내보내기 완료 — {path}")
        messagebox.showinfo(
            "내보내기 완료",
            f"설정을 파일로 저장했습니다.\n{path}\n\n"
            "새 버전에서 ⚙ 설정 탭의 [📥 내 설정 불러오기]로 이 파일을 고르세요.\n"
            "※ 💾 저장 버튼을 누른 설정만 들어 있습니다.\n"
            "※ API 키와 토큰이 들어 있으니 다른 사람에게 주지 마세요.",
        )

    def _on_import_settings_clicked(self):
        """내보낸 설정 파일을 불러와 config.json과 naver-draft-automation/config.json에 덮어쓴다.
        화면의 값과 섞이지 않도록 불러온 뒤 프로그램을 닫고, 다시 실행하면 적용된다."""
        if self.scheduler.is_running() or self.naver_runner.is_running():
            messagebox.showwarning(
                "확인", "실행 중인 작업이 있습니다.\n"
                        "■ 실행 중지(설정 탭, 네이버작업 탭)로 모두 멈춘 뒤 불러와 주세요.")
            return
        path = filedialog.askopenfilename(
            parent=self,
            title="내 설정 불러오기",
            initialdir=updater.default_download_dir(),
            filetypes=[("설정 파일", "*.json"), ("모든 파일", "*.*")],
        )
        if not path:
            return
        try:
            settings, naver_cfg, naver_processed, naver_ids = config_manager.read_user_settings_file(path)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("불러오기 실패", f"설정 파일을 읽지 못했습니다.\n{e}")
            return

        lines = [f"프로그램 설정 {len(settings)}개 (API 키, 깃허브 업로드 등)"]
        if naver_cfg:
            lines.append("네이버작업 설정 (발행 옵션 등)")
        for slot in naver_runner.ACCOUNT_SLOTS:
            user_id = naver_ids.get(str(slot))
            blog_id = naver_cfg.get(naver_runner.blog_id_key(slot))
            if user_id or blog_id:
                repo = naver_runner.source_repo_name(slot, naver_cfg)
                lines.append(f"네이버 {slot}번 계정 (아이디: {user_id or '-'}, 블로그 아이디: {blog_id or '-'}, "
                             f"저장소: {repo or '-'})")
        if naver_processed:
            lines.append(f"오늘 네이버에 쓴 글 기록 {len(naver_processed)}개 (같은 글을 다시 쓰지 않도록)")
        if not messagebox.askyesno(
            "내 설정 불러오기",
            "아래 설정으로 지금 설정을 덮어씁니다.\n\n" + "\n".join(lines) + "\n\n"
            "불러온 뒤 프로그램이 닫힙니다. 다시 실행하면 적용됩니다.\n"
            "(로그인 DB 설정은 이 버전의 값을 그대로 씁니다.\n"
            " 네이버 비밀번호는 들어 있지 않으니 네이버작업 탭에서 입력하고 로그인해 주세요.)\n\n"
            "계속할까요?",
        ):
            return

        try:
            config_manager.apply_user_settings(settings)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("불러오기 실패", f"프로그램 설정을 저장하지 못했습니다.\n{e}")
            return
        naver_failed = []
        if naver_cfg and not naver_runner.save_naver_config(naver_cfg):
            naver_failed.append(f"네이버작업 설정 ({naver_runner.NAVER_CONFIG_PATH})")
        if naver_ids and not naver_runner.import_account_ids(naver_ids):
            naver_failed.append("네이버 아이디 (네이버작업 탭에서 직접 입력해 주세요)")
        if naver_processed and not naver_runner.merge_processed(naver_processed):
            naver_failed.append(f"네이버에 쓴 글 기록 ({naver_runner.STATE_PATH})")

        message = "설정을 불러왔습니다.\n프로그램을 닫습니다. 다시 실행해 주세요."
        if naver_failed:
            message = ("프로그램 설정은 불러왔지만 아래 항목은 저장하지 못했습니다.\n"
                       + "\n".join(naver_failed) + "\n\n프로그램을 닫습니다. 다시 실행해 주세요.")
        messagebox.showinfo("불러오기 완료", message)
        self.destroy()  # 화면에 남은 예전 값이 다른 💾 저장으로 다시 저장되지 않도록 바로 닫는다

    # ---------------------------------------------------------- 컴퓨터 자동종료
    def _read_shutdown_time(self):
        """화면의 남은 시간(시간, 분)을 읽는다. 잘못된 값이면 None."""
        try:
            hours = int(self.shutdown_hours_spin.get().strip() or 0)
            minutes = int(self.shutdown_minutes_spin.get().strip() or 0)
        except ValueError:
            return None
        if not (0 <= hours <= AUTO_SHUTDOWN_MAX_HOURS and 0 <= minutes <= 59):
            return None
        return hours, minutes

    def _on_shutdown_schedule_clicked(self):
        picked = self._read_shutdown_time()
        if picked is None:
            messagebox.showwarning(
                "입력 오류", f"시간은 0~{AUTO_SHUTDOWN_MAX_HOURS}, 분은 0~59 사이 숫자로 입력해주세요.")
            return
        hours, minutes = picked
        seconds = hours * 3600 + minutes * 60
        if seconds <= 0:
            messagebox.showwarning("확인", "남은 시간을 1분 이상으로 정해주세요.")
            return
        deadline = time.time() + seconds
        if not messagebox.askyesno(
                "컴퓨터 자동종료",
                f"{hours}시간 {minutes}분 뒤({time.strftime('%m월 %d일 %H:%M', time.localtime(deadline))})에\n"
                "컴퓨터를 끕니다. 그때 열린 프로그램은 저장하지 않고 닫힙니다.\n예약할까요?"):
            return
        ok, reason = auto_shutdown.schedule(seconds)
        if not ok:
            messagebox.showerror("예약 실패", f"자동종료를 예약하지 못했습니다.\n{reason}")
            return
        cfg = config_manager.load_config()
        cfg["auto_shutdown_hours"] = hours
        cfg["auto_shutdown_minutes"] = minutes
        cfg["auto_shutdown_at"] = int(deadline)
        config_manager.save_config(cfg)
        self.config_data = config_manager.load_config()
        self._append_log(f"[자동종료] {hours}시간 {minutes}분 뒤 "
                         f"{time.strftime('%H:%M', time.localtime(deadline))}에 컴퓨터를 끄도록 예약했습니다.")
        self._refresh_shutdown_status()

    def _on_shutdown_cancel_clicked(self):
        ok, reason = auto_shutdown.cancel()
        if not ok:
            messagebox.showerror("취소 실패", f"자동종료 예약을 취소하지 못했습니다.\n{reason}")
            return
        self._clear_shutdown_deadline()
        self._append_log("[자동종료] 예약을 취소했습니다.")
        self._refresh_shutdown_status()

    def _clear_shutdown_deadline(self):
        cfg = config_manager.load_config()
        if cfg.get("auto_shutdown_at"):
            cfg["auto_shutdown_at"] = 0
            config_manager.save_config(cfg)
            self.config_data = config_manager.load_config()

    def _shutdown_deadline(self) -> float:
        try:
            return float(self.config_data.get("auto_shutdown_at", 0) or 0)
        except (TypeError, ValueError):
            return 0.0

    def _refresh_shutdown_status(self):
        deadline = self._shutdown_deadline()
        left = int(deadline - time.time()) if deadline else 0
        if left > 0:
            h, rest = divmod(left, 3600)
            m, sec = divmod(rest, 60)
            self.shutdown_status_label.config(
                text=f"예약됨: {time.strftime('%m월 %d일 %H:%M', time.localtime(deadline))}에 종료\n"
                     f"남은 시간 {h}시간 {m:02d}분 {sec:02d}초",
                foreground="#c00")
            self.shutdown_cancel_button.state(["!disabled"])
        else:
            if deadline:
                self._clear_shutdown_deadline()  # 지난 예약 기록은 지운다
            self.shutdown_status_label.config(text="예약 없음", foreground="#666")
            self.shutdown_cancel_button.state(["disabled"])

    @staticmethod
    def _format_next_time(at: float) -> str:
        """다음 동작 시각 표시: '22:17 (1시간 29분 59초 남음)'. 오늘이 아니면 날짜도 붙인다."""
        left = max(0, int(at - time.time()))
        h, rest = divmod(left, 3600)
        m, sec = divmod(rest, 60)
        same_day = time.localtime(at)[:3] == time.localtime()[:3]
        when = time.strftime("%H:%M" if same_day else "%m월 %d일 %H:%M", time.localtime(at))
        remain = f"{h}시간 {m:02d}분 {sec:02d}초" if h else f"{m}분 {sec:02d}초"
        return f"{when} ({remain} 남음)"

    def _refresh_run_status(self):
        """설정 탭 맨 아래 '상태:' — 다음 실행 시각 또는 중지."""
        sched = self.scheduler
        if not sched.is_running():
            text, color = "상태: 중지", "#666"
        elif sched.is_stopping():
            text, color = "상태: 중지하는 중 (지금 하던 작업을 마치면 멈춥니다)", "#666"
        elif sched.in_cycle or not sched.next_run_at:
            text, color = "상태: 지금 글 생성·업로드 중\n(끝나면 설정한 간격 뒤에 다음 실행)", "#c00"
        else:
            text, color = f"상태: 다음 실행 {self._format_next_time(sched.next_run_at)}", "#0a6"
        if self.status_label.cget("text") != text:
            self.status_label.config(text=text, foreground=color)

    def _poll_shutdown_status(self):
        # 1초마다: 자동종료 남은 시간과 설정 탭 '상태:'를 함께 갱신한다
        self._refresh_shutdown_status()
        self._refresh_run_status()
        self.after(1000, self._poll_shutdown_status)

    def _on_news_source_changed(self):
        """선택된 소스(네이트온/구글/직접입력)에 해당하는 입력만 활성화한다."""
        source = self.news_source_var.get()
        self.news_category_combo.config(state="readonly" if source == "네이트온" else "disabled")
        self.google_menu_combo.config(state="readonly" if source == "구글" else "disabled")

    def _on_manual_input_clicked(self):
        ManualArticleDialog(self, on_saved=self._on_manual_text_saved)

    def _on_manual_text_saved(self, text: str):
        self.config_data = config_manager.load_config()
        self._refresh_manual_status()
        self._append_log(f"[직접입력] 원본 글 저장 완료 ({len(text)}자).")

    def _refresh_manual_status(self):
        text = (self.config_data.get("manual_article_text", "") or "").strip()
        if text:
            preview = text.splitlines()[0][:24]
            self.manual_status_label.config(text=f"저장된 글: {len(text)}자 — {preview}…")
        else:
            self.manual_status_label.config(text="저장된 글 없음")

    def _on_brand_connect_clicked(self):
        BrandConnectDialog(self, on_saved=self._on_brand_links_saved)

    def _on_brand_links_saved(self, links: list, checked: list):
        self.config_data = config_manager.load_config()
        self._refresh_brand_link_status()
        self._append_log(f"[브랜드커넥트] 링크 {len(links)}개 저장 완료 (글 삽입용 체크 {len(checked)}개).")

    def _refresh_brand_link_status(self):
        links = self.config_data.get("brand_connect_links", []) or []
        checked = self.config_data.get("brand_connect_checked", []) or []
        self.brand_link_status_label.config(
            text=f"등록 {len(links)}개 / 최대 {MAX_BRAND_LINKS}개  ·  "
                 f"글에 넣을 체크 {len(checked)}개 / 최대 {MAX_BRAND_CHECKED}개"
        )

    def _build_log_panel(self, parent):
        # 오른쪽 로그 칸은 두 개를 겹쳐 두고, 왼쪽에서 연 탭에 따라 하나만 보여 준다.
        # - 실시간 로그: 글 생성·업로드 등 (네이버작업 기록은 넣지 않는다)
        # - 네이버작업 로그: 네이버작업 탭이나 블로그글 수정 탭을 열었을 때만 보인다
        self.main_log_frame = ttk.Frame(parent)
        ttk.Label(self.main_log_frame, text="실시간 로그", font=("", 12, "bold")).pack(anchor="w")
        self.log_text = scrolledtext.ScrolledText(
            self.main_log_frame, state="disabled", wrap="word", font=("Consolas", 10))
        self.log_text.pack(fill="both", expand=True, pady=(6, 0))

        self.naver_log_frame = ttk.Frame(parent)
        ttk.Label(self.naver_log_frame, text="네이버작업 로그", font=("", 12, "bold")).pack(anchor="w")
        self.naver_log_text = scrolledtext.ScrolledText(
            self.naver_log_frame, state="disabled", wrap="word", font=("Consolas", 10))
        self.naver_log_text.pack(fill="both", expand=True, pady=(6, 0))

        self.main_log_frame.pack(fill="both", expand=True)
        self.settings_notebook.bind("<<NotebookTabChanged>>", self._on_settings_tab_changed)

    def _on_settings_tab_changed(self, _event=None):
        """네이버작업 탭이나 블로그글 수정 탭을 열면 네이버작업 로그를, 다른 탭을 열면 실시간 로그를 보여 준다."""
        try:
            naver_open = self.settings_notebook.select() in (
                str(self.naver_tab_frame), str(self.blog_edit_tab_frame))
        except tk.TclError:
            return
        show, hide = ((self.naver_log_frame, self.main_log_frame) if naver_open
                      else (self.main_log_frame, self.naver_log_frame))
        if not show.winfo_ismapped():
            hide.pack_forget()
            show.pack(fill="both", expand=True)

    def _build_github_panel(self, parent):
        _, scroll_frame = self._build_scrollable_panel(parent)
        box = ttk.Frame(scroll_frame, padding=12)
        box.pack(fill="both", expand=True)

        ttk.Label(
            box,
            text="본인 GitHub 저장소에 HTML·이미지를 업로드합니다.\n"
                 "설정 탭 ▶ 실행 시작 시 글 생성 후 자동 업로드됩니다.\n"
                 "로그인 DB(관리자 저장소)와 별개 — 각자 repo를 만들어 입력하세요.",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(0, 10))

        auth_box = ttk.LabelFrame(box, text="① 본인 GitHub 인증 (업로드용)", padding=10)
        auth_box.pack(fill="x", pady=6)

        ttk.Label(auth_box, text="본인 GitHub 아이디(owner)").pack(anchor="w")
        self.github_upload_owner_entry = ttk.Entry(auth_box, width=42)
        self.github_upload_owner_entry.pack(fill="x", pady=(0, 6))

        ttk.Label(auth_box, text="본인 Personal Access Token (repo 권한)").pack(anchor="w")
        self.github_upload_token_entry = ttk.Entry(auth_box, show="*", width=42)
        self.github_upload_token_entry.pack(fill="x")
        self.github_upload_token_mask_label = ttk.Label(auth_box, text="현재 저장된 토큰: -", foreground="#666")
        self.github_upload_token_mask_label.pack(anchor="w", pady=(0, 6))

        repo_box = ttk.LabelFrame(box, text="② 본인 업로드 저장소 (1→2→3 순서 반복)", padding=10)
        repo_box.pack(fill="x", pady=6)

        ttk.Label(repo_box, text="저장소 1 (필수)").pack(anchor="w")
        self.github_upload_repo1_entry = ttk.Entry(repo_box, width=42)
        self.github_upload_repo1_entry.pack(fill="x", pady=(0, 6))

        ttk.Label(repo_box, text="저장소 2 (선택)").pack(anchor="w")
        self.github_upload_repo2_entry = ttk.Entry(repo_box, width=42)
        self.github_upload_repo2_entry.pack(fill="x", pady=(0, 6))

        ttk.Label(repo_box, text="저장소 3 (선택)").pack(anchor="w")
        self.github_upload_repo3_entry = ttk.Entry(repo_box, width=42)
        self.github_upload_repo3_entry.pack(fill="x")

        # 푸시·릴리스 저장소 칸은 소스로 실행할 때만 보인다 (배포용 exe에는 없음)
        self.program_repo_entries = {}
        if SHOW_PROGRAM_REPOS:
            self._build_program_repo_box(box)

        btn_box = ttk.Frame(box, padding=(0, 12))
        btn_box.pack(fill="x")
        ttk.Button(btn_box, text="💾 깃허브 설정 저장", command=self._on_github_save_clicked).pack(fill="x", pady=4)

    def _build_program_repo_box(self, box):
        program_box = ttk.LabelFrame(box, text="③ 프로그램 저장소 (관리자용)", padding=10)
        program_box.pack(fill="x", pady=6)

        ttk.Label(program_box, text="푸시할 저장소 (아이디/저장소)").pack(anchor="w")
        self.program_push_repo_entry = ttk.Entry(program_box, width=42)
        self.program_push_repo_entry.pack(fill="x", pady=(0, 6))

        ttk.Label(program_box, text="릴리스할 저장소 (아이디/저장소)").pack(anchor="w")
        self.program_release_repo_entry = ttk.Entry(program_box, width=42)
        self.program_release_repo_entry.pack(fill="x", pady=(0, 6))

        ttk.Label(
            program_box,
            text="이 프로그램의 소스와 새 버전을 올리는 저장소입니다.\n"
                 "로그인 창의 최신 버전 확인·다운로드도\n"
                 "릴리스할 저장소(Public)에서 합니다.\n"
                 "비우고 저장하면 기본 저장소로 돌아갑니다.",
            foreground="#666",
            justify="left",
        ).pack(anchor="w")
        self.program_repo_entries = {
            "program_push_repo": self.program_push_repo_entry,
            "program_release_repo": self.program_release_repo_entry,
        }

    def _build_uploaded_list_panel(self, parent):
        outer = ttk.Frame(parent, padding=12)
        outer.pack(fill="both", expand=True)
        ttk.Label(
            outer,
            text="항목을 더블클릭하면 브라우저로 바로 열립니다.",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(0, 6))

        # --- 위: 원본 리스트 (이 PC에서 만들어 깃허브 탭의 저장소에 올린 글) ---
        box = ttk.LabelFrame(outer, text="원본 리스트", padding=8)
        box.pack(fill="both", expand=True, pady=(0, 6))
        ttk.Label(
            box,
            text="이 PC에서 만들어 깃허브 탭의 저장소에 올린 글입니다.",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(0, 4))

        columns = ("title", "repo", "uploaded_at")
        self.uploaded_tree = ttk.Treeview(box, columns=columns, show="headings", height=9)
        self.uploaded_tree.heading("title", text="제목")
        self.uploaded_tree.heading("repo", text="저장소")
        self.uploaded_tree.heading("uploaded_at", text="업로드 시각")
        self.uploaded_tree.column("title", width=180)
        self.uploaded_tree.column("repo", width=100)
        self.uploaded_tree.column("uploaded_at", width=140)
        self.uploaded_tree.pack(fill="both", expand=True)
        self.uploaded_tree.bind("<Double-1>", self._on_uploaded_item_double_click)

        btn_row = ttk.Frame(box)
        btn_row.pack(fill="x", pady=(8, 0))
        ttk.Button(btn_row, text="🔄 새로고침", command=self._refresh_uploaded_list).pack(side="left", fill="x", expand=True, padx=(0, 4))
        ttk.Button(btn_row, text="🗑 선택 삭제", command=self._on_delete_uploaded_item).pack(side="left", fill="x", expand=True, padx=(4, 0))

        self.uploaded_link_map = {}      # treeview row id -> url
        self.uploaded_path_map = {}      # treeview row id -> html 원본 경로
        self._refresh_uploaded_list()

        # --- 아래: 외부에서 수정한 리스트 (네이버작업 탭 계정들의 저장소에 있는 글) ---
        ext_box = ttk.LabelFrame(outer, text="외부에서 수정한 리스트", padding=8)
        ext_box.pack(fill="both", expand=True, pady=(6, 0))
        self.external_info_label = ttk.Label(ext_box, text="", foreground="#666", justify="left")
        self.external_info_label.pack(anchor="w", pady=(0, 4))

        ext_columns = ("title", "repo", "posted_at", "naver")
        self.external_tree = ttk.Treeview(ext_box, columns=ext_columns, show="headings", height=9)
        self.external_tree.heading("title", text="제목")
        self.external_tree.heading("repo", text="저장소")
        self.external_tree.heading("posted_at", text="올린 시각")
        self.external_tree.heading("naver", text="네이버")
        self.external_tree.column("title", width=180)
        self.external_tree.column("repo", width=100)
        self.external_tree.column("posted_at", width=110)
        self.external_tree.column("naver", width=90)
        self.external_tree.pack(fill="both", expand=True)
        self.external_tree.bind("<Double-1>", self._on_external_item_double_click)

        ext_btn_row = ttk.Frame(ext_box)
        ext_btn_row.pack(fill="x", pady=(8, 0))
        self.external_refresh_button = ttk.Button(
            ext_btn_row, text="🔄 새로고침", command=self._refresh_external_list)
        self.external_refresh_button.pack(side="left", fill="x", expand=True, padx=(0, 4))
        ttk.Button(ext_btn_row, text="🗑 선택 삭제", command=self._on_delete_external_item).pack(
            side="left", fill="x", expand=True, padx=(4, 0))

        self.external_posts = []         # 마지막으로 받아온 글 목록 (naver_runner.list_source_posts + "repo")
        self.external_repos = []         # 그 목록을 받아온 저장소 ["아이디/저장소", ...]
        self.external_errors = []        # 목록을 받지 못한 저장소와 이유
        self.external_row_map = {}       # treeview row id -> 글 정보
        self._external_loading = False
        self._refresh_external_list()

    # ---------------------------------------------------------- 외부에서 수정한 리스트
    def _external_hidden(self) -> set:
        return set(self.config_data.get("external_list_hidden", []) or [])

    @staticmethod
    def _external_key(repo: str, name: str) -> str:
        return f"{repo}/{name}"

    def _refresh_external_list(self):
        """네이버작업 탭 계정들의 저장소에서 글 목록을 다시 받아온다 (네트워크는 별도 스레드에서)."""
        if self._external_loading:
            return
        repos = naver_runner.source_repo_names()
        if not repos:
            # 저장소를 저장한 적이 없다 (배포판 첫 실행). 관리자 저장소 글을 보여 주지 않는다.
            self.external_posts = []
            self.external_repos = []
            self.external_errors = []
            for row in self.external_tree.get_children():
                self.external_tree.delete(row)
            self.external_row_map = {}
            self.external_info_label.config(
                text="네이버작업 탭에서 계정의 저장소 이름(본인 깃허브)을 넣고 💾 설정 저장을 누르면\n"
                     "그 저장소의 글이 여기에 보입니다.",
                foreground="#666")
            return
        self._external_loading = True
        self.external_refresh_button.state(["disabled"])
        self.external_info_label.config(text=f"{', '.join(repos)} 에서 글 목록을 불러오는 중…", foreground="#666")
        token = config_manager.get_github_upload_config().get("token", "")

        result = {}

        def work():
            # 화면(tkinter)은 건드리지 않고 결과만 남긴다. 화면 갱신은 _wait_external_result가 한다.
            posts, errors = [], []
            for repo in repos:
                try:
                    posts += [{**p, "repo": repo} for p in naver_runner.list_source_posts(repo, token or "")]
                except Exception as e:  # noqa: BLE001 — 화면에 이유를 보여 준다
                    errors.append(f"{repo}: {str(e)[:120]}")
            posts.sort(key=lambda p: p["name"])
            result["posts"], result["errors"] = posts, errors
            result["done"] = True

        threading.Thread(target=work, daemon=True).start()
        self.after(200, lambda: self._wait_external_result(repos, result))

    def _wait_external_result(self, repos: list, result: dict):
        if not result.get("done"):
            self.after(200, lambda: self._wait_external_result(repos, result))
            return
        self._on_external_loaded(repos, result["posts"], result["errors"])

    def _on_external_loaded(self, repos: list, posts: list, errors: list):
        self._external_loading = False
        self.external_refresh_button.state(["!disabled"])
        self.external_posts = posts
        self.external_repos = repos
        self.external_errors = errors
        self._fill_external_tree()
        if naver_runner.source_repo_names() != repos:
            self._refresh_external_list()  # 불러오는 사이에 저장소 설정이 바뀌었다

    def _fill_external_tree(self):
        """받아온 목록을 화면에 채운다. 네이버 상태는 처리 기록(state.json)을 다시 읽어 표시한다."""
        for row in self.external_tree.get_children():
            self.external_tree.delete(row)
        self.external_row_map = {}
        hidden = self._external_hidden()
        processed = naver_runner.load_processed()
        shown = 0
        for post in reversed(self.external_posts):  # 최신 글이 위로
            name = post["name"]
            if self._external_key(post["repo"], name) in hidden:
                continue
            stamp = name[:15]  # YYYYMMDD_HHMMSS
            posted_at = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]} {stamp[9:11]}:{stamp[11:13]}"
            row_id = self.external_tree.insert(
                "", "end",
                values=(naver_runner._title_from_folder(name), post["repo"].partition("/")[2], posted_at,
                        naver_runner.processed_status_text(processed.get(name))),
            )
            self.external_row_map[row_id] = post
            shown += 1
        hidden_count = len(self.external_posts) - shown
        text = f"{', '.join(self.external_repos)} 의 글 {len(self.external_posts)}개"
        if hidden_count:
            text += f" (목록에서 지운 {hidden_count}개 제외)"
        text += f" · {time.strftime('%H:%M')} 기준"
        if self.external_errors:
            text += "\n불러오지 못한 저장소 — " + "\n".join(self.external_errors)
        self.external_info_label.config(text=text, foreground="#c00" if self.external_errors else "#666")

    def _on_external_item_double_click(self, _event):
        selected = self.external_tree.selection()
        if not selected:
            return
        post = self.external_row_map.get(selected[0])
        if not post:
            return
        if post.get("html_path"):
            # 원본 리스트처럼 HTML을 화면으로 보여 준다
            webbrowser.open(naver_runner.source_preview_url(post["repo"], post["html_path"]))
        else:
            # 폴더 안에 HTML이 없으면 깃허브 폴더를 연다
            webbrowser.open(naver_runner.source_web_url(post["repo"], post["path"]))

    def _on_delete_external_item(self):
        selected = self.external_tree.selection()
        if not selected:
            messagebox.showwarning("확인", "삭제할 항목을 목록에서 먼저 선택해주세요.")
            return
        count = len(selected)
        if not messagebox.askyesno(
                "삭제 확인",
                f"선택한 {count}개 항목을 목록에서 삭제할까요?\n"
                "(GitHub에 있는 글은 지워지지 않고, 이 목록에서만 보이지 않게 됩니다.\n"
                "아직 네이버에 안 쓴 글은 네이버 글쓰기에서 그대로 쓸 수 있습니다.)"):
            return
        cfg = config_manager.load_config()
        hidden = list(cfg.get("external_list_hidden", []) or [])
        for row_id in selected:
            post = self.external_row_map.get(row_id)
            if post:
                key = self._external_key(post["repo"], post["name"])
                if key not in hidden:
                    hidden.append(key)
        cfg["external_list_hidden"] = hidden
        config_manager.save_config(cfg)
        self.config_data = config_manager.load_config()
        self._fill_external_tree()
        self._append_log(f"[외부에서 수정한 리스트] {count}개 항목을 목록에서 삭제했습니다.")

    def _local_html_path(self, file_key: str) -> str:
        return os.path.join(html_builder.HTML_OUTPUT_DIR, file_key)

    def _is_local_created_html(self, file_key: str) -> bool:
        return os.path.isfile(self._local_html_path(file_key))

    def _refresh_uploaded_list(self):
        for row in self.uploaded_tree.get_children():
            self.uploaded_tree.delete(row)
        self.uploaded_link_map = {}
        self.uploaded_path_map = {}

        uploaded_log = self._load_github_upload_log()
        items = sorted(uploaded_log.items(), key=lambda kv: kv[1].get("uploaded_at", ""), reverse=True)
        for file_key, info in items:
            if not self._is_local_created_html(file_key):
                continue
            row_id = self.uploaded_tree.insert(
                "", "end",
                values=(info.get("title", ""), info.get("repo", ""), info.get("uploaded_at", "")),
            )
            self.uploaded_link_map[row_id] = info.get("url", "")
            self.uploaded_path_map[row_id] = file_key

    def _on_uploaded_item_double_click(self, _event):
        selected = self.uploaded_tree.selection()
        if not selected:
            return
        url = self.uploaded_link_map.get(selected[0])
        if url:
            webbrowser.open(url)
        else:
            messagebox.showwarning("확인", "이 항목에는 저장된 링크가 없습니다.")

    def _on_delete_uploaded_item(self):
        selected = self.uploaded_tree.selection()
        if not selected:
            messagebox.showwarning("확인", "삭제할 항목을 목록에서 먼저 선택해주세요.")
            return

        count = len(selected)
        confirm = messagebox.askyesno(
            "삭제 확인",
            f"선택한 {count}개 항목을 목록에서 삭제할까요?\n"
            "(GitHub에 올라간 파일은 지워지지 않고, 이 목록 기록만 삭제됩니다.)",
        )
        if not confirm:
            return

        uploaded_log = self._load_github_upload_log()
        for row_id in selected:
            file_key = self.uploaded_path_map.get(row_id)
            if file_key and file_key in uploaded_log:
                del uploaded_log[file_key]

        self._save_github_upload_log(uploaded_log)
        self._refresh_uploaded_list()
        self._append_log(f"[업로드 목록] {count}개 항목을 목록에서 삭제했습니다.")

    # ---------------------------------------------------------- 네이버작업 탭
    def _build_naver_panel(self, parent):
        # 항목이 많아 창이 작으면 넘치므로 설정 탭처럼 스크롤되게 한다.
        _, scroll_frame = self._build_scrollable_panel(parent)
        box = ttk.Frame(scroll_frame, padding=12)
        box.pack(fill="both", expand=True)

        ttk.Label(
            box,
            text="계정마다 정한 깃허브 저장소에서 글을 가져와 네이버 블로그에\n씁니다 "
                 "(naver_draft.py). 언제 쓸지는 ③에서 하나만 고르세요.\n"
                 "다른 탭과 따로 움직이며, 이 탭의 버튼으로만 조작합니다.\n"
                 "이 탭을 열면 오른쪽 로그 칸에 네이버작업 로그만 보입니다.",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(0, 10))

        # ① 글을 가져올 깃허브 아이디 (모든 계정 공통). 저장소 이름은 ②의 계정마다 따로 넣는다.
        # 깃허브 탭의 업로드 저장소와 따로 정할 수 있다. 토큰은 깃허브 탭의 업로드 토큰을 같이 쓴다.
        source_box = ttk.LabelFrame(box, text="① 글 가져올 깃허브 아이디 (모든 계정 공통)", padding=10)
        source_box.pack(fill="x", pady=6)
        ttk.Label(
            source_box,
            text="저장소 이름은 아래 ②의 계정마다 따로 넣습니다.\n"
                 "네이버에 쓸 글을 그 저장소의 posts 폴더에서 가져옵니다.\n"
                 "깃허브 탭에서 글을 올리는 저장소와 달라도 됩니다.\n"
                 "토큰은 깃허브 탭의 업로드 토큰을 같이 씁니다.",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(0, 6))
        source_repos = {slot: naver_runner.load_source_repo(slot) for slot in naver_runner.ACCOUNT_SLOTS}
        source_owner = next((owner for owner, _repo in source_repos.values() if owner), "")
        if not source_owner:
            # 아직 저장한 적이 없으면 깃허브 탭의 본인 업로드 저장소를 미리 넣어 둔다 (💾 설정 저장을 눌러야 적용)
            upload_cfg = config_manager.get_github_upload_config()
            source_owner = upload_cfg.get("owner", "")
            source_repos[1] = (source_owner, (upload_cfg.get("repos") or [""])[0])
        owner_row = ttk.Frame(source_box)
        owner_row.pack(fill="x", pady=2)
        ttk.Label(owner_row, text="깃허브 아이디", width=12).pack(side="left")
        self.naver_source_owner_var = tk.StringVar(value=source_owner)
        ttk.Entry(owner_row, textvariable=self.naver_source_owner_var).pack(side="left", fill="x", expand=True)

        # ② 네이버 계정 (3개) — 계정마다 아이디·비밀번호·블로그 아이디·저장소를 한 그룹으로 묶고,
        # 그룹 제목 자리의 체크박스로 글을 쓸 계정을 고른다. 체크·블로그 아이디·저장소·주제는 💾 설정 저장을 눌러야 적용된다.
        # 계정마다 크롬 프로필이 따로라서(2번은 chrome-profile-2 등) 계정을 바꿀 때 다시 로그인하지 않는다.
        login_box = ttk.LabelFrame(box, text="② 네이버 계정 (체크한 계정에만 글쓰기)", padding=10)
        login_box.pack(fill="x", pady=6)
        ttk.Label(
            login_box,
            text="체크한 계정마다 자기 저장소의 글을 하나씩 씁니다.\n"
                 "같은 저장소를 넣은 계정끼리는 서로 다른 글을 씁니다.\n"
                 "계정마다 처음 한 번, 또는 로그인이 풀렸을 때만 [로그인]하면 됩니다.\n"
                 "비밀번호를 비워두면 열리는 크롬에서 직접 로그인합니다.\n"
                 "블로그 아이디는 blog.naver.com/ 뒤의 아이디입니다.\n"
                 "아이디 오른쪽 주제는 구분용 표시이며 글쓰기에 영향이 없습니다.\n"
                 "체크, 블로그 아이디, 저장소, 주제는 [설정 저장]을 눌러야 적용됩니다.",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(0, 6))

        enabled = self._saved_naver_accounts_enabled()
        self.naver_accounts = {}  # 계정 번호 → 그 그룹의 화면 변수와 위젯
        for index, slot in enumerate(naver_runner.ACCOUNT_SLOTS):
            saved_id, _has_saved_password = naver_runner.saved_credential_info(slot)
            enabled_var = tk.BooleanVar(value=enabled[index])
            check = ttk.Checkbutton(login_box, text=f"{slot}번 계정에 글쓰기", variable=enabled_var)
            group = ttk.LabelFrame(login_box, labelwidget=check, padding=8)
            group.pack(fill="x", pady=4)

            id_row = ttk.Frame(group)
            id_row.pack(fill="x", pady=2)
            ttk.Label(id_row, text="아이디", width=12).pack(side="left")
            # 주제 — 어떤 글을 쓰는 계정인지 구분하는 표시. config.json의 topic (2번·3번은 topic_2 등)
            saved_topic = naver_runner.load_repo_topic(slot)
            topic_var = tk.StringVar(value=next(
                (label for label, name in NAVER_TOPIC_LABELS.items() if name == saved_topic), NAVER_NO_TOPIC))
            ttk.Combobox(id_row, textvariable=topic_var, values=[NAVER_NO_TOPIC, *NAVER_TOPIC_LABELS],
                         state="readonly", width=27,
                         height=len(NAVER_TOPIC_LABELS) + 1).pack(side="right", padx=(6, 0))
            id_var = tk.StringVar(value=saved_id)
            id_entry = ttk.Entry(id_row, textvariable=id_var)
            id_entry.pack(side="left", fill="x", expand=True)

            pw_row = ttk.Frame(group)
            pw_row.pack(fill="x", pady=2)
            ttk.Label(pw_row, text="비밀번호", width=12).pack(side="left")
            # 비밀번호는 화면 변수에만 잠깐 두고 config.json에는 저장하지 않는다.
            pw_var = tk.StringVar()
            pw_entry = ttk.Entry(pw_row, textvariable=pw_var, show="*")
            pw_entry.pack(side="left", fill="x", expand=True)

            # 글을 쓸 블로그 — naver-draft-automation/config.json의 blogId (2번·3번은 blogId_2 등)
            blog_row = ttk.Frame(group)
            blog_row.pack(fill="x", pady=2)
            ttk.Label(blog_row, text="블로그 아이디", width=12).pack(side="left")
            blog_var = tk.StringVar(value=naver_runner.load_blog_id(slot))
            ttk.Entry(blog_row, textvariable=blog_var).pack(side="left", fill="x", expand=True)

            # 글을 가져올 저장소 — 같은 config.json의 repo (2번·3번은 repo_2 등)
            repo_row = ttk.Frame(group)
            repo_row.pack(fill="x", pady=2)
            ttk.Label(repo_row, text="저장소 이름", width=12).pack(side="left")
            repo_var = tk.StringVar(value=source_repos[slot][1])
            ttk.Entry(repo_row, textvariable=repo_var).pack(side="left", fill="x", expand=True)

            bottom_row = ttk.Frame(group)
            bottom_row.pack(fill="x", pady=(4, 0))
            login_button = ttk.Button(
                bottom_row, text="로그인", command=lambda s=slot: self._on_naver_login_clicked(s))
            login_button.pack(side="right")
            saved_label = ttk.Label(bottom_row, text="", foreground="#666", justify="left")
            saved_label.pack(side="left")

            self.naver_accounts[slot] = {
                "enabled_var": enabled_var, "id_var": id_var, "pw_var": pw_var, "blog_var": blog_var,
                "repo_var": repo_var, "topic_var": topic_var,
                "id_entry": id_entry, "pw_entry": pw_entry, "login_button": login_button,
                "saved_label": saved_label,
            }

        # 기본은 켬: 저장해 두어야 로그인이 풀렸을 때 naver_draft.py가 스스로 다시 로그인한다.
        self.naver_save_cred_var = tk.BooleanVar(value=True)
        self.naver_save_cred_check = ttk.Checkbutton(
            login_box, text="아이디, 비밀번호 저장 (모든 계정)", variable=self.naver_save_cred_var)
        self.naver_save_cred_check.pack(anchor="w", pady=(4, 0))

        self.naver_login_done_button = ttk.Button(
            login_box, text="로그인 완료", command=self._on_naver_login_done_clicked)
        self.naver_login_done_button.pack(fill="x", pady=(6, 0))
        ttk.Label(
            login_box,
            text="자동 로그인이 안 되거나 보안 확인이 뜨면, 열린 크롬에서\n"
                 "직접 마친 뒤 [로그인 완료]를 누르세요.\n"
                 "'로그인 상태 유지'는 꼭 체크해 주세요.",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(6, 0))
        self._refresh_naver_saved_label()

        # ③ 네이버에 글 쓰는 방법 — 둘 중 하나만 고른다.
        mode_box = ttk.LabelFrame(box, text="③ 네이버에 글 쓰는 방법 (하나만 선택)", padding=10)
        mode_box.pack(fill="x", pady=6)
        ttk.Label(
            mode_box,
            text="어느 방법이든 계정마다 정한 저장소에서 오늘 글 중 네이버에 안 쓴 글을 가장 최근 것부터 아래 '한번 실행시 글쓰는 수'(1개 고정)만큼 씁니다. 더 오래된 안 쓴 글은 쓰지 않고, 한 번 쓴 글은 다시 쓰지 않습니다.",
            foreground="#666",
            justify="left",
            wraplength=NAVER_DESC_WRAP + 22,
        ).pack(anchor="w", pady=(0, 6))
        # 한번 실행시 글쓰는 수 — 네이버작업 탭 전용 (설정 탭의 같은 이름 칸과 따로 쓴다)
        count_row = ttk.Frame(mode_box)
        count_row.pack(fill="x", pady=(0, 6))
        ttk.Label(count_row, text="한번 실행시 글쓰는 수").pack(side="left")
        self.naver_max_articles_spin = ttk.Spinbox(count_row, from_=1, to=NAVER_MAX_ARTICLES_LIMIT, width=5)
        self.naver_max_articles_spin.pack(side="left", padx=(6, 0))
        self.naver_max_articles_spin.set(str(self._saved_naver_max_articles()))
        self.naver_max_articles_spin.state(["disabled"])  # 1개로 고정 (NAVER_FIXED_ARTICLES)
        ttk.Label(count_row, text="개 (고정)").pack(side="left", padx=(4, 0))
        self.naver_mode_var = tk.StringVar(value=self.naver_write_mode)
        desc_pad = (22, 0)  # 라디오 버튼 글자와 줄을 맞춘다

        # 1) 깃허브 확인후 블로그에 글쓰기 간격
        ttk.Separator(mode_box).pack(fill="x", pady=8)
        interval_row = ttk.Frame(mode_box)
        interval_row.pack(fill="x")
        ttk.Radiobutton(
            interval_row, text=NAVER_MODE_NAMES[NAVER_MODE_INTERVAL], value=NAVER_MODE_INTERVAL,
            variable=self.naver_mode_var, command=self._refresh_naver_mode_ui).pack(side="left")
        self.naver_check_combo = ttk.Combobox(
            interval_row, state="readonly", width=6,
            values=[f"{m}분" for m in NAVER_CHECK_MINUTES])
        self.naver_check_combo.pack(side="left", padx=(6, 0))
        ttk.Label(interval_row, text="마다").pack(side="left", padx=(4, 0))
        self.naver_check_combo.set(f"{self.naver_check_minutes}분")
        ttk.Label(
            mode_box,
            text="▶ 실행을 누르면 바로 한 번 확인해 ①의 저장소에서 안 쓴 글을 '한번 실행시 글쓰는 수'만큼 씁니다. 글쓰기가 끝나면 그때부터 정한 간격을 기다렸다가 다시 확인합니다. 다른 곳에서 올린 글을 쓸 때 알맞습니다. 프로그램이 켜져 있는 동안만 확인합니다.",
            foreground="#666",
            justify="left",
            wraplength=NAVER_DESC_WRAP,
        ).pack(anchor="w", padx=desc_pad)
        self.naver_check_label = ttk.Label(mode_box, text="", justify="left")
        self.naver_check_label.pack(anchor="w", padx=desc_pad, pady=(2, 0))

        # 2) 수동으로 깃허브글 네이버에 글쓰기 (깃허브 업로드 없이 naver_draft.py만 실행)
        ttk.Separator(mode_box).pack(fill="x", pady=8)
        ttk.Radiobutton(
            mode_box, text=NAVER_MODE_NAMES[NAVER_MODE_MANUAL], value=NAVER_MODE_MANUAL,
            variable=self.naver_mode_var, command=self._refresh_naver_mode_ui).pack(anchor="w")
        ttk.Label(
            mode_box,
            text="자동으로 쓰지 않고, 아래 버튼(또는 ▶ 실행)을 누를 때 한 번만 씁니다.",
            foreground="#666",
            justify="left",
            wraplength=NAVER_DESC_WRAP,
        ).pack(anchor="w", padx=desc_pad)
        write_row = ttk.Frame(mode_box)
        write_row.pack(fill="x", pady=(6, 0), padx=desc_pad)
        self.naver_write_button = ttk.Button(
            write_row, text="수동으로 깃허브글 네이버에 글쓰기", command=self._on_naver_write_clicked)
        self.naver_write_button.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.naver_write_stop_button = ttk.Button(
            write_row, text="중지", command=self._on_naver_write_stop_clicked)
        self.naver_write_stop_button.pack(side="left", padx=(4, 0))

        self._naver_check_after_id = None
        self._naver_check_next_at = 0.0

        # ④ 네이버 발행 옵션 — naver-draft-automation/config.json의 publishDelayMinutes
        # (시작하기.bat 화면과 같은 설정. -1=임시저장, 0=즉시 발행, 1 이상=그만큼 뒤 발행)
        auto_box = ttk.LabelFrame(box, text="④ 네이버글 발행 옵션", padding=10)
        auto_box.pack(fill="x", pady=6)
        publish_row = ttk.Frame(auto_box)
        publish_row.pack(fill="x", pady=(4, 0))
        self.naver_publish_mode_var = tk.StringVar()
        self.naver_publish_radios = []
        for label in ("즉시발행", "임시저장", "예약저장"):
            # 고르면 설명만 바꾸고, 저장(적용)은 💾 설정 저장을 눌렀을 때 한다
            radio = ttk.Radiobutton(publish_row, text=label, value=label,
                                    variable=self.naver_publish_mode_var,
                                    command=self._refresh_naver_publish_desc)
            radio.pack(side="left", padx=(0, 10))
            self.naver_publish_radios.append(radio)
        self.naver_publish_minutes_combo = ttk.Combobox(
            publish_row, state="readonly", width=6,
            values=[f"{m}분" for m in NAVER_RESERVE_MINUTES])
        self.naver_publish_minutes_combo.pack(side="left")
        self.naver_publish_minutes_combo.bind(
            "<<ComboboxSelected>>", lambda _e: self._refresh_naver_publish_desc())
        ttk.Label(publish_row, text="뒤 예약 발행").pack(side="left", padx=(4, 0))
        self.naver_publish_desc_label = ttk.Label(auto_box, text="", foreground="#666", justify="left")
        self.naver_publish_desc_label.pack(anchor="w", pady=(4, 0))
        self._apply_naver_publish_to_ui(naver_runner.load_publish_delay())

        status_box = ttk.LabelFrame(box, text="⑤ 실행 상태", padding=10)
        status_box.pack(fill="x", pady=6)
        self.naver_script_label = ttk.Label(status_box, text="", justify="left")
        self.naver_script_label.pack(anchor="w")
        self.naver_state_label = ttk.Label(status_box, text="")
        self.naver_state_label.pack(anchor="w", pady=(6, 0))
        self.naver_result_label = ttk.Label(status_box, text="")
        self.naver_result_label.pack(anchor="w")
        self.naver_login_result_label = ttk.Label(status_box, text="")
        self.naver_login_result_label.pack(anchor="w")

        # ⑥ 탭 바탕색 — 고르면 미리보기만 바뀌고, 💾 설정 저장을 눌러야 탭 색이 바뀐다.
        color_box = ttk.LabelFrame(box, text="⑥ 탭 바탕색", padding=10)
        color_box.pack(fill="x", pady=6)
        color_row = ttk.Frame(color_box)
        color_row.pack(fill="x")
        self.naver_bg_combo = ttk.Combobox(
            color_row, state="readonly", width=18,
            values=[name for name, _ in NAVER_BG_PRESETS] + [NAVER_BG_CUSTOM])
        self.naver_bg_combo.pack(side="left")
        self.naver_bg_combo.bind("<<ComboboxSelected>>", self._on_naver_bg_preset_selected)
        ttk.Button(color_row, text="직접 고르기...", command=self._on_naver_bg_custom_clicked).pack(
            side="left", padx=(6, 0))
        # 미리보기 칸 (tk.Label이라 탭 바탕색 스타일의 영향을 받지 않는다)
        self.naver_bg_swatch = tk.Label(color_row, width=4, relief="solid", bd=1)
        self.naver_bg_swatch.pack(side="left", padx=(8, 0), ipady=2)
        ttk.Label(
            color_box,
            text="색을 고르면 오른쪽 칸에 미리 보이고, 💾 설정 저장을 눌러야\n이 탭의 바탕색이 바뀝니다.",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(6, 0))
        self.naver_bg_color = self._saved_naver_bg_color()  # 적용 중인 색
        self._set_naver_bg_pick(self.naver_bg_color)       # 화면에서 고른 색 (저장 전)

        ttk.Label(
            box,
            text="글 가져올 저장소와 발행 옵션은 naver-draft-automation 폴더의\n"
                 "시작하기.bat 화면과 같은 설정(config.json)을 씁니다.",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(12, 0))

        # 이 탭의 설정을 한 번에 저장 (저장소, 네이버 아이디/비밀번호, 글 쓰는 방법, 발행 옵션)
        ttk.Button(box, text="💾 설정 저장", command=self._on_naver_save_clicked).pack(fill="x", pady=(12, 0))

        # 네이버작업 실행 / 실행 중지 — ▶ 실행을 누른 뒤에만 ③에서 고른 방법으로 네이버에 쓴다.
        run_box = ttk.LabelFrame(box, text="네이버작업 실행", padding=10)
        run_box.pack(fill="x", pady=(12, 6))
        run_btn_row = ttk.Frame(run_box)
        run_btn_row.pack(fill="x")
        self.naver_run_button = ttk.Button(
            run_btn_row, text="▶ 실행", command=self._on_naver_run_clicked)
        self.naver_run_button.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.naver_run_stop_button = ttk.Button(
            run_btn_row, text="■ 실행 중지", command=self._on_naver_run_stop_clicked)
        self.naver_run_stop_button.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self.naver_run_state_label = ttk.Label(run_box, text="", justify="left")
        self.naver_run_state_label.pack(anchor="w", pady=(6, 0))
        ttk.Label(
            run_box,
            text="▶ 실행을 눌러야 ③에서 고른 방법으로 네이버에 씁니다.\n"
                 "■ 실행 중지는 지금 하는 네이버작업(글쓰기, 로그인)과\n"
                 "다음 예약을 모두 멈춥니다. 프로그램을 켜면 멈춘 상태입니다.",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(4, 0))

        self._naver_prev_job = None
        self._refresh_naver_mode_ui()
        self._schedule_naver_check()
        self._refresh_naver_status()
        self._apply_naver_bg_color(self.naver_bg_color)

    # ---------------------------------------------------------- 네이버작업 탭 바탕색
    def _saved_naver_bg_color(self) -> str:
        color = str(config_manager.load_config().get("naver_tab_bg_color", "") or "").strip()
        try:
            self.winfo_rgb(color) if color else None
        except tk.TclError:
            return ""  # 잘못된 색 코드는 기본색으로
        return color

    def _set_naver_bg_pick(self, color: str):
        """화면에서 고른 색을 기억하고 드롭박스와 미리보기 칸에 표시한다 (적용은 하지 않는다)."""
        self.naver_bg_pick = color
        names = {code: name for name, code in NAVER_BG_PRESETS}
        self.naver_bg_combo.set(names.get(color, NAVER_BG_CUSTOM))
        default = ttk.Style().lookup("TFrame", "background") or "SystemButtonFace"
        self.naver_bg_swatch.config(bg=color or default, text="" if color else "기본")

    def _on_naver_bg_preset_selected(self, _event=None):
        name = self.naver_bg_combo.get()
        if name == NAVER_BG_CUSTOM:
            self._on_naver_bg_custom_clicked()
            return
        self._set_naver_bg_pick(dict(NAVER_BG_PRESETS).get(name, ""))

    def _on_naver_bg_custom_clicked(self):
        _rgb, color = colorchooser.askcolor(
            color=self.naver_bg_pick or None, parent=self, title="네이버작업 탭 바탕색")
        if color:
            self._set_naver_bg_pick(color.lower())
        else:
            self._set_naver_bg_pick(self.naver_bg_pick)  # 취소: 드롭박스 표시만 되돌린다

    def _naver_bg_name(self, color: str) -> str:
        names = {code: name for name, code in NAVER_BG_PRESETS}
        return names.get(color, f"{NAVER_BG_CUSTOM} {color}")

    def _apply_naver_bg_color(self, color: str):
        """네이버작업 탭의 바탕색을 바꾼다. 이 탭 위젯에만 "Naver." 스타일을 붙이므로 다른 탭은 그대로다.
        입력칸·드롭박스·버튼은 원래 모양을 둔다."""
        style = ttk.Style()
        for cls in NAVER_BG_WIDGET_CLASSES + ("TLabelframe.Label",):
            default = style.lookup(cls, "background") or style.lookup(".", "background")
            style.configure(f"Naver.{cls}", background=color or default)
        canvas_bg = color or (style.lookup("TFrame", "background") or "SystemButtonFace")

        def walk(widget):
            cls = widget.winfo_class()
            if cls in NAVER_BG_WIDGET_CLASSES:
                widget.configure(style=f"Naver.{cls}")
            elif cls == "Canvas":
                widget.configure(bg=canvas_bg)  # 스크롤 영역의 바탕
            for child in widget.winfo_children():
                walk(child)

        walk(self.naver_tab_frame)

    def _current_naver_check_minutes(self) -> int:
        """드롭박스에서 고른 '깃허브 확인후 블로그에 글쓰기 간격'(분). 💾 설정 저장 전에는 적용되지 않는다."""
        try:
            minutes = int(self.naver_check_combo.get().replace("분", ""))
        except ValueError:
            return NAVER_CHECK_DEFAULT
        return minutes if minutes in NAVER_CHECK_MINUTES else NAVER_CHECK_DEFAULT

    def _saved_naver_max_articles(self) -> int:
        """네이버작업 탭 '한번 실행시 글쓰는 수'. 지금은 1개로 고정해 칸을 막아 두었다
        (예전에 저장한 값은 쓰지 않는다). 다시 고를 수 있게 하려면 저장값을 읽고 칸의 disabled를 푼다."""
        return NAVER_FIXED_ARTICLES

    @staticmethod
    def _open_google_trends_page():
        """설정 탭 구글 트랜드 '페이지 열기': 프로그램이 글을 모으는 구글 트렌드 페이지를 연다
        (google_trends_scraper.TRENDS_URL, 저장된 google_trend_hours 시간)."""
        from google_trends_scraper import DEFAULT_HOURS, TRENDS_URL
        try:
            hours = int(config_manager.load_config().get("google_trend_hours", DEFAULT_HOURS))
        except (TypeError, ValueError):
            hours = DEFAULT_HOURS
        webbrowser.open(TRENDS_URL.format(geo="KR", hours=hours))

    @staticmethod
    def _saved_naver_accounts_enabled() -> list:
        """저장된 계정 1·2·3번 체크 [bool, bool, bool]. 저장한 적이 없으면 1번만 체크."""
        saved = config_manager.load_config().get("naver_accounts_enabled")
        if not isinstance(saved, list):
            saved = [True]
        return [bool(saved[i]) if i < len(saved) else False
                for i in range(len(naver_runner.ACCOUNT_SLOTS))]

    def _current_naver_max_articles(self):
        """화면 칸에 넣은 '한번 실행시 글쓰는 수'. 숫자가 아니거나 범위를 벗어나면 None."""
        try:
            count = int(self.naver_max_articles_spin.get().strip())
        except ValueError:
            return None
        return count if 1 <= count <= NAVER_MAX_ARTICLES_LIMIT else None

    def _refresh_naver_mode_ui(self):
        """글 쓰는 방법 화면: 간격 드롭박스 사용 여부.
        라디오 버튼을 눌러도 화면만 바뀌고, 적용은 💾 설정 저장을 눌렀을 때 한다."""
        # 간격 드롭박스는 화면에서 고른 방법을 따라 켠다 (저장 전에 간격을 고를 수 있게)
        picked = self.naver_mode_var.get()
        self.naver_check_combo.config(state="readonly" if picked == NAVER_MODE_INTERVAL else "disabled")

    def _save_naver_mode_config(self):
        cfg = config_manager.load_config()
        cfg["naver_write_mode"] = self.naver_write_mode
        cfg["naver_source_check_minutes"] = self.naver_check_minutes
        cfg["naver_max_articles_per_run"] = self.naver_max_articles
        cfg["naver_auto_run_after_upload"] = False  # 예전 설정 키 (업로드 후 이어서 쓰기는 없앴다)
        config_manager.save_config(cfg)
        self.config_data = config_manager.load_config()

    def _naver_mode_text(self) -> str:
        if self.naver_write_mode == NAVER_MODE_INTERVAL:
            return f"{NAVER_MODE_NAMES[NAVER_MODE_INTERVAL]} {self.naver_check_minutes}분"
        return NAVER_MODE_NAMES[self.naver_write_mode]

    def _naver_interval_on(self) -> bool:
        """▶ 실행으로 켜져 있고 '깃허브 확인후 블로그에 글쓰기 간격'이 적용 중인지."""
        return self.naver_active and self.naver_write_mode == NAVER_MODE_INTERVAL

    def _schedule_naver_check(self):
        """확인 타이머를 (다시) 건다. 저장해서 적용 중인 방법과 간격을 쓰고, 지금부터 새로 센다.
        ▶ 실행으로 켜져 있고 '깃허브 확인후 블로그에 글쓰기 간격'이 적용 중일 때만 건다.
        글쓰기가 끝나기를 기다리는 중이면 걸지 않는다 (끝나면 _poll_naver_status가 건다)."""
        if self._naver_check_after_id is not None:
            self.after_cancel(self._naver_check_after_id)
            self._naver_check_after_id = None
        waiting = self._naver_wait_run_end and self.naver_runner.is_running()
        minutes = self.naver_check_minutes if self._naver_interval_on() and not waiting else 0
        if minutes:
            self._naver_check_next_at = time.time() + minutes * 60
            self._naver_check_after_id = self.after(minutes * 60 * 1000, self._on_naver_check_timer)
        else:
            self._naver_check_next_at = 0.0
        self._refresh_naver_check_label()

    def _refresh_naver_check_label(self):
        if self._naver_check_next_at:
            self.naver_check_label.config(
                text=f"다음 확인: {time.strftime('%H:%M', time.localtime(self._naver_check_next_at))}",
                foreground="#0a6")
        elif self._naver_wait_run_end and self._naver_interval_on():
            self.naver_check_label.config(
                text=f"다음 확인: 지금 글쓰기가 끝난 뒤 {self.naver_check_minutes}분",
                foreground="#0a6")
        else:
            self.naver_check_label.config(text="", foreground="#666")

    def _on_naver_check_timer(self):
        """확인 간격이 지나면 불린다. 글 목록 확인과 글쓰기는 naver_runner가 별도 스레드에서 한다."""
        self._naver_check_after_id = None
        if not self._naver_interval_on():
            return
        self._naver_check_source_now()

    def _naver_check_source_now(self):
        """저장소를 지금 한 번 확인해 안 쓴 글을 쓴다 (간격 확인과 ▶ 실행 직후).
        다음 확인은 이번 글쓰기가 끝난 때부터 간격을 센다. 이미 다른 작업(로그인, 수동 글쓰기 등)이
        실행 중이면 이번 확인은 건너뛰고, 그 작업이 끝난 때부터 간격을 센다."""
        minutes = self.naver_check_minutes
        if not naver_runner.script_exists():
            self._append_naver_log("[네이버작업] 저장소 확인: 실행 파일이 없어 건너뜁니다.")
        elif self.naver_runner.is_running():
            self._append_naver_log("[네이버작업] 저장소 확인: 네이버작업이 실행 중이라 이번에는 건너뜁니다. "
                                   f"끝나면 그때부터 {minutes}분 뒤에 다시 확인합니다.")
        else:
            self.naver_runner.request_run(f"저장소 {minutes}분 간격 확인", limit=self.naver_max_articles)
        # request_run은 실행 중 표시를 바로 켜므로, 실행 중이면 끝나기를 기다렸다가 타이머를 건다.
        self._naver_wait_run_end = self.naver_runner.is_running()
        self._schedule_naver_check()

    def _on_naver_run_clicked(self):
        """▶ 실행: 적용 중인 '네이버에 글 쓰는 방법'으로 네이버작업을 시작한다.
        - 간격 확인: 지금 한 번 확인하고, 글쓰기가 끝난 때부터 정한 간격 뒤에 다시 확인한다
        - 수동: 지금 한 번만 쓴다"""
        if not naver_runner.script_exists():
            messagebox.showwarning("확인", f"실행 파일이 없습니다.\n{naver_runner.SCRIPT_PATH}")
            return
        if self.naver_write_mode == NAVER_MODE_MANUAL:
            self._append_naver_log("[네이버작업] ▶ 실행 — 수동: 지금 한 번 씁니다.")
            self.naver_runner.request_run("네이버작업 ▶ 실행 (수동)", limit=self.naver_max_articles)
            self._refresh_naver_status()
            return
        self.naver_active = True
        self._append_naver_log(f"[네이버작업] ▶ 실행 — {self._naver_mode_text()}")
        self._naver_check_source_now()  # 다음 확인 타이머도 여기서 건다
        self._refresh_naver_status()

    def _on_naver_run_stop_clicked(self):
        """■ 실행 중지: 네이버작업에 관한 것을 모두 멈춘다.
        간격 확인 타이머, 지금 실행 중인 글쓰기·로그인, 예약된 재실행."""
        self.naver_active = False
        self._naver_wait_run_end = False
        self._schedule_naver_check()  # 꺼져 있으면 타이머를 지우기만 한다
        stopped = self.naver_runner.stop()
        self._append_naver_log("[네이버작업] ■ 실행 중지 — " +
                         ("실행 중이던 작업을 멈추고, 이후 자동 실행도 하지 않습니다." if stopped
                          else "이후 자동 실행을 하지 않습니다."))
        self._refresh_naver_status()

    def _on_naver_save_clicked(self):
        """네이버작업 탭의 설정을 한 번에 저장하고 적용한다. 이 버튼을 누르기 전에는 화면에서 바꿔도 적용되지 않는다.
        - 발행 옵션, 계정별 저장소·주제 → naver-draft-automation/config.json (repo / repo_2, topic / topic_2 등)
        - 글 쓰는 방법, 확인 간격, 한번 실행시 글쓰는 수, 탭 바탕색 → config.json(news-bot)
        - 계정 1·2·3번 체크 → config.json(news-bot)의 naver_accounts_enabled,
          블로그 아이디 → naver-draft-automation/config.json의 blogId / blogId_2 / blogId_3
        - 아이디/비밀번호 → naver-draft-automation/credentials.json (2번·3번은 credentials_2.json 등.
          비밀번호를 넣었고 '저장'이 켜져 있을 때만, naver_draft.py --login과 같은 방식으로 암호화)"""
        owner = self.naver_source_owner_var.get().strip()
        if not naver_runner.is_valid_owner(owner):
            messagebox.showwarning("확인", "깃허브 아이디를 올바르게 입력해주세요.\n(영문, 숫자, - 만 쓸 수 있습니다)")
            return

        # 계정 1·2·3번: 체크, 블로그 아이디, 저장소, 주제, 아이디·비밀번호
        save_cred = bool(self.naver_save_cred_var.get())
        enabled_flags = []
        account_updates = {}
        for slot, acc in self.naver_accounts.items():
            enabled = bool(acc["enabled_var"].get())
            blog_id = acc["blog_var"].get().strip()
            if (enabled or blog_id) and not naver_runner.is_valid_blog_id(blog_id):
                messagebox.showwarning("확인", f"{slot}번 계정의 블로그 아이디를 올바르게 입력해주세요.\n"
                                               "(blog.naver.com/ 뒤의 영문, 숫자, - _ 만 씁니다)")
                return
            repo = acc["repo_var"].get().strip()
            if (enabled or repo) and not naver_runner.is_valid_repo(repo):
                messagebox.showwarning("확인", f"{slot}번 계정의 저장소 이름을 올바르게 입력해주세요.\n"
                                               "(깃허브 아이디는 빼고, 영문, 숫자, - _ . 만 씁니다)")
                return
            if acc["pw_var"].get() and not acc["id_var"].get().strip():
                messagebox.showwarning("확인", f"{slot}번 계정의 네이버 아이디를 입력해주세요.")
                return
            acc["blog_var"].set(blog_id)
            enabled_flags.append(enabled)
            if blog_id or slot != 1:
                # 1번 블로그 아이디는 비워도 지우지 않는다 (naver_draft.py의 기본값 블로그로 바뀌지 않게)
                account_updates[naver_runner.blog_id_key(slot)] = blog_id
            acc["repo_var"].set(repo)
            topic = NAVER_TOPIC_LABELS.get(acc["topic_var"].get(), "")
            account_updates[naver_runner.repo_key(slot)] = f"{owner}/{repo}" if repo else ""
            account_updates[naver_runner.topic_key(slot)] = topic
        if not any(enabled_flags):
            messagebox.showwarning("확인", "글을 쓸 계정을 하나 이상 체크해주세요.")
            return
        typed_password = any(acc["pw_var"].get() for acc in self.naver_accounts.values())
        if typed_password and self.naver_runner.current_job() == naver_runner.JOB_LOGIN:
            messagebox.showinfo("확인", "네이버 로그인이 진행 중입니다. 끝난 뒤 다시 저장해주세요.")
            return
        max_articles = self._current_naver_max_articles()
        if max_articles is None:
            messagebox.showwarning(
                "확인", f"한번 실행시 글쓰는 수는 1~{NAVER_MAX_ARTICLES_LIMIT} 사이 숫자로 입력해주세요.")
            return

        failed = []
        done = []
        delay = self._current_naver_publish_delay()
        if naver_runner.save_naver_config({"publishDelayMinutes": int(delay), **account_updates}):
            for slot, acc in self.naver_accounts.items():
                blog_id = acc["blog_var"].get()
                mark = "글쓰기" if enabled_flags[slot - 1] else "쓰지 않음"
                repo = account_updates[naver_runner.repo_key(slot)]
                topic = account_updates[naver_runner.topic_key(slot)]
                done.append(f"{slot}번 계정: {mark}, 블로그 아이디 {blog_id or '(없음)'}, "
                            f"저장소 {repo or '(없음)'}" + (f" ({topic})" if topic else ""))
            names = {-1: "임시저장", 0: "즉시발행"}
            done.append(f"발행 옵션: {names.get(delay, f'예약저장 {delay}분')}")
        else:
            failed.append(f"저장소·발행 옵션·블로그 아이디 ({naver_runner.NAVER_CONFIG_PATH})")

        # 글 쓰는 방법, 확인 간격, 한번 실행시 글쓰는 수
        before = (self.naver_write_mode, self.naver_check_minutes)
        mode = self.naver_mode_var.get()
        if mode in NAVER_MODES:
            self.naver_write_mode = mode
        self.naver_check_minutes = self._current_naver_check_minutes()
        self.naver_max_articles = max_articles
        if self.naver_write_mode == NAVER_MODE_MANUAL:
            self.naver_active = False  # 수동은 켜 둘 것이 없다 (▶ 실행을 누를 때마다 한 번 쓴다)
        self._save_naver_mode_config()
        self._refresh_naver_mode_ui()
        if (self.naver_write_mode, self.naver_check_minutes) != before:
            self._schedule_naver_check()  # 방법이나 간격이 바뀌었을 때만 확인 타이머를 새로 건다
        done.append(f"네이버에 글 쓰는 방법: {self._naver_mode_text()}")
        done.append(f"한번 실행시 글쓰는 수: {self.naver_max_articles}개")

        # 탭 바탕색
        if self.naver_bg_pick != self.naver_bg_color:
            self.naver_bg_color = self.naver_bg_pick
            self._apply_naver_bg_color(self.naver_bg_color)
        cfg = config_manager.load_config()
        cfg["naver_tab_bg_color"] = self.naver_bg_color
        cfg["naver_accounts_enabled"] = enabled_flags
        config_manager.save_config(cfg)
        self.config_data = config_manager.load_config()
        done.append(f"탭 바탕색: {self._naver_bg_name(self.naver_bg_color)}")

        for slot, acc in self.naver_accounts.items():
            user_id = acc["id_var"].get().strip()
            password = acc["pw_var"].get()
            if password and save_cred:
                if naver_runner.save_credentials(user_id, password, slot):
                    done.append(f"{slot}번 계정 아이디, 비밀번호 (암호화 저장)")
                    acc["pw_var"].set("")
                else:
                    failed.append(f"{slot}번 계정 아이디, 비밀번호 (암호화 저장 실패)")
            elif password and not save_cred:
                done.append(f"{slot}번 계정 아이디, 비밀번호: '아이디, 비밀번호 저장'이 꺼져 있어 저장하지 않음")
        if not typed_password:
            done.append("네이버 아이디, 비밀번호: 비밀번호를 넣지 않아 그대로 둠")

        self._refresh_naver_saved_label()
        if naver_runner.source_repo_names() != self.external_repos:
            self._refresh_external_list()  # 저장소가 바뀌었으면 '외부에서 수정한 리스트'도 새로 받아온다
        for line in done:
            self._append_naver_log(f"[네이버작업] 설정 저장 — {line}")
        if failed:
            messagebox.showerror("저장 실패", "다음 설정을 저장하지 못했습니다.\n" + "\n".join(failed))
        else:
            messagebox.showinfo("저장 완료", "네이버작업 설정이 저장되었습니다.\n\n" + "\n".join(done))

    def _refresh_naver_saved_label(self):
        for slot, acc in self.naver_accounts.items():
            _saved_id, has_saved_password = naver_runner.saved_credential_info(slot)
            text = "저장된 비밀번호: 있음 (암호화)" if has_saved_password else "저장된 비밀번호: 없음"
            acc["saved_label"].config(text=text)

    @staticmethod
    def _naver_result_text(result) -> str:
        if result is None:
            return "아직 실행하지 않았습니다"
        if result["code"] is None:
            return f"{result['finished_at']} 실행하지 못함 (로그 확인)"
        if result["stopped"]:
            return f"{result['finished_at']} 중지됨 (종료 코드 {result['code']})"
        outcome = "정상" if result["code"] == 0 else "실패"
        return f"{result['finished_at']} 종료 코드 {result['code']} ({outcome})"

    def _refresh_naver_status(self):
        runner = self.naver_runner
        script = naver_runner.script_display_path()
        if naver_runner.script_exists():
            self.naver_script_label.config(text=f"실행 파일: {script} (있음)", foreground="")
        else:
            self.naver_script_label.config(text=f"실행 파일: {script}\n(없음 — 실행할 수 없습니다)", foreground="#c00")

        job = runner.current_job()
        lines = []
        if job == naver_runner.JOB_LOGIN:
            lines.append(f"지금 네이버 로그인 중 ({runner.started_at} 시작)")
        elif job == naver_runner.JOB_DRAFT:
            lines.append(f"지금 네이버에 글 쓰는 중 ({runner.started_at} 시작)")
        elif job == naver_runner.JOB_CLEAN:
            lines.append(f"지금 경험 문장 정리 중 ({runner.started_at} 시작)")
        if job and runner.has_pending():
            lines.append("끝나면 한 번 더 실행합니다")
        lines.extend(self._naver_next_actions())
        if lines:
            text = "상태: " + "\n".join(lines)
            color = "#c00" if job else "#0a6"
        elif self.naver_write_mode == NAVER_MODE_MANUAL:
            text, color = "상태: 중지 (수동 — 버튼을 누를 때만 씁니다)", "#666"
        elif not self.naver_active:
            text, color = "상태: 중지 (▶ 실행을 누르면 시작합니다)", "#666"
        else:
            text, color = "상태: 중지", "#666"
        if self.naver_state_label.cget("text") != text:
            self.naver_state_label.config(text=text, foreground=color, justify="left")

        # ▶ 실행 / ■ 실행 중지 버튼과 켜짐 표시
        if self.naver_active:
            run_text, run_color = f"켜짐: {self._naver_mode_text()}", "#0a6"
        elif job:
            run_text, run_color = "꺼짐 (지금 하는 작업만 진행 중)", "#c00"
        else:
            run_text, run_color = "꺼짐", "#666"
        if self.naver_run_state_label.cget("text") != run_text:
            self.naver_run_state_label.config(text=run_text, foreground=run_color)
        self.naver_run_button.state(["disabled"] if self.naver_active else ["!disabled"])
        self.naver_run_stop_button.state(
            ["!disabled"] if self.naver_active or job or runner.has_pending() else ["disabled"])

        # 로그인과 글 넣기는 같은 크롬 프로필을 쓰므로, 무언가 실행 중이면 로그인 버튼을 막는다.
        idle = job is None
        widgets = [self.naver_save_cred_check]
        for acc in self.naver_accounts.values():
            widgets += [acc["login_button"], acc["id_entry"], acc["pw_entry"]]
        for widget in widgets:
            widget.state(["!disabled"] if idle else ["disabled"])
        self.naver_login_done_button.state(
            ["!disabled"] if job == naver_runner.JOB_LOGIN else ["disabled"])
        self.naver_write_button.state(
            ["!disabled"] if idle and self.naver_write_mode == NAVER_MODE_MANUAL else ["disabled"])
        self.naver_write_stop_button.state(
            ["!disabled"] if job == naver_runner.JOB_DRAFT else ["disabled"])

        self.naver_result_label.config(
            text=f"마지막 네이버작업: {self._naver_result_text(runner.last_result)}")
        self.naver_login_result_label.config(
            text=f"마지막 로그인: {self._naver_result_text(runner.last_login_result)}")

        # 네이버 글쓰기가 끝나면 '외부에서 수정한 리스트'의 네이버 상태를 다시 표시한다.
        if (self._naver_prev_job == naver_runner.JOB_DRAFT and job != naver_runner.JOB_DRAFT
                and getattr(self, "external_posts", None)):
            self._fill_external_tree()

        # 로그인이 끝나면 입력했던 비밀번호를 화면에서 지우고 저장 상태를 다시 표시한다.
        if self._naver_prev_job == naver_runner.JOB_LOGIN and job != naver_runner.JOB_LOGIN:
            slot = runner.login_slot
            acc = self.naver_accounts.get(slot)
            if acc is not None:
                acc["pw_var"].set("")
                saved_id, _ = naver_runner.saved_credential_info(slot)
                if saved_id and not acc["id_var"].get().strip():
                    acc["id_var"].set(saved_id)
            self._refresh_naver_saved_label()
        self._naver_prev_job = job

    def _naver_next_actions(self) -> list:
        """네이버작업이 다음에 언제 실행되는지 (저장소 확인 간격)."""
        actions = []
        if getattr(self, "_naver_check_next_at", 0):
            actions.append(f"다음 깃허브 확인 {self._format_next_time(self._naver_check_next_at)}")
        elif self._naver_wait_run_end and self._naver_interval_on():
            actions.append(f"글쓰기가 끝나면 {self.naver_check_minutes}분 뒤에 다시 깃허브 확인")
        return actions

    def _poll_naver_status(self):
        # 깃허브 확인으로 시작한 글쓰기가 끝났으면, 그때부터 글쓰기 간격을 센다.
        if self._naver_wait_run_end and not self.naver_runner.is_running():
            self._naver_wait_run_end = False
            self._schedule_naver_check()
        self._refresh_naver_status()
        self._refresh_blog_edit_status()
        self.after(500, self._poll_naver_status)

    def _apply_naver_publish_to_ui(self, delay: int):
        """발행 방식 값(-1/0/분)을 라디오 버튼·드롭박스에 표시한다."""
        if delay > 0:
            self.naver_publish_mode_var.set("예약저장")
            self.naver_publish_minutes_combo.set(f"{delay}분")
        else:
            self.naver_publish_mode_var.set("즉시발행" if delay == 0 else "임시저장")
            if not self.naver_publish_minutes_combo.get():
                self.naver_publish_minutes_combo.set(f"{NAVER_RESERVE_MINUTES[0]}분")
        self._refresh_naver_publish_desc()

    def _current_naver_publish_delay(self) -> int:
        mode = self.naver_publish_mode_var.get()
        if mode == "즉시발행":
            return 0
        if mode == "예약저장":
            try:
                return max(1, int(self.naver_publish_minutes_combo.get().replace("분", "")))
            except ValueError:
                return NAVER_RESERVE_MINUTES[0]
        return -1

    def _refresh_naver_publish_desc(self):
        delay = self._current_naver_publish_delay()
        reserve = delay > 0
        self.naver_publish_minutes_combo.config(state="readonly" if reserve else "disabled")
        if delay < 0:
            text = "임시저장까지만 합니다. 발행은 네이버에서 직접 확인 후 누르세요."
        elif delay == 0:
            text = "글을 넣자마자 바로 발행합니다."
        else:
            text = (f"네이버 예약 발행: 지금 시각 + {delay}분을 10분 단위로 올린 시각으로\n"
                    "예약합니다 (예: 21:03 + 10분 → 21:20). 이후 발행은 네이버가 합니다.")
        self.naver_publish_desc_label.config(text=text)

    def _on_naver_write_clicked(self):
        """깃허브 업로드 없이 naver_draft.py만 실행한다. 오늘 깃허브 글 중 네이버에 안 쓴 글을
        가장 최근 것부터 네이버작업 탭의 '한번 실행시 글쓰는 수'만큼만 쓴다."""
        if not naver_runner.script_exists():
            messagebox.showwarning("확인", f"실행 파일이 없습니다.\n{naver_runner.SCRIPT_PATH}")
            return
        self.naver_runner.request_run("깃허브글 네이버에 글쓰기 버튼", limit=self.naver_max_articles)
        self._refresh_naver_status()

    def _on_naver_write_stop_clicked(self):
        self.naver_runner.stop(job=naver_runner.JOB_DRAFT)
        self._refresh_naver_status()

    def _on_naver_login_clicked(self, slot: int = 1):
        """그 계정(slot)의 크롬 프로필로 네이버 로그인을 한다."""
        if not naver_runner.script_exists():
            messagebox.showwarning("확인", f"실행 파일이 없습니다.\n{naver_runner.SCRIPT_PATH}")
            return
        acc = self.naver_accounts[slot]
        user_id = acc["id_var"].get().strip()
        password = acc["pw_var"].get()
        save = bool(self.naver_save_cred_var.get())
        if password and not user_id:
            messagebox.showwarning("확인", f"{slot}번 계정의 아이디를 입력해주세요.")
            return
        # 로그인 뒤 잠깐 들르는 블로그: 화면에 넣은 값이 올바르면 그것, 아니면 저장된 값
        blog_id = acc["blog_var"].get().strip()
        if not naver_runner.is_valid_blog_id(blog_id):
            blog_id = naver_runner.load_blog_id(slot)
        if slot != 1 and not blog_id:
            messagebox.showwarning("확인", f"{slot}번 계정의 블로그 아이디를 먼저 입력해주세요.")
            return
        _saved_id, has_saved_password = naver_runner.saved_credential_info(slot)
        if not save and has_saved_password:
            # naver_draft.py --login은 저장을 끄고 로그인하면 저장된 정보를 지운다.
            if not messagebox.askyesno(
                    "확인",
                    "'아이디, 비밀번호 저장'을 끄고 로그인하면\n"
                    f"{slot}번 계정의 저장된 아이디와 비밀번호가 삭제됩니다.\n"
                    "로그인이 풀렸을 때 자동으로 다시 로그인하지 못합니다.\n계속할까요?"):
                return
        if not self.naver_runner.request_login(user_id, password, save, slot=slot, blog_id=blog_id):
            messagebox.showinfo("확인", "네이버작업이 실행 중입니다. 끝난 뒤 다시 눌러주세요.")
            return
        self._refresh_naver_status()

    def _on_naver_login_done_clicked(self):
        if not self.naver_runner.send_login_done():
            self._append_naver_log("[네이버] 로그인이 진행 중이 아닙니다. 계정 그룹의 [로그인]부터 눌러주세요.")
        self._refresh_naver_status()

    def _on_github_uploaded(self, html_path: str):
        """깃허브 업로드에 성공한 글마다 스케줄러 스레드에서 불린다.
        업로드가 실패하거나 이미 올린 글이라 건너뛴 경우에는 불리지 않는다.
        네이버작업은 여기서 시작하지 않는다 (네이버작업 탭의 버튼으로만 움직인다)."""
        self.after(0, self._refresh_uploaded_list)
        self.after(0, self._check_repo_sizes)

    # ---------------------------------------------------------- 깃허브 저장소 용량 알림
    # 용량은 갑자기 늘지 않으므로 3일에 한 번만 확인한다 (마지막 확인 시각은 config.json의 github_size_checked_at)
    REPO_SIZE_CHECK_GAP_SEC = 3 * 24 * 60 * 60

    @staticmethod
    def _repos_to_watch() -> tuple[list, str]:
        """용량을 볼 저장소 ["아이디/저장소", ...]와 토큰. 깃허브 탭 업로드 저장소들과 네이버작업 탭 계정들의 저장소."""
        upload_cfg = config_manager.get_github_upload_config()
        owner = str(upload_cfg.get("owner", "")).strip()
        repos = [f"{owner}/{r.strip()}" for r in upload_cfg.get("repos", []) if owner and str(r).strip()]
        repos += naver_runner.source_repo_names()
        unique = []
        for name in repos:
            if name.lower() not in [u.lower() for u in unique]:
                unique.append(name)
        return unique, str(upload_cfg.get("token", "")).strip()

    def _check_repo_sizes(self):
        """마지막 확인에서 3일이 지났으면 저장소 용량을 별도 스레드에서 확인한다.
        결과는 _on_repo_sizes가 화면 스레드에서 처리한다."""
        if self._repo_size_checking:
            return
        try:
            last = float(config_manager.load_config().get("github_size_checked_at", 0) or 0)
        except (TypeError, ValueError):
            last = 0.0
        if time.time() - last < self.REPO_SIZE_CHECK_GAP_SEC:
            return
        repos, token = self._repos_to_watch()
        if not repos:
            return
        self._repo_size_checking = True

        def work():
            results = []
            for name in repos:
                try:
                    results.append((name, repo_size_monitor.fetch_repo_size_mb(name, token), ""))
                except Exception as e:  # noqa: BLE001 — 확인 실패는 다음에 다시 본다
                    results.append((name, None, type(e).__name__))
            self.after(0, lambda: self._on_repo_sizes(results))

        threading.Thread(target=work, daemon=True).start()

    def _on_repo_sizes(self, results: list):
        """확인한 용량을 로그에 남기고, 800MB·900MB 알림을 저장소마다 한 번씩만 띄운다."""
        self._repo_size_checking = False
        cfg = config_manager.load_config()
        state = dict(cfg.get("github_size_alerts") or {})
        alerts = []
        checked = False
        for name, size_mb, error in results:
            if size_mb is None:
                self._append_log(f"[깃허브] 저장소 용량 확인 실패: {name} ({error}) — 다음에 다시 확인합니다.")
                continue
            checked = True
            self._append_log(f"[깃허브] 저장소 용량: {name} 약 {size_mb:.0f}MB (3일마다 확인)")
            threshold = repo_size_monitor.update_alert_state(state, name, size_mb)
            if threshold:
                alerts.append((name, size_mb, threshold))
        if checked:  # 모두 실패했으면 확인 시각을 남기지 않아 다음에 켤 때·업로드 때 다시 확인한다
            cfg["github_size_alerts"] = state
            cfg["github_size_checked_at"] = int(time.time())
            config_manager.save_config(cfg)
            self.config_data = config_manager.load_config()
        for name, size_mb, threshold in alerts:
            self._append_log(f"[깃허브] ⚠ 저장소 용량 {threshold}MB 넘음: {name} 약 {size_mb:.0f}MB — 새 저장소로 바꿔 주세요.")
            messagebox.showwarning("깃허브 저장소 용량 알림",
                                   repo_size_monitor.alert_message(name, size_mb, threshold))

    # ---------------------------------------------------------- 깃허브 탭 로직
    def _load_github_upload_log(self) -> dict:
        return load_upload_log(GITHUB_UPLOAD_LOG_PATH)

    def _save_github_upload_log(self, uploaded_dict: dict):
        save_upload_log(GITHUB_UPLOAD_LOG_PATH, uploaded_dict)

    def _on_github_save_clicked(self):
        program_repos = {}
        names = {"program_push_repo": "푸시할 저장소", "program_release_repo": "릴리스할 저장소"}
        for key, entry in self.program_repo_entries.items():  # 배포용 exe에서는 비어 있어 저장값을 건드리지 않는다
            name = names[key]
            typed = entry.get().strip()
            repo = config_manager.parse_repo(typed) if typed else config_manager.DEFAULT_CONFIG[key]
            if not repo:
                messagebox.showwarning(
                    "확인", f"{name}를 '아이디/저장소' 형식으로 입력해주세요.\n(예: myid/news-bot)")
                return
            program_repos[key] = repo

        cfg = config_manager.load_config()
        cfg.update(program_repos)

        new_token = self.github_upload_token_entry.get().strip()
        if new_token:
            cfg["github_upload_token"] = new_token

        cfg["github_upload_owner"] = self.github_upload_owner_entry.get().strip()
        cfg["github_upload_repo1"] = self.github_upload_repo1_entry.get().strip()
        cfg["github_upload_repo2"] = self.github_upload_repo2_entry.get().strip()
        cfg["github_upload_repo3"] = self.github_upload_repo3_entry.get().strip()

        config_manager.save_config(cfg)
        self.config_data = config_manager.load_config()

        self._show_program_repos(self.config_data)
        self.github_upload_token_entry.delete(0, tk.END)
        self.github_upload_token_mask_label.config(
            text=f"현재 저장된 토큰: {config_manager.mask_key(self.config_data.get('github_upload_token', ''))}")

        self._refresh_naver_mode_ui()  # 업로드 저장소가 바뀌면 '업로드 후 진행'을 고를 수 있는지 달라진다
        self._append_log("[깃허브] 깃허브 설정 저장 완료.")
        messagebox.showinfo("저장 완료", "깃허브 설정이 저장되었습니다.")

    def _show_program_repos(self, cfg: dict):
        for key, entry in self.program_repo_entries.items():
            entry.delete(0, tk.END)
            entry.insert(0, cfg.get(key) or config_manager.DEFAULT_CONFIG[key])

    # ---------------------------------------------------------- 값 로딩/저장
    def _load_values_into_widgets(self):
        cfg = self.config_data
        text_model = cfg.get("text_ai_model", TEXT_MODELS[0])

        raw_image_model = cfg.get("image_ai_model", IMAGE_MODELS[0])
        if raw_image_model in IMAGE_MODELS:
            corrected_image_model = raw_image_model
        else:
            corrected_image_model = LEGACY_IMAGE_MODELS.get(raw_image_model, IMAGE_MODELS[0])

        if corrected_image_model != raw_image_model:
            fixed_cfg = config_manager.load_config()
            fixed_cfg["image_ai_model"] = corrected_image_model
            config_manager.save_config(fixed_cfg)
            self.config_data = config_manager.load_config()
            cfg = self.config_data
            self._log_after_ui_ready = getattr(self, "_log_after_ui_ready", [])
            self._log_after_ui_ready.append(
                f"[설정] 이미지 모델 저장값이 인식할 수 없는 값('{raw_image_model}')이라 "
                f"'{corrected_image_model}'(으)로 자동 교정하여 config.json에 다시 저장했습니다."
            )

        self.text_model_combo.set(text_model if text_model in TEXT_MODELS else TEXT_MODELS[0])
        self.image_model_combo.set(corrected_image_model)
        exposure = cfg.get("exposure_strategy", "홈판")
        self.exposure_strategy_var.set(exposure if exposure in [s[0] for s in EXPOSURE_STRATEGIES] else "홈판")
        self.design_style_var.set(cfg.get("design_style", DESIGN_STYLES[0][0]))
        self.blog_style_var.set(cfg.get("blog_style", "정보성"))
        self.image_style_var.set(cfg.get("image_style", "실사"))
        self.news_category_combo.set(cfg.get("news_category", NEWS_CATEGORIES[0]))
        source = cfg.get("news_source", NEWS_SOURCES[0])
        self.news_source_var.set(source if source in NEWS_SOURCES else NEWS_SOURCES[0])
        google_menu = cfg.get("google_trend_menu", GOOGLE_TREND_MENUS[0])
        self.google_menu_combo.set(google_menu if google_menu in GOOGLE_TREND_MENUS else GOOGLE_TREND_MENUS[0])
        self._on_news_source_changed()
        self._refresh_manual_status()
        self._refresh_brand_link_status()
        self.hour_combo.set(str(cfg.get("schedule_hour", 1)))
        self.minute_combo.set(f"{int(cfg.get('schedule_minute', 0)):02d}")
        self.delay_entry.insert(0, str(cfg.get("api_call_delay_sec", 8)))
        self.max_articles_entry.insert(0, str(cfg.get("max_articles_per_cycle", 3)))
        self.shutdown_hours_spin.set(str(cfg.get("auto_shutdown_hours", 1)))
        self.shutdown_minutes_spin.set(str(cfg.get("auto_shutdown_minutes", 0)))

        self.text_api_mask_label.config(
            text=f"현재 저장된 키: {config_manager.mask_key(cfg.get('text_ai_api_key',''))}")
        self.image_api_mask_label.config(
            text=f"현재 저장된 키: {config_manager.mask_key(cfg.get('image_ai_api_key',''))}")

        self.github_upload_owner_entry.insert(0, cfg.get("github_upload_owner", ""))
        self.github_upload_repo1_entry.insert(0, cfg.get("github_upload_repo1", ""))
        self.github_upload_repo2_entry.insert(0, cfg.get("github_upload_repo2", ""))
        self.github_upload_repo3_entry.insert(0, cfg.get("github_upload_repo3", ""))
        self._show_program_repos(cfg)
        self.github_upload_token_mask_label.config(
            text=f"현재 저장된 토큰: {config_manager.mask_key(cfg.get('github_upload_token', ''))}")

        for msg in getattr(self, "_log_after_ui_ready", []):
            self._append_log(msg)
        self._log_after_ui_ready = []

    def _get_current_config(self) -> dict:
        return config_manager.load_config()

    def _on_api_save_clicked(self):
        new_text_key = self.text_api_entry.get().strip()
        new_image_key = self.image_api_entry.get().strip()

        cfg = config_manager.load_config()
        if new_text_key:
            cfg["text_ai_api_key"] = new_text_key
        if new_image_key:
            cfg["image_ai_api_key"] = new_image_key

        cfg["text_ai_model"] = self.text_model_combo.get()
        cfg["image_ai_model"] = self.image_model_combo.get()

        config_manager.save_config(cfg)
        self.config_data = config_manager.load_config()

        self.text_api_entry.delete(0, tk.END)
        self.image_api_entry.delete(0, tk.END)
        self.text_api_mask_label.config(
            text=f"현재 저장된 키: {config_manager.mask_key(self.config_data.get('text_ai_api_key',''))}")
        self.image_api_mask_label.config(
            text=f"현재 저장된 키: {config_manager.mask_key(self.config_data.get('image_ai_api_key',''))}")

        self._append_log("[API설정] 저장 완료.")
        messagebox.showinfo("저장 완료", "API 설정이 저장되었습니다.")

    def _on_save_clicked(self):
        cfg = config_manager.load_config()
        cfg["exposure_strategy"] = self.exposure_strategy_var.get()
        cfg["design_style"] = self.design_style_var.get()
        cfg["blog_style"] = self.blog_style_var.get()
        cfg["image_style"] = self.image_style_var.get()
        cfg["news_category"] = self.news_category_combo.get()
        cfg["news_source"] = self.news_source_var.get()
        cfg["google_trend_menu"] = self.google_menu_combo.get()
        cfg["schedule_hour"] = int(self.hour_combo.get() or 0)
        cfg["schedule_minute"] = int(self.minute_combo.get() or 0)

        try:
            cfg["api_call_delay_sec"] = int(self.delay_entry.get())
            cfg["max_articles_per_cycle"] = int(self.max_articles_entry.get())
        except ValueError:
            messagebox.showerror("입력 오류", "딜레이(초)와 한번 실행시 글쓰는 수는 숫자로 입력해주세요.")
            return

        config_manager.save_config(cfg)
        self.config_data = config_manager.load_config()

        self._append_log("[설정] 저장 완료.")
        messagebox.showinfo("저장 완료", "설정이 저장되었습니다.")

    # ---------------------------------------------------------- 실행/중지/관리자모드
    def _on_run_clicked(self):
        cfg = config_manager.load_config()
        if not cfg.get("text_ai_api_key"):
            messagebox.showwarning("확인", "뉴스 재작성 AI API 키를 먼저 저장해주세요.")
            return
        if cfg.get("news_source") == "직접입력" and not (cfg.get("manual_article_text", "") or "").strip():
            messagebox.showwarning("확인", "'직접입력' 버튼을 눌러 사용할 원본 글을 먼저 저장해주세요.")
            return
        # 실행 시작 = 글 생성·깃허브 업로드. 네이버작업은 네이버작업 탭 ▶ 실행으로 따로 켠다.
        self.scheduler.start()
        self._refresh_run_status()

    def _on_stop_clicked(self):
        # 실행 중지 = 글 생성·업로드만 멈춘다. 네이버작업은 네이버작업 탭 ■ 실행 중지로 멈춘다.
        self.scheduler.stop()
        self._refresh_run_status()

    def _get_db(self):
        """깃허브 DB 접속 객체를 생성하여 반환합니다."""
        cfg = get_github_auth_config()
        if not cfg.get("owner") or not cfg.get("token") or not cfg.get("repo"):
            messagebox.showerror("설정 오류", "깃허브 로그인 DB 설정이 없습니다.\nconfig.json의 github_login_* 항목을 확인하세요.")
            return None
        return GitHubDB(owner=cfg['owner'], repo=cfg['repo'], token=cfg['token'])

    def _on_admin_clicked(self):
        """관리자모드 버튼 클릭 시 팝업창을 띄우고 DB 인증을 거쳐 관리자 웹페이지를 엽니다."""
        AdminLoginDialog(self, self._get_db)

    # ---------------------------------------------------------- 블로그글 수정 탭
    def _build_blog_edit_panel(self, parent):
        """이미 발행된 네이버 글을 고치는 메뉴들. 메뉴마다 앞의 체크박스로 적용할지 정한다."""
        _, scroll_frame = self._build_scrollable_panel(parent)
        box = ttk.Frame(scroll_frame, padding=12)
        box.pack(fill="both", expand=True)
        ttk.Label(
            box,
            text="이미 발행된 네이버 글을 고칩니다. 체크한 메뉴만 적용합니다. "
                 "네이버작업 탭 ②에서 체크해 저장한 계정의 블로그가 대상입니다.",
            foreground="#666",
            justify="left",
            wraplength=NAVER_DESC_WRAP + 22,
        ).pack(anchor="w", pady=(0, 10))

        # 메뉴: 경험 문장 정리 (naver_draft.py --clean-experience)
        cfg = config_manager.load_config()
        self.blog_edit_exp_var = tk.BooleanVar(value=bool(cfg.get("blog_edit_experience_enabled")))
        check = ttk.Checkbutton(box, text="경험 문장 정리", variable=self.blog_edit_exp_var)
        exp_box = ttk.LabelFrame(box, labelwidget=check, padding=10)
        exp_box.pack(fill="x", pady=6)
        ttk.Label(
            exp_box,
            text="체크한 기간·목록 파일의 글에서, 지어낸 경험 문장만 지우고 저장합니다. 둘 다 체크하면 합쳐서 고칩니다.",
            foreground="#666",
            justify="left",
            wraplength=NAVER_DESC_WRAP + 22,
        ).pack(anchor="w", pady=(0, 6))
        # 고칠 글: 기간(그 기간에 발행된 글 전부)과 목록 파일. 둘 다 체크하면 합친다
        today = datetime.now()
        month_end = (today.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        self.blog_edit_use_period_var = tk.BooleanVar(value=bool(cfg.get("blog_edit_experience_use_period")))
        self.blog_edit_use_list_var = tk.BooleanVar(value=bool(cfg.get("blog_edit_experience_use_list")))
        self.blog_edit_from_var = tk.StringVar(
            value=cfg.get("blog_edit_experience_from") or today.strftime("%Y-%m-01"))
        self.blog_edit_to_var = tk.StringVar(
            value=cfg.get("blog_edit_experience_to") or month_end.strftime("%Y-%m-%d"))
        period_row = ttk.Frame(exp_box)
        period_row.pack(fill="x", pady=2)
        ttk.Checkbutton(period_row, text="기간", width=9,
                        variable=self.blog_edit_use_period_var).pack(side="left")
        ttk.Entry(period_row, textvariable=self.blog_edit_from_var, width=11).pack(side="left")
        ttk.Label(period_row, text="~").pack(side="left", padx=4)
        ttk.Entry(period_row, textvariable=self.blog_edit_to_var, width=11).pack(side="left")
        ttk.Label(period_row, text="예: 2026-12-01", foreground="#666").pack(side="left", padx=(6, 0))
        file_row = ttk.Frame(exp_box)
        file_row.pack(fill="x", pady=2)
        ttk.Checkbutton(file_row, text="목록 파일", width=9,
                        variable=self.blog_edit_use_list_var).pack(side="left")
        saved_list = str(cfg.get("blog_edit_experience_list") or "")
        if not saved_list and os.path.isfile(naver_runner.CLEAN_LIST_PATH):
            saved_list = naver_runner.CLEAN_LIST_PATH
        self.blog_edit_list_var = tk.StringVar(value=saved_list)
        ttk.Entry(file_row, textvariable=self.blog_edit_list_var, state="readonly").pack(
            side="left", fill="x", expand=True)
        ttk.Button(file_row, text="찾기...", width=7, command=self._on_blog_edit_pick_list).pack(
            side="left", padx=(6, 0))
        ttk.Separator(exp_box).pack(fill="x", pady=6)
        action = cfg.get("blog_edit_experience_action")
        self.blog_edit_action_var = tk.StringVar(
            value=action if action in naver_runner.CLEAN_NAMES else naver_runner.CLEAN_CHECK)
        for value, desc in (
            (naver_runner.CLEAN_CHECK, "지울 문장을 로그로 보여 주기만 함"),
            (naver_runner.CLEAN_ONE, "1편을 고쳐 저장하고 멈춤"),
            (naver_runner.CLEAN_ALL, "해당하는 글을 모두 고쳐 저장"),
        ):
            ttk.Radiobutton(exp_box, text=f"{naver_runner.CLEAN_NAMES[value]} — {desc}", value=value,
                            variable=self.blog_edit_action_var).pack(anchor="w", pady=1)

        ttk.Button(box, text="💾 설정 저장", command=self._on_blog_edit_save_clicked).pack(
            fill="x", pady=(12, 0))
        run_row = ttk.Frame(box)
        run_row.pack(fill="x", pady=(8, 0))
        self.blog_edit_run_button = ttk.Button(
            run_row, text="▶ 실행", command=self._on_blog_edit_run_clicked)
        self.blog_edit_run_button.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.blog_edit_stop_button = ttk.Button(
            run_row, text="■ 정지", command=self._on_blog_edit_stop_clicked)
        self.blog_edit_stop_button.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self.blog_edit_state_label = ttk.Label(box, text="", justify="left")
        self.blog_edit_state_label.pack(anchor="w", pady=(6, 0))
        ttk.Label(
            box,
            text="바꾼 내용은 [설정 저장]을 눌러야 적용됩니다. [실행]은 저장된 설정으로 한 번 실행합니다.",
            foreground="#666",
            justify="left",
            wraplength=NAVER_DESC_WRAP + 22,
        ).pack(anchor="w", pady=(4, 0))
        self._refresh_blog_edit_status()

    def _on_blog_edit_pick_list(self):
        path = filedialog.askopenfilename(
            parent=self, title="경험 문장 정리 목록 파일", filetypes=[("목록 파일 (JSON)", "*.json")])
        if path:
            self.blog_edit_list_var.set(path)
            self.blog_edit_use_list_var.set(True)

    def _blog_edit_screen_values(self) -> dict:
        """블로그글 수정 탭 화면의 값 (config.json에 저장하는 모양)."""
        return {
            "blog_edit_experience_enabled": bool(self.blog_edit_exp_var.get()),
            "blog_edit_experience_use_period": bool(self.blog_edit_use_period_var.get()),
            "blog_edit_experience_use_list": bool(self.blog_edit_use_list_var.get()),
            "blog_edit_experience_from": self.blog_edit_from_var.get().strip(),
            "blog_edit_experience_to": self.blog_edit_to_var.get().strip(),
            "blog_edit_experience_list": self.blog_edit_list_var.get(),
            "blog_edit_experience_action": self.blog_edit_action_var.get(),
        }

    @staticmethod
    def _blog_edit_target_error(values: dict) -> str:
        """고칠 글(기간·목록 파일) 설정이 잘못됐으면 안내 글, 맞으면 ""."""
        use_period = values["blog_edit_experience_use_period"]
        use_list = values["blog_edit_experience_use_list"]
        if not use_period and not use_list:
            return "기간과 목록 파일 중 하나 이상을 체크해 주세요."
        if use_list and not os.path.isfile(values["blog_edit_experience_list"]):
            return "[찾기...]를 눌러 정리할 글 목록 파일(JSON)을 골라 주세요."
        if not use_period:
            return ""
        try:
            start, end = (datetime.strptime(values[f"blog_edit_experience_{key}"], "%Y-%m-%d")
                          for key in ("from", "to"))
        except ValueError:
            return "기간을 2026-12-01 처럼 입력해 주세요."
        return "시작 날짜가 끝 날짜보다 늦습니다." if start > end else ""

    def _on_blog_edit_save_clicked(self):
        """블로그글 수정 탭의 설정을 config.json에 저장한다."""
        values = self._blog_edit_screen_values()
        enabled = values["blog_edit_experience_enabled"]
        error = self._blog_edit_target_error(values)
        if enabled and error:
            messagebox.showwarning("확인", error)
            return
        cfg = config_manager.load_config()
        cfg.update(values)
        config_manager.save_config(cfg)
        self.config_data = config_manager.load_config()
        if not enabled:
            text = "경험 문장 정리: 적용 안 함"
        else:
            where = " + ".join(
                ([f"{values['blog_edit_experience_from']} ~ {values['blog_edit_experience_to']}"]
                 if values["blog_edit_experience_use_period"] else [])
                + (["목록 파일"] if values["blog_edit_experience_use_list"] else []))
            text = (f"경험 문장 정리: {where}, "
                    f"{naver_runner.CLEAN_NAMES[values['blog_edit_experience_action']]}")
        self._append_naver_log(f"[블로그글 수정] 설정 저장 — {text}")
        messagebox.showinfo("저장 완료", f"블로그글 수정 설정이 저장되었습니다.\n\n{text}")

    def _on_blog_edit_run_clicked(self):
        """▶ 실행: 저장된 설정으로 체크한 메뉴를 한 번 실행한다 (화면에서 바꾸고 저장 안 한 값은 쓰지 않는다)."""
        cfg = config_manager.load_config()
        values = self._blog_edit_screen_values()
        if not cfg.get("blog_edit_experience_enabled") and not values["blog_edit_experience_enabled"]:
            messagebox.showwarning("확인", "적용할 메뉴를 체크하고 [설정 저장]을 눌러 주세요.")
            return
        if any(cfg.get(key) != value for key, value in values.items()):
            messagebox.showwarning("확인", "바꾼 설정이 아직 저장되지 않았습니다.\n[설정 저장]을 누른 뒤 실행해 주세요.")
            return
        error = self._blog_edit_target_error(values)
        if error:
            messagebox.showwarning("확인", error)
            return
        action = values["blog_edit_experience_action"]
        if action == naver_runner.CLEAN_ALL and naver_runner.cleaned_count() == 0:
            messagebox.showwarning(
                "확인", "먼저 '1편만 수정'으로 저장하고 실행해서, 블로그에서 결과를 확인해 주세요.")
            return
        if action != naver_runner.CLEAN_CHECK:
            count = "1편" if action == naver_runner.CLEAN_ONE else "전부(해당하는 글 모두)"
            if not messagebox.askyesno(
                "발행된 글 수정",
                f"블로그에 발행된 글 {count}에서 경험 문장을 지우고 바로 저장합니다.\n"
                "지울 문장은 '확인만'으로 실행하면 로그에서 볼 수 있습니다. 진행할까요?",
            ):
                return
        if not self.naver_runner.request_clean(naver_runner.clean_target_args(
                (values["blog_edit_experience_from"], values["blog_edit_experience_to"])
                if values["blog_edit_experience_use_period"] else None,
                values["blog_edit_experience_list"] if values["blog_edit_experience_use_list"] else ""), action):
            messagebox.showwarning("확인", "다른 네이버작업이 실행 중입니다. 끝난 뒤 다시 눌러 주세요.")
        self._refresh_blog_edit_status()

    def _on_blog_edit_stop_clicked(self):
        self.naver_runner.stop(job=naver_runner.JOB_CLEAN)
        self._refresh_blog_edit_status()

    def _refresh_blog_edit_status(self):
        runner = self.naver_runner
        job = runner.current_job()
        if job == naver_runner.JOB_CLEAN:
            text, color = f"상태: 실행 중 ({runner.started_at} 시작)", "#c00"
        elif job:
            text, color = "상태: 네이버작업 탭의 작업이 끝나면 실행할 수 있습니다", "#666"
        else:
            text, color = f"마지막 실행: {self._naver_result_text(runner.last_clean_result)}", "#666"
        self.blog_edit_state_label.config(text=text, foreground=color)
        self.blog_edit_run_button.state(["disabled"] if job else ["!disabled"])
        self.blog_edit_stop_button.state(
            ["!disabled"] if job == naver_runner.JOB_CLEAN else ["disabled"])

    # ---------------------------------------------------------- 로그 처리
    def _log_from_thread(self, message: str):
        self.log_queue.put(message)

    def _naver_log_from_thread(self, message: str):
        """네이버작업 로그 (naver_runner가 아무 스레드에서나 부른다)."""
        self.naver_log_queue.put(message)

    def _poll_log_queue(self):
        for q, append in ((self.log_queue, self._append_log),
                          (self.naver_log_queue, self._append_naver_log)):
            try:
                while True:
                    append(q.get_nowait())
            except queue.Empty:
                pass
        self.after(200, self._poll_log_queue)

    @staticmethod
    def _append_to(widget, message: str):
        widget.configure(state="normal")
        widget.insert(tk.END, message + "\n")
        widget.see(tk.END)
        widget.configure(state="disabled")

    def _append_log(self, message: str):
        self._append_to(self.log_text, message)

    def _append_naver_log(self, message: str):
        self._append_to(self.naver_log_text, message)


if __name__ == "__main__":
    from main import ensure_directories

    ensure_directories()

    def on_login_success(username: str = ""):
        app = MainApp(login_user=username)
        app.mainloop()

    from login_window import LoginWindow
    login = LoginWindow(on_login_success)
    login.mainloop()