"""
message_board.py
[메세지] 버튼. 누르면 웹 게시판이 인터넷 창(브라우저)으로 열립니다.

내가 만드는 모든 프로그램에 똑같이 붙여 쓰는 파일입니다. 파이썬 기본 기능만 쓰므로
이 파일 하나만 프로그램 폴더에 복사해 넣으면 됩니다.
원본: d:/프로그램개발/메세지게시판/program/message_board.py
(고칠 때는 원본을 고친 뒤 각 프로그램에 다시 복사하세요)

붙이는 방법
    1) tkinter 탭 화면(ttk.Notebook) — 탭 줄 맨 오른쪽 끝(창 가장자리)에 [메세지] 버튼이 생깁니다.
           import message_board
           message_board.add_to_notebook(notebook, app="프로그램 이름", user="로그인 아이디")

    2) 탭이 없는 tkinter 화면 — 원하는 자리에 버튼을 놓습니다.
           message_board.make_button(부모위젯, app="프로그램 이름").pack(side="left")

    3) tkinter 가 아닌 프로그램 — 아래 주소를 브라우저로 열기만 하면 됩니다.
           message_board.open_board(app="프로그램 이름", user="아이디")
           https://pentakim41-rgb.github.io/message-board/?app=프로그램이름&name=아이디

app  : 게시판에 '어느 프로그램에서 온 글인지' 표시되고, 관리자가 프로그램별로 골라 볼 수 있습니다.
user : 글쓰기 화면의 이름 칸에 미리 들어갑니다. (글쓴이가 고칠 수 있습니다)
       로그인할 때마다 바뀌면 문자열 대신 아이디를 돌려주는 함수를 넘겨도 됩니다.
"""

import webbrowser
from urllib.parse import urlencode

# 게시판 주소. 깃허브 페이지 주소가 바뀌면 여기 한 줄만 고치면 됩니다.
BOARD_URL = "https://pentakim41-rgb.github.io/message-board/"

BUTTON_TEXT = "메세지"
BUTTON_BG = "#4263eb"          # 게시판 화면의 파란색과 같은 색
BUTTON_BG_HOVER = "#3b5bdb"
BUTTON_FG = "#ffffff"

# 탭 줄 왼쪽을 비워 버튼 자리를 만들 때 쓰는 ttk 스타일 이름 앞부분
_STYLE_PREFIX = "MessageBoard."


def board_url(app: str = "", user=None, url: str = None) -> str:
    """게시판 주소 뒤에 ?app=...&name=... 을 붙여 돌려줍니다."""
    if callable(user):
        user = user()
    base = url or BOARD_URL
    params = [(key, str(value).strip()) for key, value in (("app", app), ("name", user))
              if value and str(value).strip()]
    if not params:
        return base
    return base + ("&" if "?" in base else "?") + urlencode(params)


def open_board(app: str = "", user=None, url: str = None) -> bool:
    """기본 브라우저로 게시판을 엽니다."""
    return webbrowser.open(board_url(app, user, url))


def make_button(parent, app: str = "", user=None, url: str = None,
                text: str = BUTTON_TEXT, font=None):
    """누르면 게시판이 열리는 파란 버튼(tk.Button)을 만들어 돌려줍니다. 놓는 자리는 직접 정하세요."""
    import tkinter as tk

    button = tk.Button(parent, text=text, font=font or "TkDefaultFont",
                       bg=BUTTON_BG, fg=BUTTON_FG,
                       activebackground=BUTTON_BG_HOVER, activeforeground=BUTTON_FG,
                       relief="flat", bd=0, highlightthickness=0, padx=14, pady=2,
                       cursor="hand2", command=lambda: open_board(app, user, url))
    button.bind("<Enter>", lambda e: button.configure(bg=BUTTON_BG_HOVER))
    button.bind("<Leave>", lambda e: button.configure(bg=BUTTON_BG))
    return button


def add_to_notebook(notebook, app: str = "", user=None, url: str = None,
                    text: str = BUTTON_TEXT, font=None, side: str = "right", gap: int = 6):
    """ttk.Notebook 의 탭 줄 끝에 [메세지] 버튼을 붙입니다.

    side="right"(기본) 이면 탭 줄 맨 오른쪽, 창 가장자리에 바로 붙습니다. 창 크기를 바꿔도 따라갑니다.
    side="left" 면 맨 왼쪽에 붙이고 탭들을 버튼 폭만큼 오른쪽으로 밉니다.
    버튼 자리만큼 탭 줄을 비워 두어 탭이 버튼 밑으로 들어가지 않고, 버튼 높이는 탭 높이에 맞춥니다.
    글씨는 따로 주지 않으면 탭 이름과 같은 글씨(굵게)를 씁니다. 만든 버튼을 돌려줍니다."""
    from tkinter import ttk

    style = ttk.Style(notebook)
    base = str(notebook.cget("style") or "") or "TNotebook"
    if base.startswith(_STYLE_PREFIX):          # 두 번 불러도 버튼 자리를 두 번 만들지 않습니다
        base = base[len(_STYLE_PREFIX):]
    if font is None:
        font = _bold_copy(notebook, style.lookup(base + ".Tab", "font")
                          or style.lookup("TNotebook.Tab", "font") or "TkDefaultFont")

    button = make_button(notebook.master, app, user, url, text, font)
    button._message_board_font = font           # 글씨 객체가 지워지지 않게 붙잡아 둡니다

    # 이 탭 줄에만 버튼 자리 여백을 줍니다. (같은 화면의 다른 탭 줄은 그대로)
    left, top, right, bottom = _padding(style.lookup(base, "tabmargins"))
    width = button.winfo_reqwidth()
    if width <= 1:
        button.update_idletasks()
        width = button.winfo_reqwidth()
    if side == "left":
        margins, edge = (left + width + gap, top, right, bottom), left
    else:
        side = "right"
        margins, edge = (left, top, right + width + gap, bottom), right
    new_style = _STYLE_PREFIX + base
    style.configure(new_style, tabmargins=margins)
    notebook.configure(style=new_style)

    _place_on_tab_row(notebook, button, side, edge)
    return button


# -----------------------------------------------------------------
# 안에서만 쓰는 도구
# -----------------------------------------------------------------
def _bold_copy(widget, font_desc):
    """탭 글씨와 같은 글꼴·크기의 굵은 글씨를 새로 만듭니다."""
    from tkinter import font as tkfont
    try:
        bold = tkfont.Font(root=widget, font=font_desc)
        bold.configure(weight="bold")
        return bold
    except Exception:
        return font_desc


def _padding(value):
    """ttk 여백 값('2 2 2 0' 같은 것)을 (왼, 위, 오른, 아래) 숫자 4개로 풉니다."""
    try:
        nums = [int(float(v)) for v in str(value or "").replace("{", " ").replace("}", " ").split()]
    except ValueError:
        nums = []
    if not nums:
        return 0, 0, 0, 0
    left = nums[0]
    top = nums[1] if len(nums) > 1 else left
    right = nums[2] if len(nums) > 2 else left
    bottom = nums[3] if len(nums) > 3 else top
    return left, top, right, bottom


def _place_on_tab_row(notebook, button, side, edge, tries=0):
    """탭 줄이 화면에 그려지면 버튼을 탭과 같은 높이로 놓습니다. 아직이면 잠시 뒤 다시 봅니다.
    edge 는 창 가장자리에서 띄울 간격입니다."""
    if not (notebook.winfo_exists() and button.winfo_exists()):
        return
    row = _tab_row(notebook)
    if row is None:
        if tries < 100:
            notebook.after(100, _place_on_tab_row, notebook, button, side, edge, tries + 1)
        return
    top, bottom = row
    if side == "left":
        button.place(in_=notebook, x=edge, y=top, height=bottom - top, anchor="nw")
    else:
        # 오른쪽 끝에 붙여 둡니다. relx=1 이라 창을 늘이거나 줄여도 가장자리를 따라갑니다.
        button.place(in_=notebook, relx=1.0, x=-edge, y=top, height=bottom - top, anchor="ne")
    button.lift()     # 창이 좁아져 시계 같은 다른 것과 겹쳐도 버튼이 위에 보이게 합니다


def _tab_row(notebook):
    """고르지 않은 탭 하나의 (위, 아래) 위치. ttk 는 탭 위치를 알려주지 않아서 직접 훑어 찾습니다.
    (고른 탭은 조금 더 크게 그려지므로, 다른 탭이 있으면 그 탭에 맞춥니다)"""
    tabs = notebook.tabs()
    if not tabs or notebook.winfo_width() <= 1:
        return None
    try:
        page = notebook.nametowidget(notebook.select())
        content_top = page.winfo_rooty() - notebook.winfo_rooty()   # 탭 줄 아래 = 탭 내용 위
        current = notebook.index("current")
    except Exception:
        return None
    if content_top <= 1:
        return None

    def tab_at(px, py):
        hit = str(notebook.tk.call(notebook._w, "identify", "tab", px, py))
        return int(hit) if hit.isdigit() else None

    mid = content_top // 2
    target = target_x = None
    for px in range(0, notebook.winfo_width(), 2):
        idx = tab_at(px, mid)
        if idx is not None and (idx != current or len(tabs) == 1):
            target, target_x = idx, px + 3
            break
    if target is None:
        return None
    ys = [py for py in range(0, content_top + 1) if tab_at(target_x, py) == target]
    if not ys:
        return None
    return ys[0], ys[-1] + 1
