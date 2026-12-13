# -*- coding: utf-8 -*-
"""
네이버 블로그 자동화 - 순서대로 누르는 GUI

사용법: 시작하기.bat 을 더블클릭하면 이 창이 뜹니다.
위에서부터 1번, 2번, 3번 순서대로 버튼을 누르면 됩니다.
발행 방식(임시저장만/즉시 발행/몇 분 뒤 발행)은 드롭박스로 고릅니다.
고른 값은 config.json에 저장되어 자동 실행(예약)에도 그대로 적용됩니다.

이 GUI는 naver_draft.py 를 subprocess 로 호출만 합니다.
"""

import json
import locale
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
CREDENTIALS_PATH = BASE_DIR / "credentials.json"
TASK_NAME = "NaverDraftAuto"

# 발행 방식 선택지: (표시 문구, publishDelayMinutes 값)
# -1=임시저장만, 0=즉시 발행, >0=그만큼(분) 뒤 자동 발행
PUBLISH_OPTIONS = [
    ("임시저장만", -1),
    ("즉시 발행", 0),
    ("10분 뒤 예약 발행", 10),
    ("20분 뒤 예약 발행", 20),
    ("30분 뒤 예약 발행", 30),
    ("1시간 뒤 예약 발행", 60),
]
PUBLISH_DESCRIPTIONS = {
    -1: "임시저장까지만 합니다. 발행은 직접 확인 후 누르시면 됩니다.",
    0: "글을 넣자마자 바로 발행합니다.",
    10: "네이버 예약 발행: 지금 시각 + 10분을 10분 단위로 올린 시각에 발행되도록 예약합니다.",
    20: "네이버 예약 발행: 지금 시각 + 20분을 10분 단위로 올린 시각에 발행되도록 예약합니다.",
    30: "네이버 예약 발행: 지금 시각 + 30분을 10분 단위로 올린 시각에 발행되도록 예약합니다.",
    60: "네이버 예약 발행: 지금 시각 + 1시간을 10분 단위로 올린 시각에 발행되도록 예약합니다.",
}


def load_publish_delay() -> int:
    """config.json에서 publishDelayMinutes를 읽는다. 없으면 -1(임시저장만)."""
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
        return int(cfg.get("publishDelayMinutes", -1))
    except Exception:
        return -1


def save_publish_delay(value: int) -> bool:
    """config.json의 publishDelayMinutes만 바꿔 저장한다. 다른 설정은 유지."""
    try:
        cfg = {}
        if CONFIG_PATH.exists():
            with open(CONFIG_PATH, encoding="utf-8") as f:
                cfg = json.load(f)
        cfg["publishDelayMinutes"] = value
        tmp = CONFIG_PATH.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        tmp.replace(CONFIG_PATH)
        return True
    except Exception:
        return False

def load_saved_credential_info() -> tuple[str, bool]:
    """
    credentials.json에서 저장된 아이디와 비밀번호 저장 여부만 읽는다.
    비밀번호 자체는 복호화하지 않으므로 GUI에 표시되지 않는다.
    반환: (저장된 아이디, 비밀번호 저장 여부)
    """
    try:
        with open(CREDENTIALS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return str(data.get("user_id", "")).strip(), bool(data.get("password_dpapi_b64"))
    except Exception:
        return "", False


# ---------------------------------------------------------------------------
# 실행에 쓸 Python 찾기
# GUI가 pythonw.exe(콘솔 없는 실행)로 떴더라도, 자식 프로세스는
# 출력 파이프가 안정적인 python.exe 쪽을 우선 사용합니다.
# ---------------------------------------------------------------------------


def find_python() -> str:
    exe = Path(sys.executable) if sys.executable else None
    if exe is not None:
        if exe.name.lower() == "pythonw.exe":
            sibling = exe.with_name("python.exe")
            if sibling.exists():
                return str(sibling)
        return str(exe)
    return "python"


PYTHON = find_python()
IS_WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WINDOWS else 0


def make_env(extra_env: dict | None = None) -> dict:
    env = dict(os.environ)
    # 자식 Python의 한글 출력이 깨지지 않도록 UTF-8로 강제
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    if extra_env:
        env.update(extra_env)
    return env


def system_encoding() -> str:
    """schtasks 같은 윈도우 기본 명령의 출력 인코딩 (한국어 윈도우: cp949)."""
    if IS_WINDOWS:
        return locale.getpreferredencoding(False) or "cp949"
    return "utf-8"


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("네이버 블로그 자동화")
        self.root.geometry("1180x820")
        self.root.minsize(1020, 760)

        self.queue: "queue.Queue[tuple]" = queue.Queue()
        self.current_process = None
        self.running_label = None
        self.schedule_registered = None  # None=확인 중, True/False
        self.playwright_installed = None

        self.font_title = ("Malgun Gothic", 16, "bold")
        self.font_normal = ("Malgun Gothic", 11)
        self.font_small = ("Malgun Gothic", 10)
        self.font_button = ("Malgun Gothic", 12, "bold")
        self.font_log = ("Consolas", 11)

        # 저장된 아이디가 있으면 채워주고, 비밀번호 칸은 비워둔다.
        saved_id, has_saved_password = load_saved_credential_info()
        self.login_id_var = tk.StringVar(value=saved_id)
        self.login_password_var = tk.StringVar(value="")
        self.save_credentials_var = tk.BooleanVar(value=bool(saved_id or has_saved_password))

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._poll_queue)
        self.refresh_status()
        self.log("준비됐습니다. 위에서부터 순서대로 버튼을 눌러 주세요.")
        self.log("처음이면 1번 설치 → 2번 로그인 → 3번 테스트 순서입니다.")
        self.log(f"현재 발행 방식: {self.publish_mode_var.get()}")

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        pad = {"padx": 14, "pady": 4}

        # 좌우 2단: 왼쪽 조작 영역(고정 폭), 오른쪽 로그 창(남는 공간 전부)
        main_frame = tk.Frame(self.root)
        main_frame.pack(fill="both", expand=True)
        main_frame.grid_columnconfigure(0, minsize=610)
        main_frame.grid_columnconfigure(1, weight=1)
        main_frame.grid_rowconfigure(0, weight=1)
        left_frame = tk.Frame(main_frame)
        left_frame.grid(row=0, column=0, sticky="nsew")
        right_frame = tk.Frame(main_frame)
        right_frame.grid(row=0, column=1, sticky="nsew", padx=(0, 14), pady=12)

        tk.Label(
            left_frame,
            text="네이버 블로그 자동화",
            font=self.font_title,
        ).pack(anchor="w", padx=14, pady=(12, 0))
        tk.Label(
            left_frame,
            text="오늘 날짜 글을 에디터에 넣고, 아래에서 고른 발행 방식대로 처리합니다.",
            font=self.font_normal,
            fg="#555555",
            justify="left",
            wraplength=570,
        ).pack(anchor="w", **pad)

        # 상태 표시
        status_frame = tk.LabelFrame(left_frame, text="현재 상태", font=self.font_normal)
        status_frame.pack(fill="x", padx=14, pady=6)
        self.lbl_install_status = tk.Label(
            status_frame, text="설치 상태: 확인 중...", font=self.font_normal, anchor="w"
        )
        self.lbl_install_status.pack(fill="x", padx=10, pady=2)
        self.lbl_schedule_status = tk.Label(
            status_frame, text="자동 실행: 확인 중...", font=self.font_normal, anchor="w"
        )
        self.lbl_schedule_status.pack(fill="x", padx=10, pady=2)
        profile_dir = BASE_DIR / "chrome-profile"
        profile_text = (
            "로그인 프로필: 있음 (2번에서 로그인한 기록)"
            if profile_dir.exists() and any(profile_dir.iterdir())
            else "로그인 프로필: 아직 없음 (2번에서 로그인해 주세요)"
        )
        tk.Label(status_frame, text=profile_text, font=self.font_normal, anchor="w").pack(
            fill="x", padx=10, pady=2
        )

        # 발행 방식 선택 (드롭박스). 고른 값은 config.json에 저장되어
        # 자동 실행(예약)에도 같은 설정이 적용됩니다.
        publish_frame = tk.LabelFrame(left_frame, text="발행 방식", font=self.font_normal)
        publish_frame.pack(fill="x", padx=14, pady=6)
        publish_row = tk.Frame(publish_frame)
        publish_row.pack(fill="x", padx=10, pady=(6, 2))
        tk.Label(publish_row, text="발행 방식:", font=self.font_normal).pack(side="left")
        self.publish_mode_var = tk.StringVar()
        self.cmb_publish = ttk.Combobox(
            publish_row,
            textvariable=self.publish_mode_var,
            values=[label for label, _ in PUBLISH_OPTIONS],
            state="readonly",
            font=self.font_normal,
            width=18,
        )
        self.cmb_publish.pack(side="left", padx=8)
        self.cmb_publish.bind("<<ComboboxSelected>>", self._on_publish_mode_changed)
        self.lbl_publish_desc = tk.Label(
            publish_frame, text="", font=self.font_small, fg="#555555", anchor="w",
            justify="left", wraplength=540,
        )
        self.lbl_publish_desc.pack(fill="x", padx=10, pady=(0, 6))
        self._apply_publish_delay_to_ui(load_publish_delay())

        # 단계 버튼들
        steps_frame = tk.Frame(left_frame)
        steps_frame.pack(fill="x", padx=14, pady=4)
        self.step_buttons = []

        self.btn_install = self._add_step(
            steps_frame,
            "1. 설치하기",
            "처음 한 번만. 필요한 패키지를 설치합니다. 몇 분 걸릴 수 있어요.",
            self.on_install,
        )
        self.btn_login = self._add_step(
            steps_frame,
            "2. 네이버 로그인",
            "아이디/비밀번호를 넣으면 한 글자씩 입력해 자동 로그인을 시도합니다. 비워두면 크롬에서 직접 로그인하세요.",
            self.on_login,
        )
        # 아이디/비밀번호 입력칸 + 저장 체크박스
        cred_frame = tk.Frame(steps_frame)
        cred_frame.pack(fill="x", pady=(0, 2))
        tk.Label(cred_frame, text="", width=28).pack(side="left")
        cred_inner = tk.Frame(cred_frame)
        cred_inner.pack(side="left", padx=6, fill="x", expand=True)

        id_row = tk.Frame(cred_inner)
        id_row.pack(fill="x", pady=2)
        tk.Label(id_row, text="아이디:", font=self.font_normal, width=10, anchor="w").pack(side="left")
        self.entry_login_id = tk.Entry(
            id_row, textvariable=self.login_id_var, font=self.font_normal, width=24
        )
        self.entry_login_id.pack(side="left")

        pw_row = tk.Frame(cred_inner)
        pw_row.pack(fill="x", pady=2)
        tk.Label(pw_row, text="비밀번호:", font=self.font_normal, width=10, anchor="w").pack(side="left")
        self.entry_login_password = tk.Entry(
            pw_row,
            textvariable=self.login_password_var,
            font=self.font_normal,
            width=24,
            show="*",
        )
        self.entry_login_password.pack(side="left")

        self.chk_save_credentials = tk.Checkbutton(
            cred_inner,
            text="아이디, 비밀번호 저장",
            variable=self.save_credentials_var,
            font=self.font_normal,
            anchor="w",
        )
        self.chk_save_credentials.pack(fill="x", pady=(2, 0))
        self.lbl_saved_password = tk.Label(
            cred_inner, text="", font=self.font_small, fg="#555555", anchor="w",
            justify="left", wraplength=330,
        )
        self.lbl_saved_password.pack(fill="x", pady=(0, 4))
        self._refresh_saved_password_label()

        # 로그인 완료 버튼 (로그인 실행 중에만 활성화)
        login_done_row = tk.Frame(steps_frame)
        login_done_row.pack(fill="x", pady=(0, 6))
        tk.Label(login_done_row, text="", width=28).pack(side="left")
        self.btn_login_done = tk.Button(
            login_done_row,
            text="로그인 완료",
            font=self.font_button,
            width=18,
            state="disabled",
            command=self.on_login_done,
        )
        self.btn_login_done.pack(side="left", padx=6)

        self.btn_test = self._add_step(
            steps_frame,
            "3. 테스트 실행",
            "가장 최근 글 1개를 [테스트] 제목으로 처리해 봅니다. 발행 방식을 골랐으면 비공개로 발행됩니다.",
            self.on_test,
        )
        self.btn_run = self._add_step(
            steps_frame,
            "4. 지금 한 번 실행",
            "오늘 날짜 새 글이 있는지 지금 바로 확인해서 선택한 발행 방식대로 처리합니다.",
            self.on_run_once,
        )
        self.btn_schedule = self._add_step(
            steps_frame,
            "5. 자동 실행 등록하기",
            "30분마다 자동으로 확인하도록 등록/해제합니다. 발행 방식은 위 선택을 따릅니다. PC가 켜져 있어야 동작해요. 실행·발행 시간에는 자연스러운 무작위 대기가 섞입니다.",
            self.on_schedule_toggle,
        )

        # 실행 상태 + 중지 버튼
        run_row = tk.Frame(left_frame)
        run_row.pack(fill="x", padx=14, pady=(4, 0))
        self.lbl_run_status = tk.Label(
            run_row, text="대기 중", font=self.font_normal, fg="#333333", anchor="w"
        )
        self.lbl_run_status.pack(side="left", fill="x", expand=True)
        self.btn_stop = tk.Button(
            run_row,
            text="실행 중지",
            font=self.font_small,
            state="disabled",
            command=self.on_stop,
        )
        self.btn_stop.pack(side="right")

        # 로그 창 (오른쪽, 창 높이를 꽉 채움)
        tk.Label(right_frame, text="진행 기록", font=self.font_normal).pack(
            anchor="w", pady=(0, 4)
        )
        self.txt_log = scrolledtext.ScrolledText(
            right_frame,
            font=self.font_log,
            state="disabled",
            wrap="word",
        )
        self.txt_log.pack(fill="both", expand=True)

    def _add_step(self, parent, button_text, description, command):
        row = tk.Frame(parent)
        row.pack(fill="x", pady=3)
        btn = tk.Button(
            row,
            text=button_text,
            font=self.font_button,
            width=24,
            height=2,
            command=command,
        )
        btn.pack(side="left")
        tk.Label(
            row,
            text=description,
            font=self.font_normal,
            anchor="w",
            justify="left",
            wraplength=330,
        ).pack(side="left", padx=8, fill="x", expand=True)
        self.step_buttons.append(btn)
        return btn

    # ------------------------------------------------------------------ 발행 방식
    def current_publish_delay(self) -> int:
        label = self.publish_mode_var.get()
        for text, value in PUBLISH_OPTIONS:
            if text == label:
                return value
        return -1

    def _apply_publish_delay_to_ui(self, value: int):
        for label, option_value in PUBLISH_OPTIONS:
            if option_value == value:
                self.publish_mode_var.set(label)
                self.lbl_publish_desc.configure(
                    text=PUBLISH_DESCRIPTIONS.get(value, "")
                )
                return
        # 목록에 없는 값이면 임시저장만으로 표시
        self.publish_mode_var.set(PUBLISH_OPTIONS[0][0])
        self.lbl_publish_desc.configure(text=PUBLISH_DESCRIPTIONS[-1])

    def _on_publish_mode_changed(self, _event=None):
        value = self.current_publish_delay()
        self.lbl_publish_desc.configure(text=PUBLISH_DESCRIPTIONS.get(value, ""))
        if save_publish_delay(value):
            self.log(
                f"발행 방식을 '{self.publish_mode_var.get()}'(으)로 저장했습니다. "
                "자동 실행(예약)에도 같은 설정이 적용됩니다."
            )
        else:
            self.log("[오류] 발행 방식 저장에 실패했습니다. config.json을 확인해 주세요.")

    # ------------------------------------------------------------------ 로그인 정보
    def _refresh_saved_password_label(self):
        _saved_id, has_saved_password = load_saved_credential_info()
        if has_saved_password:
            self.lbl_saved_password.configure(
                text="저장된 비밀번호: 있음 (암호화 저장됨. 바꾸려면 새 비밀번호를 입력하세요)"
            )
        else:
            self.lbl_saved_password.configure(text="저장된 비밀번호: 없음")

    def _after_login_finished(self):
        # 입력했던 비밀번호는 화면에서 지우고, 저장 상태를 다시 표시한다.
        self.login_password_var.set("")
        saved_id, has_saved_password = load_saved_credential_info()
        if saved_id and not self.login_id_var.get().strip():
            self.login_id_var.set(saved_id)
        # 체크박스는 실제 저장 파일 상태와 맞춘다.
        self.save_credentials_var.set(bool(saved_id or has_saved_password))
        self._refresh_saved_password_label()

    # ------------------------------------------------------------------ 로그
    def log(self, text: str):
        self.txt_log.configure(state="normal")
        self.txt_log.insert("end", text.rstrip("\n") + "\n")
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    # ------------------------------------------------------------------ 상태 확인
    def refresh_status(self):
        threading.Thread(target=self._check_status_worker, daemon=True).start()

    def _check_status_worker(self):
        # playwright 설치 여부: 패키지를 import 하지 않고 메타데이터만 확인
        installed = False
        try:
            from importlib import metadata

            metadata.version("playwright")
            installed = True
        except Exception:
            installed = False

        registered = None
        if IS_WINDOWS:
            try:
                result = subprocess.run(
                    ["schtasks", "/Query", "/TN", TASK_NAME],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW,
                    timeout=15,
                )
                registered = result.returncode == 0
            except Exception:
                registered = None

        self.queue.put(("status", installed, registered))

    def _apply_status(self, installed, registered):
        self.playwright_installed = installed
        self.schedule_registered = registered
        self.lbl_install_status.configure(
            text="설치 상태: 설치됨" if installed else "설치 상태: 아직 설치 안 됨 (1번을 눌러 주세요)"
        )
        if registered is None:
            self.lbl_schedule_status.configure(text="자동 실행: 확인 불가")
            self.btn_schedule.configure(text="5. 자동 실행 등록/해제")
        elif registered:
            self.lbl_schedule_status.configure(text="자동 실행: 등록됨 (30분마다 확인)")
            self.btn_schedule.configure(text="5. 자동 실행 해제하기")
        else:
            self.lbl_schedule_status.configure(text="자동 실행: 등록 안 됨")
            self.btn_schedule.configure(text="5. 자동 실행 등록하기")

    # ------------------------------------------------------------------ 실행 공통
    def _set_running_ui(self, running: bool, label: str = ""):
        state = "disabled" if running else "normal"
        for btn in self.step_buttons:
            btn.configure(state=state)
        self.cmb_publish.configure(state="disabled" if running else "readonly")
        self.entry_login_id.configure(state=state)
        self.entry_login_password.configure(state=state)
        self.chk_save_credentials.configure(state=state)
        self.btn_stop.configure(state="normal" if running else "disabled")
        if not running:
            self.btn_login_done.configure(state="disabled")
        self.lbl_run_status.configure(
            text=f"실행 중... ({label})" if running else "대기 중"
        )

    def run_commands(self, label, commands, use_stdin=False, extra_env=None, initial_input=None):
        """
        commands: [(args 리스트, 인코딩), ...] 순서대로 실행.
        하나라도 실패하면 나머지는 실행하지 않습니다.
        initial_input은 첫 프로세스의 표준입력으로 바로 보내는 값으로,
        로그에 남기지 않습니다. (로그인 정보 전달용)
        """
        if self.running_label is not None:
            self.log("이미 실행 중입니다. 끝날 때까지 기다려 주세요.")
            return
        self.running_label = label
        self._set_running_ui(True, label)
        self.log("")
        self.log(f"=== {label} 시작 ===")
        thread = threading.Thread(
            target=self._run_worker,
            args=(label, commands, use_stdin, extra_env, initial_input),
            daemon=True,
        )
        thread.start()

    def _run_worker(self, label, commands, use_stdin, extra_env=None, initial_input=None):
        success = True
        for index, (args, encoding) in enumerate(commands):
            self.queue.put(("log", "$ " + " ".join(str(a) for a in args)))
            try:
                proc = subprocess.Popen(
                    args,
                    cwd=str(BASE_DIR),
                    stdin=subprocess.PIPE if use_stdin else subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding=encoding,
                    errors="replace",
                    bufsize=1,
                    env=make_env(extra_env),
                    creationflags=CREATE_NO_WINDOW,
                )
            except Exception as exc:  # 실행 자체가 안 되는 경우
                self.queue.put(("log", f"[오류] 실행에 실패했습니다: {exc}"))
                success = False
                break

            self.current_process = proc
            self.queue.put(("process_started", label))
            if index == 0 and initial_input is not None and proc.stdin is not None:
                try:
                    proc.stdin.write(initial_input)
                    proc.stdin.flush()
                except Exception:
                    # 전달 실패 시에도 내용은 로그에 남기지 않는다.
                    self.queue.put(("log", "[오류] 로그인 정보 전달에 실패했습니다."))
            try:
                if proc.stdout is not None:
                    for line in proc.stdout:
                        self.queue.put(("log", line.rstrip("\n")))
                proc.wait()
            except Exception as exc:
                self.queue.put(("log", f"[오류] 실행 중 문제가 생겼습니다: {exc}"))
                success = False
            finally:
                self.current_process = None

            if proc.returncode != 0:
                self.queue.put(("log", f"[실패] 종료 코드 {proc.returncode}"))
                success = False
                break

        self.queue.put(("done", label, success))

    def _poll_queue(self):
        try:
            while True:
                item = self.queue.get_nowait()
                kind = item[0]
                if kind == "log":
                    self.log(item[1])
                elif kind == "status":
                    self._apply_status(item[1], item[2])
                elif kind == "process_started":
                    # 로그인 실행일 때만 '로그인 완료' 버튼 활성화
                    if item[1] == "네이버 로그인":
                        self.btn_login_done.configure(state="normal")
                        self.log("크롬 창이 열립니다. 자동 로그인이 안 되면 직접 로그인해 주세요.")
                        self.log("보안 확인이 뜨면 직접 풀고, 끝나면 '로그인 완료' 버튼을 눌러 주세요.")
                elif kind == "done":
                    _, label, success = item
                    self.running_label = None
                    self._set_running_ui(False)
                    if label == "네이버 로그인":
                        self._after_login_finished()
                    if success:
                        self.lbl_run_status.configure(text=f"완료: {label}")
                        self.log(f"=== {label} 완료 ===")
                    else:
                        self.lbl_run_status.configure(text=f"실패: {label} (위 기록 확인)")
                        self.log(f"=== {label} 실패 ===")
                    self.refresh_status()
        except queue.Empty:
            pass
        self.root.after(100, self._poll_queue)

    # ------------------------------------------------------------------ 버튼 동작
    def on_install(self):
        commands = [
            ([PYTHON, "-m", "pip", "install", "-r", "requirements.txt"], "utf-8"),
            ([PYTHON, "-m", "playwright", "install", "chromium"], "utf-8"),
        ]
        self.run_commands("설치하기", commands)

    def on_login(self):
        # 비밀번호는 명령줄 인자로 넘기지 않고 표준입력 첫 줄(JSON)으로 전달한다.
        payload = json.dumps(
            {
                "user_id": self.login_id_var.get().strip(),
                "password": self.login_password_var.get(),
                "save_credentials": bool(self.save_credentials_var.get()),
            },
            ensure_ascii=False,
        )
        commands = [([PYTHON, "naver_draft.py", "--login"], "utf-8")]
        self.run_commands(
            "네이버 로그인",
            commands,
            use_stdin=True,
            extra_env={"NAVER_CREDENTIALS_VIA_STDIN": "1"},
            initial_input=payload + "\n",
        )

    def on_login_done(self):
        proc = self.current_process
        if proc is None or proc.stdin is None:
            self.log("로그인 프로그램이 실행 중이 아닙니다. 2번 버튼부터 눌러 주세요.")
            return
        try:
            proc.stdin.write("\n")
            proc.stdin.flush()
            self.btn_login_done.configure(state="disabled")
            self.log("로그인 완료를 전달했습니다. 잠시 기다려 주세요...")
        except Exception as exc:
            self.log(f"[오류] 로그인 완료 전달에 실패했습니다: {exc}")

    def on_test(self):
        delay = self.current_publish_delay()
        commands = [
            (
                [PYTHON, "naver_draft.py", "--test", "--publish-delay", str(delay)],
                "utf-8",
            )
        ]
        self.run_commands("테스트 실행", commands)

    def on_run_once(self):
        delay = self.current_publish_delay()
        commands = [
            ([PYTHON, "naver_draft.py", "--publish-delay", str(delay)], "utf-8")
        ]
        self.run_commands("지금 한 번 실행", commands)

    def on_schedule_toggle(self):
        if not IS_WINDOWS:
            self.log("자동 실행 등록은 Windows에서만 됩니다.")
            return
        if self.schedule_registered:
            commands = [
                (["schtasks", "/Delete", "/TN", TASK_NAME, "/F"], system_encoding())
            ]
            self.run_commands("자동 실행 해제", commands)
        else:
            run_once = BASE_DIR / "run_once.bat"
            task_command = f'"{run_once}" --scheduled'
            commands = [
                (
                    [
                        "schtasks",
                        "/Create",
                        "/TN",
                        TASK_NAME,
                        "/TR",
                        task_command,
                        "/SC",
                        "MINUTE",
                        "/MO",
                        "30",
                        "/F",
                    ],
                    system_encoding(),
                )
            ]
            self.run_commands("자동 실행 등록", commands)

    def on_stop(self):
        proc = self.current_process
        if proc is not None and proc.poll() is None:
            self.log("실행을 중지합니다...")
            try:
                proc.terminate()
            except Exception as exc:
                self.log(f"[오류] 중지에 실패했습니다: {exc}")

    def _on_close(self):
        if self.running_label is not None:
            ok = messagebox.askyesno(
                "실행 중입니다",
                "지금 작업이 실행 중입니다. 그래도 창을 닫을까요?\n"
                "(실행 중인 작업도 함께 중지됩니다)",
            )
            if not ok:
                return
            proc = self.current_process
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # 콘솔 없이 실행됐을 때도 원인을 볼 수 있게 파일로 남긴다.
        import traceback

        try:
            log_path = BASE_DIR / "gui_error.log"
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(traceback.format_exc() + "\n")
        except Exception:
            pass
        raise
