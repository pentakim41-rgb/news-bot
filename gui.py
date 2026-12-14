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
import queue
import time
import webbrowser
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox, filedialog

import auto_shutdown
import config_manager
import html_builder
import message_board
import naver_runner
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
MESSAGE_BOARD_APP_NAME = "네이트뉴스AI블로그"  # 메세지 게시판에 '어느 프로그램에서 온 글인지' 표시되는 이름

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

# 네이버작업 탭 '저장소 확인 간격'(분). 0은 사용 안 함.
NAVER_CHECK_MINUTES = [10, 20, 30, 40, 50, 60]
NAVER_CHECK_OFF = "사용 안 함"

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
        self.title("네이트 뉴스 AI 블로그 자동 생성기")
        self.login_user = login_user  # 메세지 게시판 글쓰기 이름 칸에 미리 넣을 로그인 아이디

        self.config_data = config_manager.load_config()
        self.log_queue = queue.Queue()

        # 네이버작업: 깃허브 업로드 성공 후 naver_draft.py 실행 (스케줄러 스레드에서도 읽으므로 일반 bool로 둔다)
        self.naver_runner = naver_runner.NaverDraftRunner(
            log=self._log_from_thread,
            # 오늘 깃허브 글 목록을 읽을 때 업로드 토큰을 쓴다 (없으면 토큰 없이 읽는다)
            get_github_token=lambda: config_manager.get_github_upload_config().get("token", ""),
        )
        self.naver_auto_run = bool(self.config_data.get("naver_auto_run_after_upload", True))
        # 설정 탭 ▶ 실행 시작으로 켜지고 ■ 실행 중지로 꺼진다. 꺼져 있으면 업로드 후 네이버작업을 하지 않는다.
        self.naver_chain_active = False

        # 저장된 창 크기가 있으면 그 크기로, 없으면 기본값으로 시작
        saved_geometry = self.config_data.get("window_geometry", "1200x900")
        self.geometry(saved_geometry)
        self.minsize(1000, 900)

        self._build_layout()
        self._load_values_into_widgets()
        self.after_idle(self._apply_pane_ratio)

        self.scheduler = NewsScheduler(
            get_config_func=self._get_current_config,
            log=self._log_from_thread,
            on_github_uploaded=self._on_github_uploaded,
            on_cycle_done=self._on_cycle_done,
        )

        self.after(200, self._poll_log_queue)
        self.after(500, self._poll_naver_status)
        self.after(0, self._poll_shutdown_status)

        # 창을 닫을 때 현재 크기를 저장
        self.protocol("WM_DELETE_WINDOW", self._on_close)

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
        settings_notebook.add(settings_tab, text="⚙ 설정")
        settings_notebook.add(api_tab, text="🔑 API설정")
        settings_notebook.add(github_tab, text="🐙 깃허브")
        settings_notebook.add(uploaded_tab, text="📋 업로드된 글")
        settings_notebook.add(naver_tab, text="네이버작업")
        settings_notebook.select(settings_tab)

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

        self.status_label = ttk.Label(scroll_frame, text="상태: 대기 중", foreground="#0a6")
        self.status_label.pack(anchor="w", pady=(4, 0))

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

    def _poll_shutdown_status(self):
        self._refresh_shutdown_status()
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
        ttk.Label(parent, text="실시간 로그", font=("", 12, "bold")).pack(anchor="w")
        self.log_text = scrolledtext.ScrolledText(parent, state="disabled", wrap="word", font=("Consolas", 10))
        self.log_text.pack(fill="both", expand=True, pady=(6, 0))

    def _build_github_panel(self, parent):
        box = ttk.Frame(parent, padding=12)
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

        btn_box = ttk.Frame(box, padding=(0, 12))
        btn_box.pack(fill="x")
        ttk.Button(btn_box, text="💾 업로드 설정 저장", command=self._on_github_save_clicked).pack(fill="x", pady=4)

    def _build_uploaded_list_panel(self, parent):
        box = ttk.Frame(parent, padding=12)
        box.pack(fill="both", expand=True)

        ttk.Label(
            box,
            text="이 PC에서 생성하여 GitHub에 업로드한 글만 표시됩니다.\n"
                 "항목을 더블클릭하면 브라우저로 바로 열립니다.\n"
                 "(열린 화면에서 전체 선택 후 복사해서 블로그에 붙여넣으세요)",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(0, 8))

        columns = ("title", "repo", "uploaded_at")
        self.uploaded_tree = ttk.Treeview(box, columns=columns, show="headings", height=20)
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
            text="설정 탭의 ▶ 실행 시작을 누르면 설정한 간격마다 깃허브에 글을 올리고,\n"
                 "그 사이클이 끝나면 이번에 올린 글을 네이버 블로그에 씁니다\n"
                 "(naver_draft.py). ■ 실행 중지는 둘 다 멈춥니다.\n"
                 "진행 기록과 종료 코드는 오른쪽 실시간 로그에\n"
                 "[네이버]로 표시됩니다.",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(0, 10))

        # ① 글을 가져올 깃허브 저장소 — naver-draft-automation/config.json의 repo ("아이디/저장소").
        # 깃허브 탭의 업로드 저장소와 따로 정할 수 있다. 토큰은 깃허브 탭의 업로드 토큰을 같이 쓴다.
        source_box = ttk.LabelFrame(box, text="① 글 가져올 깃허브 저장소", padding=10)
        source_box.pack(fill="x", pady=6)
        ttk.Label(
            source_box,
            text="네이버에 쓸 글을 이 저장소의 posts 폴더에서 가져옵니다.\n"
                 "깃허브 탭에서 글을 올리는 저장소와 달라도 됩니다.\n"
                 "토큰은 깃허브 탭의 업로드 토큰을 같이 씁니다.",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(0, 6))
        source_owner, source_repo = naver_runner.load_source_repo()
        owner_row = ttk.Frame(source_box)
        owner_row.pack(fill="x", pady=2)
        ttk.Label(owner_row, text="깃허브 아이디", width=12).pack(side="left")
        self.naver_source_owner_var = tk.StringVar(value=source_owner)
        ttk.Entry(owner_row, textvariable=self.naver_source_owner_var).pack(side="left", fill="x", expand=True)
        repo_row = ttk.Frame(source_box)
        repo_row.pack(fill="x", pady=2)
        ttk.Label(repo_row, text="저장소 이름", width=12).pack(side="left")
        self.naver_source_repo_var = tk.StringVar(value=source_repo)
        ttk.Entry(repo_row, textvariable=self.naver_source_repo_var).pack(side="left", fill="x", expand=True)
        self.naver_source_label = ttk.Label(source_box, text="", foreground="#666", justify="left")
        self.naver_source_label.pack(anchor="w", pady=(4, 0))
        self._refresh_naver_source_label()

        # 정한 간격마다 이 저장소를 확인해, 네이버에 안 쓴 오늘 글이 있으면 쓴다.
        check_row = ttk.Frame(source_box)
        check_row.pack(fill="x", pady=(8, 0))
        ttk.Label(check_row, text="확인 간격", width=12).pack(side="left")
        self.naver_check_combo = ttk.Combobox(
            check_row, state="readonly", width=10,
            values=[NAVER_CHECK_OFF] + [f"{m}분" for m in NAVER_CHECK_MINUTES])
        self.naver_check_combo.pack(side="left")
        self.naver_check_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_naver_check_changed())
        ttk.Label(check_row, text="마다 확인").pack(side="left", padx=(4, 0))
        self.naver_check_label = ttk.Label(source_box, text="", foreground="#666", justify="left")
        self.naver_check_label.pack(anchor="w", pady=(4, 0))
        self._naver_check_after_id = None
        self._naver_check_next_at = 0.0
        saved_minutes = self.config_data.get("naver_source_check_minutes", 0)
        self.naver_check_combo.set(
            f"{saved_minutes}분" if saved_minutes in NAVER_CHECK_MINUTES else NAVER_CHECK_OFF)
        self._schedule_naver_check()

        # ② 네이버 로그인 — naver_draft.py --login 실행 (naver-draft-automation의 시작하기.bat과 같은 방식)
        saved_id, _has_saved_password = naver_runner.saved_credential_info()
        login_box = ttk.LabelFrame(box, text="② 네이버 로그인", padding=10)
        login_box.pack(fill="x", pady=6)
        ttk.Label(
            login_box,
            text="처음 한 번, 또는 로그인이 풀렸을 때만 하면 됩니다.\n"
                 "비밀번호를 비워두면 열리는 크롬에서 직접 로그인합니다.",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(0, 6))

        id_row = ttk.Frame(login_box)
        id_row.pack(fill="x", pady=2)
        ttk.Label(id_row, text="아이디", width=8).pack(side="left")
        self.naver_id_var = tk.StringVar(value=saved_id)
        self.naver_id_entry = ttk.Entry(id_row, textvariable=self.naver_id_var)
        self.naver_id_entry.pack(side="left", fill="x", expand=True)

        pw_row = ttk.Frame(login_box)
        pw_row.pack(fill="x", pady=2)
        ttk.Label(pw_row, text="비밀번호", width=8).pack(side="left")
        # 비밀번호는 화면 변수에만 잠깐 두고 config.json에는 저장하지 않는다.
        self.naver_pw_var = tk.StringVar()
        self.naver_pw_entry = ttk.Entry(pw_row, textvariable=self.naver_pw_var, show="*")
        self.naver_pw_entry.pack(side="left", fill="x", expand=True)

        # 기본은 켬: 저장해 두어야 로그인이 풀렸을 때 naver_draft.py가 스스로 다시 로그인한다.
        self.naver_save_cred_var = tk.BooleanVar(value=True)
        self.naver_save_cred_check = ttk.Checkbutton(
            login_box, text="아이디, 비밀번호 저장", variable=self.naver_save_cred_var)
        self.naver_save_cred_check.pack(anchor="w", pady=(4, 0))
        self.naver_saved_pw_label = ttk.Label(login_box, text="", foreground="#666", justify="left")
        self.naver_saved_pw_label.pack(anchor="w")

        login_btn_row = ttk.Frame(login_box)
        login_btn_row.pack(fill="x", pady=(6, 0))
        self.naver_login_button = ttk.Button(
            login_btn_row, text="네이버 로그인", command=self._on_naver_login_clicked)
        self.naver_login_button.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.naver_login_done_button = ttk.Button(
            login_btn_row, text="로그인 완료", command=self._on_naver_login_done_clicked)
        self.naver_login_done_button.pack(side="left", fill="x", expand=True, padx=(4, 0))
        ttk.Label(
            login_box,
            text="자동 로그인이 안 되거나 보안 확인이 뜨면, 열린 크롬에서\n"
                 "직접 마친 뒤 [로그인 완료]를 누르세요.\n"
                 "'로그인 상태 유지'는 꼭 체크해 주세요.",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(6, 0))
        self._refresh_naver_saved_label()

        auto_box = ttk.LabelFrame(box, text="③ 이어서 진행", padding=10)
        auto_box.pack(fill="x", pady=6)
        self.naver_auto_var = tk.BooleanVar(value=self.naver_auto_run)
        ttk.Checkbutton(
            auto_box,
            text="깃허브 업로드 성공 후 네이버작업까지 진행",
            variable=self.naver_auto_var,
            command=self._on_naver_auto_toggled,
        ).pack(anchor="w")

        # 깃허브에는 올라갔지만 네이버에는 아직 안 쓴 글을 따로 쓰는 버튼 (깃허브 업로드 없이 naver_draft.py만 실행)
        write_row = ttk.Frame(auto_box)
        write_row.pack(fill="x", pady=(8, 0))
        self.naver_write_button = ttk.Button(
            write_row, text="깃허브글 네이버에 글쓰기", command=self._on_naver_write_clicked)
        self.naver_write_button.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.naver_write_stop_button = ttk.Button(
            write_row, text="중지", command=self._on_naver_write_stop_clicked)
        self.naver_write_stop_button.pack(side="left", fill="x", expand=True, padx=(4, 0))
        ttk.Label(
            auto_box,
            text="오늘 깃허브에 올라간 글 중 가장 최근 것부터, 네이버에 안 쓴 글을\n"
                 "'한번 실행시 글쓰는 수'만큼만 씁니다. 더 오래된 안 쓴 글은 쓰지 않습니다.\n"
                 "(위 체크를 꺼 두어 네이버에 못 쓴 글을 이어서 쓸 때 사용)",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(4, 0))

        # 네이버 발행 옵션 — naver-draft-automation/config.json의 publishDelayMinutes
        # (시작하기.bat 화면과 같은 설정. -1=임시저장, 0=즉시 발행, 1 이상=그만큼 뒤 발행)
        ttk.Separator(auto_box).pack(fill="x", pady=(10, 6))
        ttk.Label(auto_box, text="네이버글 발행 옵션").pack(anchor="w")
        publish_row = ttk.Frame(auto_box)
        publish_row.pack(fill="x", pady=(4, 0))
        self.naver_publish_mode_var = tk.StringVar()
        self.naver_publish_radios = []
        for label in ("즉시발행", "임시저장", "예약저장"):
            radio = ttk.Radiobutton(publish_row, text=label, value=label,
                                    variable=self.naver_publish_mode_var,
                                    command=self._on_naver_publish_changed)
            radio.pack(side="left", padx=(0, 10))
            self.naver_publish_radios.append(radio)
        self.naver_publish_minutes_combo = ttk.Combobox(
            publish_row, state="readonly", width=6,
            values=[f"{m}분" for m in NAVER_RESERVE_MINUTES])
        self.naver_publish_minutes_combo.pack(side="left")
        self.naver_publish_minutes_combo.bind(
            "<<ComboboxSelected>>", lambda _e: self._on_naver_publish_changed())
        ttk.Label(publish_row, text="뒤 예약 발행").pack(side="left", padx=(4, 0))
        self.naver_publish_desc_label = ttk.Label(auto_box, text="", foreground="#666", justify="left")
        self.naver_publish_desc_label.pack(anchor="w", pady=(4, 0))
        self._apply_naver_publish_to_ui(naver_runner.load_publish_delay())

        status_box = ttk.LabelFrame(box, text="④ 실행 상태", padding=10)
        status_box.pack(fill="x", pady=6)
        self.naver_script_label = ttk.Label(status_box, text="", justify="left")
        self.naver_script_label.pack(anchor="w")
        self.naver_state_label = ttk.Label(status_box, text="")
        self.naver_state_label.pack(anchor="w", pady=(6, 0))
        self.naver_result_label = ttk.Label(status_box, text="")
        self.naver_result_label.pack(anchor="w")
        self.naver_login_result_label = ttk.Label(status_box, text="")
        self.naver_login_result_label.pack(anchor="w")

        ttk.Label(
            box,
            text="글 가져올 저장소와 발행 옵션은 naver-draft-automation 폴더의\n"
                 "시작하기.bat 화면과 같은 설정(config.json)을 씁니다.",
            foreground="#666",
            justify="left",
        ).pack(anchor="w", pady=(12, 0))

        # 이 탭의 설정을 한 번에 저장 (저장소, 네이버 아이디/비밀번호, 이어서 진행, 발행 옵션)
        ttk.Button(box, text="💾 설정 저장", command=self._on_naver_save_clicked).pack(fill="x", pady=(12, 0))

        self._naver_prev_job = None
        self._refresh_naver_status()

    def _current_naver_check_minutes(self) -> int:
        """드롭박스의 확인 간격(분). 사용 안 함이면 0."""
        try:
            minutes = int(self.naver_check_combo.get().replace("분", ""))
        except ValueError:
            return 0
        return minutes if minutes in NAVER_CHECK_MINUTES else 0

    def _schedule_naver_check(self):
        """확인 타이머를 (다시) 건다. 간격을 바꾸면 그때부터 새 간격으로 센다."""
        if self._naver_check_after_id is not None:
            self.after_cancel(self._naver_check_after_id)
            self._naver_check_after_id = None
        minutes = self._current_naver_check_minutes()
        if minutes:
            self._naver_check_next_at = time.time() + minutes * 60
            self._naver_check_after_id = self.after(minutes * 60 * 1000, self._on_naver_check_timer)
        else:
            self._naver_check_next_at = 0.0
        self._refresh_naver_check_label()

    def _refresh_naver_check_label(self):
        if self._naver_check_next_at:
            text = (f"다음 확인: {time.strftime('%H:%M', time.localtime(self._naver_check_next_at))}\n"
                    "안 쓴 글이 있으면 '한번 실행시 글쓰는 수'만큼 씁니다.")
        else:
            text = "저장소를 정기적으로 확인하지 않습니다."
        self.naver_check_label.config(text=text)

    def _on_naver_check_changed(self):
        minutes = self._current_naver_check_minutes()
        cfg = config_manager.load_config()
        cfg["naver_source_check_minutes"] = minutes
        config_manager.save_config(cfg)
        self.config_data = config_manager.load_config()
        self._schedule_naver_check()
        self._append_log(f"[네이버작업] 저장소 확인 간격: {f'{minutes}분' if minutes else NAVER_CHECK_OFF}")

    def _on_naver_check_timer(self):
        """확인 간격마다 불린다. 글 목록 확인과 글쓰기는 naver_runner가 별도 스레드에서 한다."""
        self._naver_check_after_id = None
        minutes = self._current_naver_check_minutes()
        if not naver_runner.script_exists():
            self._append_log("[네이버작업] 저장소 확인: 실행 파일이 없어 건너뜁니다.")
        elif self.naver_runner.is_running():
            # 지금 쓰는 중(또는 로그인 중)이면 다음 확인 때 다시 본다
            self._append_log("[네이버작업] 저장소 확인: 네이버작업이 실행 중이라 이번에는 건너뜁니다.")
        else:
            self.naver_runner.request_run(f"저장소 {minutes}분 간격 확인", limit=self._naver_write_limit())
        self._schedule_naver_check()

    def _refresh_naver_source_label(self):
        owner, repo = naver_runner.load_source_repo()
        self.naver_source_label.config(text=f"지금 가져오는 저장소: {owner}/{repo}" if owner and repo
                                       else "지금 가져오는 저장소: (없음)")

    def _on_naver_save_clicked(self):
        """네이버작업 탭의 설정을 한 번에 저장한다.
        - 글 가져올 저장소, 발행 옵션 → naver-draft-automation/config.json
        - 이어서 진행 → config.json(news-bot)
        - 아이디/비밀번호 → naver-draft-automation/credentials.json (비밀번호를 넣었고 '저장'이 켜져 있을 때만,
          naver_draft.py --login과 같은 방식으로 암호화)"""
        owner = self.naver_source_owner_var.get().strip()
        repo = self.naver_source_repo_var.get().strip()
        if not naver_runner.is_valid_owner(owner):
            messagebox.showwarning("확인", "깃허브 아이디를 올바르게 입력해주세요.\n(영문, 숫자, - 만 쓸 수 있습니다)")
            return
        if not naver_runner.is_valid_repo(repo):
            messagebox.showwarning("확인", "저장소 이름을 올바르게 입력해주세요.\n(영문, 숫자, - _ . 만 쓸 수 있습니다)")
            return

        user_id = self.naver_id_var.get().strip()
        password = self.naver_pw_var.get()
        save_cred = bool(self.naver_save_cred_var.get())
        if password and not user_id:
            messagebox.showwarning("확인", "네이버 아이디를 입력해주세요.")
            return
        if password and self.naver_runner.current_job() == naver_runner.JOB_LOGIN:
            messagebox.showinfo("확인", "네이버 로그인이 진행 중입니다. 끝난 뒤 다시 저장해주세요.")
            return

        failed = []
        done = []
        delay = self._current_naver_publish_delay()
        if naver_runner.save_naver_config({"repo": f"{owner}/{repo}", "publishDelayMinutes": int(delay)}):
            done.append(f"글 가져올 저장소: {owner}/{repo}")
            names = {-1: "임시저장", 0: "즉시발행"}
            done.append(f"발행 옵션: {names.get(delay, f'예약저장 {delay}분')}")
        else:
            failed.append(f"저장소·발행 옵션 ({naver_runner.NAVER_CONFIG_PATH})")

        enabled = bool(self.naver_auto_var.get())
        self.naver_auto_run = enabled
        cfg = config_manager.load_config()
        cfg["naver_auto_run_after_upload"] = enabled
        config_manager.save_config(cfg)
        self.config_data = config_manager.load_config()
        done.append(f"깃허브 업로드 후 네이버작업까지 진행: {'켬' if enabled else '끔'}")
        check_minutes = self._current_naver_check_minutes()
        if self.config_data.get("naver_source_check_minutes", 0) != check_minutes:
            cfg = config_manager.load_config()
            cfg["naver_source_check_minutes"] = check_minutes
            config_manager.save_config(cfg)
            self.config_data = config_manager.load_config()
            self._schedule_naver_check()
        done.append(f"저장소 확인 간격: {f'{check_minutes}분' if check_minutes else NAVER_CHECK_OFF}")

        if password and save_cred:
            if naver_runner.save_credentials(user_id, password):
                done.append("네이버 아이디, 비밀번호 (암호화 저장)")
                self.naver_pw_var.set("")
            else:
                failed.append("네이버 아이디, 비밀번호 (암호화 저장 실패)")
        elif password and not save_cred:
            done.append("네이버 아이디, 비밀번호: '아이디, 비밀번호 저장'이 꺼져 있어 저장하지 않음")
        else:
            done.append("네이버 아이디, 비밀번호: 비밀번호를 넣지 않아 그대로 둠")

        self._refresh_naver_source_label()
        self._refresh_naver_saved_label()
        for line in done:
            self._append_log(f"[네이버작업] 설정 저장 — {line}")
        if failed:
            messagebox.showerror("저장 실패", "다음 설정을 저장하지 못했습니다.\n" + "\n".join(failed))
        else:
            messagebox.showinfo("저장 완료", "네이버작업 설정이 저장되었습니다.\n\n" + "\n".join(done))

    def _refresh_naver_saved_label(self):
        _saved_id, has_saved_password = naver_runner.saved_credential_info()
        if has_saved_password:
            text = "저장된 비밀번호: 있음 (암호화 저장됨.\n바꾸려면 새 비밀번호를 넣고 로그인하세요)"
        else:
            text = "저장된 비밀번호: 없음"
        self.naver_saved_pw_label.config(text=text)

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
        if job == naver_runner.JOB_LOGIN:
            text = f"상태: 네이버 로그인 중 ({runner.started_at} 시작)"
        elif job == naver_runner.JOB_DRAFT:
            text = f"상태: 실행 중 ({runner.started_at} 시작)"
        else:
            text = "상태: 대기 중"
        if job and runner.has_pending():
            text += " · 끝나면 한 번 더 실행"
        self.naver_state_label.config(text=text, foreground="#c00" if job else "#666")

        # 로그인과 글 넣기는 같은 크롬 프로필을 쓰므로, 무언가 실행 중이면 로그인 버튼을 막는다.
        idle = job is None
        for widget in (self.naver_login_button, self.naver_id_entry,
                       self.naver_pw_entry, self.naver_save_cred_check):
            widget.state(["!disabled"] if idle else ["disabled"])
        self.naver_login_done_button.state(
            ["!disabled"] if job == naver_runner.JOB_LOGIN else ["disabled"])
        self.naver_write_button.state(["!disabled"] if idle else ["disabled"])
        self.naver_write_stop_button.state(
            ["!disabled"] if job == naver_runner.JOB_DRAFT else ["disabled"])

        self.naver_result_label.config(
            text=f"마지막 네이버작업: {self._naver_result_text(runner.last_result)}")
        self.naver_login_result_label.config(
            text=f"마지막 로그인: {self._naver_result_text(runner.last_login_result)}")

        # 로그인이 끝나면 입력했던 비밀번호를 화면에서 지우고 저장 상태를 다시 표시한다.
        if self._naver_prev_job == naver_runner.JOB_LOGIN and job != naver_runner.JOB_LOGIN:
            self.naver_pw_var.set("")
            saved_id, _ = naver_runner.saved_credential_info()
            if saved_id and not self.naver_id_var.get().strip():
                self.naver_id_var.set(saved_id)
            self._refresh_naver_saved_label()
        self._naver_prev_job = job

    def _poll_naver_status(self):
        self._refresh_naver_status()
        self.after(500, self._poll_naver_status)

    def _on_naver_auto_toggled(self):
        enabled = bool(self.naver_auto_var.get())
        self.naver_auto_run = enabled
        cfg = config_manager.load_config()
        cfg["naver_auto_run_after_upload"] = enabled
        config_manager.save_config(cfg)
        self.config_data = config_manager.load_config()
        self._append_log(f"[네이버작업] 깃허브 업로드 성공 후 네이버작업까지 진행: {'켬' if enabled else '끔'}")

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

    def _on_naver_publish_changed(self):
        delay = self._current_naver_publish_delay()
        self._refresh_naver_publish_desc()
        if naver_runner.save_publish_delay(delay):
            names = {-1: "임시저장", 0: "즉시발행"}
            self._append_log(f"[네이버작업] 발행 옵션: {names.get(delay, f'예약저장 ({delay}분 뒤 네이버 예약 발행)')} "
                             "(다음 네이버 글쓰기부터 적용)")
        else:
            messagebox.showerror(
                "저장 실패",
                f"발행 옵션을 저장하지 못했습니다.\n{os.path.join(naver_runner.NAVER_DIR, 'config.json')}")
            self._apply_naver_publish_to_ui(naver_runner.load_publish_delay())

    def _on_naver_write_clicked(self):
        """깃허브 업로드 없이 naver_draft.py만 실행한다. 오늘 깃허브 글 중 네이버에 안 쓴 글을
        가장 최근 것부터 '한번 실행시 글쓰는 수'만큼만 쓴다."""
        if not naver_runner.script_exists():
            messagebox.showwarning("확인", f"실행 파일이 없습니다.\n{naver_runner.SCRIPT_PATH}")
            return
        self.naver_runner.request_run("깃허브글 네이버에 글쓰기 버튼", limit=self._naver_write_limit())
        self._refresh_naver_status()

    def _on_naver_write_stop_clicked(self):
        self.naver_runner.stop(job=naver_runner.JOB_DRAFT)
        self._refresh_naver_status()

    def _on_naver_login_clicked(self):
        if not naver_runner.script_exists():
            messagebox.showwarning("확인", f"실행 파일이 없습니다.\n{naver_runner.SCRIPT_PATH}")
            return
        user_id = self.naver_id_var.get().strip()
        password = self.naver_pw_var.get()
        save = bool(self.naver_save_cred_var.get())
        if password and not user_id:
            messagebox.showwarning("확인", "아이디를 입력해주세요.")
            return
        _saved_id, has_saved_password = naver_runner.saved_credential_info()
        if not save and has_saved_password:
            # naver_draft.py --login은 저장을 끄고 로그인하면 저장된 정보를 지운다.
            if not messagebox.askyesno(
                    "확인",
                    "'아이디, 비밀번호 저장'을 끄고 로그인하면\n"
                    "저장된 아이디와 비밀번호가 삭제됩니다.\n"
                    "로그인이 풀렸을 때 자동으로 다시 로그인하지 못합니다.\n계속할까요?"):
                return
        if not self.naver_runner.request_login(user_id, password, save):
            messagebox.showinfo("확인", "네이버작업이 실행 중입니다. 끝난 뒤 다시 눌러주세요.")
            return
        self._refresh_naver_status()

    def _on_naver_login_done_clicked(self):
        if not self.naver_runner.send_login_done():
            self._append_log("[네이버] 로그인이 진행 중이 아닙니다. [네이버 로그인]부터 눌러주세요.")
        self._refresh_naver_status()

    def _naver_write_limit(self) -> int:
        """네이버에 한 번에 쓸 글 수 = 설정 탭의 '한번 실행시 글쓰는 수'."""
        try:
            return max(1, int(config_manager.load_config().get("max_articles_per_cycle", 1)))
        except (TypeError, ValueError):
            return 1

    def _on_github_uploaded(self, html_path: str):
        """깃허브 업로드에 성공한 글마다 스케줄러 스레드에서 불린다.
        업로드가 실패하거나 이미 올린 글이라 건너뛴 경우에는 불리지 않는다."""
        self.after(0, self._refresh_uploaded_list)

    def _on_cycle_done(self, uploaded_count: int):
        """사이클(설정 탭에서 정한 간격마다 한 번)이 끝나면 스케줄러 스레드에서 불린다.
        이번 사이클에 깃허브에 올린 글이 있으면, 오늘 깃허브 글 중 네이버에 안 쓴 글을
        가장 최근 것부터 올린 개수만큼만 쓴다. 업로드가 모두 실패했으면 실행하지 않는다."""
        # ■ 실행 중지를 누른 뒤에는 네이버작업을 새로 시작하지 않는다.
        if uploaded_count <= 0 or not (self.naver_auto_run and self.naver_chain_active):
            return
        self.naver_runner.request_run(f"이번 사이클 깃허브 업로드 {uploaded_count}개", limit=uploaded_count)

    # ---------------------------------------------------------- 깃허브 탭 로직
    def _load_github_upload_log(self) -> dict:
        return load_upload_log(GITHUB_UPLOAD_LOG_PATH)

    def _save_github_upload_log(self, uploaded_dict: dict):
        save_upload_log(GITHUB_UPLOAD_LOG_PATH, uploaded_dict)

    def _on_github_save_clicked(self):
        cfg = config_manager.load_config()

        new_token = self.github_upload_token_entry.get().strip()
        if new_token:
            cfg["github_upload_token"] = new_token

        cfg["github_upload_owner"] = self.github_upload_owner_entry.get().strip()
        cfg["github_upload_repo1"] = self.github_upload_repo1_entry.get().strip()
        cfg["github_upload_repo2"] = self.github_upload_repo2_entry.get().strip()
        cfg["github_upload_repo3"] = self.github_upload_repo3_entry.get().strip()

        config_manager.save_config(cfg)
        self.config_data = config_manager.load_config()

        self.github_upload_token_entry.delete(0, tk.END)
        self.github_upload_token_mask_label.config(
            text=f"현재 저장된 토큰: {config_manager.mask_key(self.config_data.get('github_upload_token', ''))}")

        self._append_log("[깃허브] 업로드 설정 저장 완료.")
        messagebox.showinfo("저장 완료", "본인 GitHub 업로드 설정이 저장되었습니다.")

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
        # 실행 시작 = 깃허브 업로드 → (성공하면) 네이버작업까지 이어서 진행
        self.naver_chain_active = True
        self.scheduler.start()
        self.status_label.config(text="상태: 실행 중", foreground="#c00")

    def _on_stop_clicked(self):
        # 실행 중지 = 글 생성·업로드와 네이버작업(naver_draft.py)을 함께 멈춘다.
        # 네이버작업 탭에서 진행 중인 로그인은 끊지 않는다.
        self.naver_chain_active = False
        self.scheduler.stop()
        self.naver_runner.stop(job=naver_runner.JOB_DRAFT)
        self.status_label.config(text="상태: 중지 요청됨", foreground="#666")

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

    # ---------------------------------------------------------- 로그 처리
    def _log_from_thread(self, message: str):
        self.log_queue.put(message)

    def _poll_log_queue(self):
        try:
            while True:
                message = self.log_queue.get_nowait()
                self._append_log(message)
        except queue.Empty:
            pass
        self.after(200, self._poll_log_queue)

    def _append_log(self, message: str):
        self.log_text.configure(state="normal")
        self.log_text.insert(tk.END, message + "\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state="disabled")


if __name__ == "__main__":
    from main import ensure_directories

    ensure_directories()

    def on_login_success(username: str = ""):
        app = MainApp(login_user=username)
        app.mainloop()

    from login_window import LoginWindow
    login = LoginWindow(on_login_success)
    login.mainloop()