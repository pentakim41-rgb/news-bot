# -*- coding: utf-8 -*-
"""
admin_web.py
-------------
관리자 모드 접속 시 127.0.0.1:5000 에서 실행되는 로컬 웹 서버입니다.
계정 목록 조회, 새 계정 추가(메모 기능 포함), 비밀번호 초기화, 계정 삭제 기능을 제공합니다.
"""

from flask import Flask, render_template_string, request, redirect, url_for, flash, session
from auth_manager import GitHubDB, hash_password, get_github_auth_config
import hmac
import secrets
import threading
import time
import webbrowser
from datetime import datetime

app = Flask(__name__)
# 세션 키는 실행할 때마다 무작위로 만든다 (소스에 고정값을 두지 않음)
app.secret_key = secrets.token_hex(32)
# 다른 사이트에서 이 페이지로 오는 요청에는 입장 쿠키를 보내지 않는다 (몰래 계정 삭제 링크를 누르게 하는 것 방지)
app.config.update(SESSION_COOKIE_SAMESITE="Strict", SESSION_COOKIE_HTTPONLY=True)

# 로그인은 프로그램의 관리자모드 팝업에서 한 번만 한다.
# 팝업에서 관리자 인증이 되면 start_admin_server()가 한 번만 쓰는 입장권을 만들어 브라우저 주소에 붙인다.
# 웹페이지는 입장권을 확인한 브라우저(세션)만 들여보내고, 주소만 쳐서 들어오면 막는다.
TICKET_SECONDS = 120          # 입장권 유효 시간(초). 브라우저가 열리는 동안만 쓰면 된다.
_tickets = {}                 # 입장권 -> 만료 시각
_tickets_lock = threading.Lock()
_server_lock = threading.Lock()
_server_started = False


def _new_ticket() -> str:
    ticket = secrets.token_urlsafe(32)
    now = time.time()
    with _tickets_lock:
        for old in [t for t, exp in _tickets.items() if exp < now]:
            del _tickets[old]
        _tickets[ticket] = now + TICKET_SECONDS
    return ticket


def _use_ticket(ticket: str) -> bool:
    """맞는 입장권이면 True. 한 번 쓰면 지운다."""
    if not ticket:
        return False
    now = time.time()
    with _tickets_lock:
        for saved, exp in list(_tickets.items()):
            if hmac.compare_digest(saved, ticket):
                del _tickets[saved]
                return exp >= now
    return False


@app.before_request
def _require_admin_session():
    if request.endpoint == "enter" or session.get("admin"):
        return None
    return ("프로그램의 [관리자모드]에서 관리자 계정으로 로그인하면 이 페이지가 열립니다.", 403,
            {"Content-Type": "text/plain; charset=utf-8"})


@app.route("/enter")
def enter():
    if not _use_ticket(request.args.get("ticket", "")):
        return ("입장권이 없거나 만료되었습니다. 프로그램의 [관리자모드]에서 다시 로그인하세요.", 403,
                {"Content-Type": "text/plain; charset=utf-8"})
    session.clear()
    session["admin"] = True
    return redirect(url_for("index"))

HTML_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>관리자모드 - 사용자 관리</title>
    <style>
        body { font-family: sans-serif; margin: 30px; background-color: #f5f5f5; }
        .container { max-width: 900px; margin: auto; background: white; padding: 20px; border-radius: 8px; box-shadow: 0 2px 5px rgba(0,0,0,0.1); }
        h2 { color: #333; }
        table { width: 100%; border-collapse: collapse; margin-top: 20px; }
        th, td { border: 1px solid #ddd; padding: 10px; text-align: left; }
        th { background-color: #007bff; color: white; }
        .btn { padding: 6px 12px; background: #28a745; color: white; border: none; border-radius: 4px; cursor: pointer; text-decoration: none; font-size: 13px; }
        .btn-danger { background: #dc3545; }
        .btn-warning { background: #ffc107; color: #333; }
        .form-box { margin-top: 20px; padding: 15px; background: #e9ecef; border-radius: 6px; }
        input, select { padding: 6px; margin: 4px 0; }
    </style>
</head>
<body>
<div class="container">
    <h2>🛠 관리자 모드 - 사용자 계정 관리</h2>
    <p style="color:#666;">보안상 비밀번호는 암호화(해시) 저장되므로 원본은 표시되지 않으며, 필요 시 재설정할 수 있습니다.</p>
    
    {% with messages = get_flashed_messages() %}
      {% if messages %}
        <ul style="color: red;">
        {% for message in messages %}
          <li>{{ message }}</li>
        {% endfor %}
        </ul>
      {% endif %}
    {% endwith %}

    <table>
        <tr>
            <th>아이디</th>
            <th>권한 (Role)</th>
            <th>생성일</th>
            <th>메모</th>
            <th>작업</th>
        </tr>
        {% for username, info in users.items() %}
        <tr>
            <td><b>{{ username }}</b></td>
            <td>{{ info.role }}</td>
            <td>{{ info.created_at }}</td>
            <td>{{ info.get('memo', '-') }}</td>
            <td>
                <!-- 비밀번호 재설정 -->
                <form action="/reset_pw" method="post" style="display:inline;">
                    <input type="hidden" name="username" value="{{ username }}">
                    <input type="text" name="new_password" placeholder="새 비밀번호" required style="width:100px;">
                    <button type="submit" class="btn btn-warning">비번 변경</button>
                </form>
                <!-- 삭제 -->
                {% if info.role != 'admin' or users|length > 1 %}
                <a href="/delete/{{ username }}" class="btn btn-danger" onclick="return confirm('정말 삭제하시겠습니까?');">삭제</a>
                {% endif %}
            </td>
        </tr>
        {% endfor %}
    </table>

    <div class="form-box">
        <h3>➕ 새 사용자 추가</h3>
        <form action="/add_user" method="post">
            <input type="text" name="username" placeholder="아이디" required>
            <input type="password" name="password" placeholder="비밀번호" required>
            <input type="text" name="memo" placeholder="메모 (최대 30자)" maxlength="30" style="width: 150px;">
            <select name="role">
                <option value="user">일반 사용자 (user)</option>
                <option value="admin">관리자 (admin)</option>
            </select>
            <button type="submit" class="btn">계정 생성</button>
        </form>
    </div>
</div>
</body>
</html>
"""

def get_db():
    cfg = get_github_auth_config()
    return GitHubDB(owner=cfg['owner'], repo=cfg['repo'], token=cfg['token'])

@app.route("/")
def index():
    try:
        db = get_db()
        users_data, _ = db.load_users()
        return render_template_string(HTML_TEMPLATE, users=users_data.get("users", {}))
    except Exception as e:
        return f"DB 연결 오류: {e}"

@app.route("/add_user", methods=["POST"])
def add_user():
    username = request.form.get("username").strip()
    password = request.form.get("password").strip()
    role = request.form.get("role", "user")
    memo = request.form.get("memo", "").strip()[:30]  # 메모 가져오기 (최대 30자)

    if not username or not password:
        flash("아이디와 비밀번호를 입력해주세요.")
        return redirect(url_for("index"))

    db = get_db()
    users_data, sha = db.load_users()
    
    if username in users_data.get("users", {}):
        flash("이미 존재하는 아이디입니다.")
        return redirect(url_for("index"))

    pw_hash, pw_salt = hash_password(password)
    users_data["users"][username] = {
        "hash": pw_hash,
        "salt": pw_salt,
        "role": role,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "memo": memo  # 메모 데이터 추가
    }
    
    db.save_users(users_data, sha, f"User {username} added")
    flash(f"계정 '{username}'이 성공적으로 생성되었습니다.")
    return redirect(url_for("index"))

@app.route("/reset_pw", methods=["POST"])
def reset_pw():
    username = request.form.get("username")
    new_password = request.form.get("new_password").strip()

    db = get_db()
    users_data, sha = db.load_users()

    if username in users_data.get("users", {}):
        pw_hash, pw_salt = hash_password(new_password)
        users_data["users"][username]["hash"] = pw_hash
        users_data["users"][username]["salt"] = pw_salt
        db.save_users(users_data, sha, f"Reset password for {username}")
        flash(f"'{username}' 계정의 비밀번호가 변경되었습니다.")

    return redirect(url_for("index"))

@app.route("/delete/<username>")
def delete_user(username):
    db = get_db()
    users_data, sha = db.load_users()

    if username in users_data.get("users", {}):
        del users_data["users"][username]
        db.save_users(users_data, sha, f"Deleted user {username}")
        flash(f"계정 '{username}'이 삭제되었습니다.")

    return redirect(url_for("index"))

def start_admin_server():
    """관리자 인증이 끝난 뒤에만 부른다. 웹서버를 (처음 한 번만) 켜고, 입장권을 붙여 브라우저를 엽니다."""
    global _server_started

    def run():
        app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)

    with _server_lock:
        if not _server_started:   # 두 번째부터는 이미 켜진 서버에 입장권만 새로 만든다
            threading.Thread(target=run, daemon=True).start()
            _server_started = True
    webbrowser.open(f"http://127.0.0.1:5000/enter?ticket={_new_ticket()}")