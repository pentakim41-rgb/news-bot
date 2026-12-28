# -*- coding: utf-8 -*-
"""
experience_cleanup.py
----------------------
이미 발행된 네이버 글에서 지어낸 경험 문장을 지운다 (블로그글 수정 탭의 경험 문장 정리).
naver_draft.py --clean-experience 로 실행한다. 로그인·브라우저 함수는 naver_draft.py 것을 쓴다.

  --clean-mode check     공개된 글만 읽어 지울 문장을 보여 준다 (브라우저도 열지 않는다)
  --clean-mode rehearse  에디터에서 지워 보기만 하고 저장하지 않는다
  --clean-mode apply     지우고 저장한다 (--clean-limit N: N편을 저장하면 멈춘다)

고칠 글은 기간, 목록 파일, 또는 둘 다로 고른다 (둘 다면 합친다. 양쪽에 있는 글은 한 번만, 목록의 문장과 패턴을 모두 적용).
  --clean-from 2026-12-01 --clean-to 2026-12-31   그 기간(양 끝 날 포함)에 발행된 글 전부, 패턴으로 찾는다
  --clean-experience 목록.json                    목록 파일의 글

목록 파일(JSON): [{"title": "글 제목", "sentences": ["지울 문장", ...]}, ...]
  - 한글 이름("제목", "지울 문장")도 되고, "파일"·"날짜"는 있어도 쓰지 않는다.
  - sentences가 있으면 그 문장만 지운다. 없으면(제목만 있으면) 아래 패턴에 맞는 문장을 지운다.
  - 소제목이 "직접 겪어보며 느낀 점"이면 그 소제목부터 다음 소제목 앞까지 섹션을 통째로 지운다
    (sentences가 없거나, sentences에 이 소제목이 들어 있을 때).

안전 규칙
  - 본문을 통째로 바꾸지 않는다. 지울 문장만 선택해 지우므로 이미지·링크 위치가 그대로다.
  - 문장 중간부터 자르지 않고 문장 전체를 지운다. 따옴표 안(남의 말)은 패턴으로 지우지 않는다.
  - 지운 뒤 모든 문단과 이미지 수가 예상과 똑같을 때만 저장한다. 하나라도 다르면 저장하지 않는다.
  - 저장 전 원래 문단을 cleanup_state.json에 남긴다 (되돌릴 때 쓴다).
"""

import html as html_lib
import json
import random
import re
import time
import urllib.parse
from datetime import date, datetime, timedelta

MODES = ("check", "rehearse", "apply")
STATE_NAME = "cleanup_state.json"
MAX_LIST_PAGES = 200  # 글 목록은 한 쪽에 30개씩 읽는다

# 지울 문장을 찾는 표현. "최저도"처럼 다른 낱말의 일부이거나 "저도 모르게"인 경우는 뺀다.
EXPERIENCE_RE = re.compile(
    r"(?<![가-힣A-Za-z0-9])(?:저 역시|저도(?=\s)(?!\s+모르게)|제가 겪은|제 지인도|직접 겪어보며|생활비를 나눠 쓰며)"
)
# 문장 하나: 끝 부호까지 (뒤에 공백이나 문단 끝이 와야 한다. 1.16% 같은 소수점은 끝이 아니다)
SENTENCE_RE = re.compile(r"\S.*?[.!?…~]+[\"'”’)\]]*(?=\s|$)", re.DOTALL)
_INVISIBLE = "\u200b\ufeff"
ALL_PATTERNS = "*"  # 문장 목록에 이것이 있으면 적힌 문장에 더해 패턴으로도 찾는다
SECTION_HEADING = "직접 겪어보며 느낀 점"  # 이 소제목의 섹션은 통째로 지운다
TITLE_KEYS = ("title", "제목")
SENTENCE_KEYS = ("sentences", "지울 문장", "지울문장", "지울_문장")
IGNORED_KEYS = ("file", "파일", "date", "날짜")


class CleanupError(RuntimeError):
    """이 글은 저장하지 않고 넘어간다."""


class Paragraph(str):
    """공개된 글의 문단. heading: 소제목 크기 글씨인지, link: 링크가 있는지(브랜드커넥트 상품명 등)."""
    heading = False
    link = False


# ---------------------------------------------------------------- 문장 찾기
def plain(text: str) -> str:
    """비교용: 보이지 않는 글자를 빼고 공백을 하나로 줄인다."""
    return re.sub(r"\s+", " ", re.sub(f"[{_INVISIBLE}]", "", text)).strip()


def _in_quote(text: str, pos: int) -> bool:
    before = text[:pos]
    return before.count("“") > before.count("”") or before.count('"') % 2 == 1


def find_ranges(text: str, sentences: list) -> list:
    """문단에서 지울 범위 [(시작, 끝), ...]. sentences가 비어 있으면 패턴으로 찾는다."""
    found = []
    listed = [s for s in sentences if s != ALL_PATTERNS]
    if listed:
        gap = f"[\\s{_INVISIBLE}]+"
        for sentence in listed:
            words = plain(sentence).split(" ")
            found += [m.span() for m in re.finditer(gap.join(map(re.escape, words)), text)]
    if not listed or ALL_PATTERNS in sentences:
        for m in SENTENCE_RE.finditer(text):
            hits = [h.start() + m.start() for h in EXPERIENCE_RE.finditer(m.group())]
            if any(not _in_quote(text, pos) for pos in hits):
                found.append(m.span())
    merged = []
    for start, end in sorted(found):
        if merged and start < merged[-1][1]:
            merged[-1][1] = max(end, merged[-1][1])
        else:
            merged.append([start, end])
    result = []
    for start, end in merged:
        # 문장 뒤 공백도 함께 지운다. 문단 마지막 문장이면 앞 공백을 지운다.
        if end < len(text) and text[end].isspace():
            end += 1
        elif end == len(text) and start > 0 and text[start - 1].isspace():
            start -= 1
        result.append((start, end))
    return result


def cut(text: str, ranges: list) -> str:
    for start, end in sorted(ranges, reverse=True):
        text = text[:start] + text[end:]
    return text


def find_section(public: list, sentences: list) -> list:
    """지울 섹션의 빈 줄 아닌 문단 [(글자, 지울지), ...]. 소제목부터 다음 소제목 앞까지. 없으면 [].
    링크 문단(상품 링크)은 남긴다."""
    if sentences and ALL_PATTERNS not in sentences and SECTION_HEADING not in map(plain, sentences):
        return []
    start = next((i for i, p in enumerate(public) if p.heading and SECTION_HEADING in plain(p)), None)
    if start is None:
        return []
    end = next((i for i in range(start + 1, len(public)) if public[i].heading and plain(public[i])), None)
    if end is None:
        raise CleanupError(f"'{SECTION_HEADING}' 섹션이 어디서 끝나는지 알 수 없습니다")
    return [(plain(p), not p.link) for p in public[start:end] if plain(p)]


def section_indexes(paragraphs: list, section: list) -> set:
    """수정 화면의 문단 중 섹션으로 지울 문단 번호. 공개된 글에서 본 섹션과 똑같이 이어져야 한다."""
    if not section:
        return set()
    filled = [i for i, p in enumerate(paragraphs) if plain(p)]
    texts = [text for text, _ in section]
    size = len(texts)
    starts = [k for k in range(len(filled) - size + 1)
              if [plain(paragraphs[i]) for i in filled[k:k + size]] == texts]
    if len(starts) != 1:
        raise CleanupError("수정 화면에서 지울 섹션을 찾지 못했습니다")
    rows = [(i, remove) for i, (_, remove) in zip(filled[starts[0]:], section)]
    chosen = {i for i, remove in rows if remove}
    for (a, remove_a), (b, remove_b) in zip(rows, rows[1:]):
        if remove_a and remove_b:
            chosen.update(range(a + 1, b))  # 지우는 문단 사이의 빈 줄
    return chosen


def load_list(path: str) -> list:
    """목록 파일 → [{"title", "sentences"}]. 형식이 다르면 ValueError."""
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    if isinstance(data, dict):
        data = data.get("posts")
    if not isinstance(data, list):
        raise ValueError("글 목록([...])이 없습니다")
    items = []
    for number, raw in enumerate(data, 1):
        if isinstance(raw, str):
            raw = {"title": raw}
        title = next((str(raw[k]).strip() for k in TITLE_KEYS if raw.get(k)), "") if isinstance(raw, dict) else ""
        if not title:
            raise ValueError(f"{number}번째 항목에 title(글 제목)이 없습니다")
        sentences = next((raw[k] for k in SENTENCE_KEYS if raw.get(k)), [])
        if isinstance(sentences, str):
            sentences = [sentences]
        if not isinstance(sentences, list) or not all(isinstance(s, str) for s in sentences):
            raise ValueError(f"{number}번째 항목의 sentences는 문장 목록이어야 합니다")
        unknown = set(raw) - {*TITLE_KEYS, *SENTENCE_KEYS, *IGNORED_KEYS}
        if unknown and not sentences:
            # 문장이 다른 이름으로 들어 있는데 모르고 패턴으로 지우는 일을 막는다
            raise ValueError(f"{number}번째 항목: 지울 문장은 sentences에 넣어 주세요 (모르는 이름: {sorted(unknown)})")
        items.append({"title": title, "sentences": [s for s in sentences if plain(s)]})
    return items


# ---------------------------------------------------------------- 공개된 글 읽기
def _get(nd, url: str) -> str:
    """천천히 읽는다. 짧은 시간에 많이 읽으면 네이버가 한동안 응답하지 않는다."""
    time.sleep(random.uniform(1, 2))
    try:
        data = nd.http_get(url, accept="*/*")
    except OSError as e:
        nd.log.warning("네이버가 응답하지 않아 30초 뒤 한 번 더 읽습니다: %s", e)
        time.sleep(30)
        data = nd.http_get(url, accept="*/*")
    return data.decode("utf-8", errors="replace")


def parse_post_date(text: str, now: datetime) -> date:
    """글 목록의 날짜 표시 → 날짜. "2026. 12. 24." 또는 하루가 안 된 글의 "8시간 전". 모르는 모양이면 CleanupError."""
    m = re.fullmatch(r"(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.?", text.strip())
    if m:
        return date(*map(int, m.groups()))
    m = re.fullmatch(r"(\d+)\s*(초|분|시간|일) 전", text.strip())
    if m:
        unit = {"초": "seconds", "분": "minutes", "시간": "hours", "일": "days"}[m.group(2)]
        return (now - timedelta(**{unit: int(m.group(1))})).date()
    if text.strip() in ("방금", "방금 전"):
        return now.date()
    raise CleanupError(f"글 목록의 날짜를 읽지 못했습니다: {text!r}")


def fetch_blog_posts(nd, blog_id: str, since: date | None = None, whole: bool = True) -> list:
    """블로그의 공개 글 [{"title", "log_no", "date"}, ...] (최근 글부터). since를 주면 날짜도 읽는다.
    whole이 False면 since 이후 글까지만 읽는다 (목록 파일은 제목으로 찾으므로 전부 읽어야 한다)."""
    posts, seen = [], set()
    now = datetime.now(nd.KST)
    for page_no in range(1, MAX_LIST_PAGES + 1):
        text = _get(nd, "https://blog.naver.com/PostTitleListAsync.naver?" + urllib.parse.urlencode({
            "blogId": blog_id, "viewdate": "", "currentPage": page_no,
            "categoryNo": 0, "parentCategoryNo": 0, "countPerPage": 30}))
        page_posts = []
        for log_no, title, added in re.findall(
                r'"logNo":"(\d+)","title":"([^"]*)"[^{}]*?"addDate":"([^"]*)"', text):
            if log_no in seen:
                continue
            seen.add(log_no)
            page_posts.append({
                "title": html_lib.unescape(urllib.parse.unquote_plus(title)), "log_no": log_no,
                "date": parse_post_date(added, now) if since else None})
        posts += page_posts
        if not page_posts or (since and not whole and all(p["date"] < since for p in page_posts)):
            break
    return posts


def public_paragraphs(nd, blog_id: str, log_no: str) -> list:
    """공개된 글의 문단(Paragraph) 목록. 본문을 읽지 못하면 CleanupError."""
    text = _get(nd, f"https://blog.naver.com/PostView.naver?blogId={blog_id}&logNo={log_no}")
    found = re.findall(r'<p class="se-text-paragraph[^>]*>(.*?)</p>', text, re.DOTALL)
    if not found:
        raise CleanupError("공개된 글의 본문을 읽지 못했습니다")
    return [parse_paragraph(p) for p in found]


def parse_paragraph(inner_html: str) -> Paragraph:
    text = html_lib.unescape(re.sub(r"<!--.*?-->|<[^>]+>", "", inner_html, flags=re.DOTALL))
    paragraph = Paragraph(text)
    # 본문은 fs16, 소제목은 fs19(굵게)로 들어간다 (naver_draft.py가 h 태그로 붙여넣은 결과)
    sizes = [int(n) for n in re.findall(r"se-fs-fs(\d+)", inner_html)]
    paragraph.heading = bool(sizes) and min(sizes) >= 19
    paragraph.link = "<a " in inner_html
    return paragraph


def sentences_in(paragraphs: list, sentences: list) -> list:
    return [plain(p[s:e]) for p in paragraphs for s, e in find_ranges(p, sentences)]


def leftovers(public: list, sentences: list) -> list:
    """공개된 글에 남아 있는 지울 글: 섹션 문단 + 섹션 밖의 문장."""
    section = [text for text, remove in find_section(public, sentences) if remove]
    return section + [s for s in sentences_in(public, sentences) if not any(s in text for text in section)]


# ---------------------------------------------------------------- 에디터에서 지우기
_PARAGRAPHS_JS = """() => [...document.querySelectorAll('.se-text-paragraph')]
    .filter(p => !p.closest('.se-documentTitle')).map(p => p.textContent)"""

# 지울 첫 글자가 보이게 스크롤하고, 그 글자의 화면 위치를 돌려준다 (offset은 UTF-16 기준)
_LOCATE_JS = """([index, offset]) => {
    const p = [...document.querySelectorAll('.se-text-paragraph')]
        .filter(p => !p.closest('.se-documentTitle'))[index];
    if (!p) return null;
    p.scrollIntoView({ block: 'center' });
    const walker = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
        if (offset < node.length) {
            const range = document.createRange();
            range.setStart(node, offset);
            range.setEnd(node, offset + 1);
            const box = range.getClientRects()[0];
            const base = p.getBoundingClientRect();
            return box ? { x: box.left - base.left, y: box.top - base.top + box.height / 2 } : null;
        }
        offset -= node.length;
    }
    return null;
}"""


def _utf16(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def delete_range(page, frame, index: int, start: int, end: int) -> None:
    """index번째 문단의 [start, end)를 키보드로 선택해 지운다. 지운 뒤 모든 문단이 예상과 같아야 한다."""
    before = frame.evaluate(_PARAGRAPHS_JS)
    text = before[index]
    spot = frame.evaluate(_LOCATE_JS, [index, _utf16(text[:start])])
    if spot is None:
        raise CleanupError("지울 문장의 화면 위치를 찾지 못했습니다")
    page.wait_for_timeout(300)
    body = frame.locator(".se-text-paragraph:not(.se-documentTitle .se-text-paragraph)").nth(index)
    body.click(position={"x": spot["x"] + 1, "y": spot["y"]}, timeout=5000)
    page.wait_for_timeout(200)
    for _ in range(end - start):
        page.keyboard.press("Shift+ArrowRight")
    page.wait_for_timeout(200)
    selected = frame.evaluate("() => String(window.getSelection())")
    # 스마트에디터는 선택을 자기 방식으로 그려 여기서는 빈 글로 읽힌다. 그때는 지운 뒤 문단 대조로 확인한다.
    if plain(selected) and plain(selected) != plain(text[start:end]):
        raise CleanupError(f"선택된 글이 지울 문장과 다릅니다 (선택됨: {plain(selected)[:60]!r})")
    page.keyboard.press("Delete")
    page.wait_for_timeout(500)
    expected = list(before)
    expected[index] = text[:start] + text[end:]
    _require_same(frame, expected)


_SAME_COMPONENT_JS = """(index) => {
    const all = [...document.querySelectorAll('.se-text-paragraph')].filter(p => !p.closest('.se-documentTitle'));
    return index > 0 && all[index].closest('.se-component') === all[index - 1].closest('.se-component');
}"""


def remove_blank_line(page, frame, index: int) -> None:
    """비어 있는 index번째 문단을 백스페이스로 없앤다. 바로 앞이 이미지 등이면 빈 줄로 둔다."""
    before = frame.evaluate(_PARAGRAPHS_JS)
    if not frame.evaluate(_SAME_COMPONENT_JS, index):
        return
    frame.locator(".se-text-paragraph:not(.se-documentTitle .se-text-paragraph)").nth(index).click(timeout=5000)
    page.keyboard.press("End")
    for _ in range(3):  # 빈 줄에 공백 글자가 들어 있으면 그것부터 지워진다
        page.keyboard.press("Backspace")
        page.wait_for_timeout(200)
        if len(frame.evaluate(_PARAGRAPHS_JS)) < len(before):
            break
    _require_same(frame, before[:index] + before[index + 1:])


def _require_same(frame, expected: list) -> None:
    now = frame.evaluate(_PARAGRAPHS_JS)
    if [plain(p) for p in now] != [plain(p) for p in expected]:
        raise CleanupError("지운 뒤 본문이 예상과 다릅니다")


def _component_count(frame) -> int:
    return frame.locator(".se-component").count()


def open_editor(nd, page, blog_id: str, log_no: str):
    """글 수정 화면을 열고 본문이 다 뜰 때까지 기다린다. 에디터 프레임을 돌려준다."""
    page.goto(f"https://blog.naver.com/{blog_id}?Redirect=Update&logNo={log_no}",
              wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(2500)
    if nd.page_has_security_challenge(page):
        raise CleanupError("보안 확인 또는 로그인 화면이 떠서 멈춥니다")
    nd.dismiss_draft_popup(page)
    last = None
    for _ in range(20):
        frame = nd.editor_frame(page)
        try:
            now = (frame.evaluate(_PARAGRAPHS_JS), _component_count(frame))
        except Exception:  # noqa: BLE001 — 프레임이 아직 바뀌는 중
            now = None
        if now and any(plain(p) for p in now[0]) and now == last:
            return frame
        last = now
        page.wait_for_timeout(1000)
    raise CleanupError("수정 화면의 본문이 뜨지 않았습니다")


def edit_post(nd, page, blog_id: str, log_no: str, sentences: list, public: list) -> dict:
    """수정 화면에서 문장을 지우고 확인까지 한다 (저장은 하지 않는다)."""
    frame = open_editor(nd, page, blog_id, log_no)
    paragraphs = frame.evaluate(_PARAGRAPHS_JS)
    # 수정 화면이 이 글이 맞는지: 지울 문장이 공개된 글에서 본 것과 같아야 한다
    if sentences_in(paragraphs, sentences) != sentences_in(public, sentences):
        raise CleanupError("수정 화면의 지울 문장이 공개된 글과 다릅니다")
    components = _component_count(frame)
    whole = section_indexes(paragraphs, find_section(public, sentences))
    expected, changed = list(paragraphs), []
    for index in range(len(paragraphs) - 1, -1, -1):  # 줄이 없어져도 앞 번호는 그대로이게 아래부터
        text = paragraphs[index]
        if index in whole:
            if plain(text):
                delete_range(page, frame, index, 0, len(text))
                changed.append({"before": text, "after": ""})
            remove_blank_line(page, frame, index)
            now = frame.evaluate(_PARAGRAPHS_JS)
            if len(now) < len(expected):
                del expected[index]
            else:
                expected[index] = ""
            continue
        ranges = find_ranges(text, sentences)
        if not ranges:
            continue
        for start, end in reversed(ranges):
            delete_range(page, frame, index, start, end)
        expected[index] = cut(text, ranges)
        changed.append({"before": text, "after": expected[index]})
    page.wait_for_timeout(1000)
    _require_same(frame, expected)
    if _component_count(frame) != components:
        raise CleanupError("지운 뒤 이미지·구분선 등의 수가 달라졌습니다")
    if not changed or sentences_in(expected, sentences):
        raise CleanupError("지울 문장이 아직 남아 있습니다")
    return {"changed": changed[::-1]}


def save_post(nd, page, blog_id: str, log_no: str, sentences: list) -> bool:
    """발행 창에서 저장하고, 공개된 글에서 문장이 없어졌는지 확인한다."""
    if not nd.open_publish_panel(page) or not nd.ensure_publish_panel_open(page):
        raise CleanupError("발행 창을 열지 못했습니다")
    if not nd.click_publish_button(page):
        raise CleanupError("발행 버튼을 누르지 못했습니다")
    for _ in range(10):
        page.wait_for_timeout(3000)
        try:
            if not leftovers(public_paragraphs(nd, blog_id, log_no), sentences):
                return True
        except Exception:  # noqa: BLE001 — 저장 직후 잠깐 못 읽을 수 있다
            continue
    return False


# ---------------------------------------------------------------- 실행
def _load_state(path) -> dict:
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _save_state(path, state: dict) -> None:
    tmp = path.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


def _login(nd, context, page, cfg: dict) -> bool:
    nd.restore_login_state(context)
    saved = nd.load_credentials()
    if saved is not None:
        nd.switch_account_if_needed(context, page, saved[0], when_unknown=False)
    if nd.is_logged_in(context, page):
        return True
    if saved is not None and nd.attempt_auto_login(context, page, saved[0], saved[1], cfg["blogId"]) == "success":
        nd.save_login_state(context)
        nd.save_login_account(saved[0])
        return True
    nd.log.error("네이버 로그인이 되어 있지 않습니다. 네이버작업 탭 ②에서 로그인한 뒤 다시 실행해 주세요.")
    return False


def find_targets(nd, blog_id: str, items: list | None, period: tuple | None, limit: int = 0) -> tuple:
    """목록(items)과 기간(period)의 글을 합쳐 지울 문장이 있는 글만 고른다. (대상 목록, 읽기 실패 수)
    limit을 주면 그만큼 찾았을 때 그만 읽는다."""
    log = nd.log
    posts = fetch_blog_posts(nd, blog_id, period[0] if period else None, whole=items is not None)
    if not posts:
        raise CleanupError(f"블로그({blog_id})의 글 목록을 읽지 못했습니다")
    by_title = {}
    for post in posts:
        by_title.setdefault(nd.normalize_title(post["title"]), []).append(post["log_no"])
    merged, missing = {}, 0  # 글 번호 → {"title", "sentences"}
    if period:
        for p in posts:
            if period[0] <= p["date"] <= period[1]:
                merged[p["log_no"]] = {"title": p["title"], "sentences": [ALL_PATTERNS]}
        log.info("블로그 %s: %s ~ %s에 발행된 글 %d개", blog_id, *period, len(merged))
    if items is not None:
        found_count = 0
        for item in items:
            log_nos = by_title.get(nd.normalize_title(item["title"]), [])
            if not log_nos:
                missing += 1
                log.info("이 블로그에 없음: %s", item["title"])
            for log_no in log_nos:
                found_count += 1
                entry = merged.setdefault(log_no, {"title": item["title"], "sentences": []})
                entry["sentences"] = entry["sentences"] + (item["sentences"] or [ALL_PATTERNS])
        log.info("블로그 %s: 목록 파일의 글 %d개", blog_id, found_count)
    log.info("모두 %d개를 확인합니다. (글마다 1~2초)", len(merged))
    targets, failed = [], 0
    for log_no, item in merged.items():
        if limit and len(targets) >= limit:
            log.info("%d편을 찾아 나머지 글은 확인하지 않습니다.", limit)
            break
        try:
            paragraphs = public_paragraphs(nd, blog_id, log_no)
            found = leftovers(paragraphs, item["sentences"])
        except OSError as e:
            raise CleanupError(f"네이버가 응답하지 않습니다. 한두 시간 뒤 다시 실행해 주세요 ({e})") from e
        except Exception as e:  # noqa: BLE001
            failed += 1
            log.error("읽기 실패: %s (%s)", item["title"], e)
            continue
        if not found:
            log.info("지울 문장 없음: %s", item["title"])
            continue
        log.info("지울 문장 %d개: %s (https://blog.naver.com/%s/%s)", len(found), item["title"], blog_id, log_no)
        for sentence in found:
            log.info("   - %s", sentence)
        targets.append({**item, "log_no": log_no, "public": paragraphs})
    log.info("확인 끝: 글 %d개 중 고칠 글 %d개, 목록 중 이 블로그에 없는 글 %d개, 읽기 실패 %d개",
             len(merged), len(targets), missing, failed)
    return targets, failed


def parse_period(start: str, end: str) -> tuple:
    """("2026-12-01", "2026-12-31") → 날짜 둘. 형식이나 순서가 틀리면 ValueError."""
    period = tuple(datetime.strptime(text.strip(), "%Y-%m-%d").date() for text in (start, end))
    if period[0] > period[1]:
        raise ValueError("시작 날짜가 끝 날짜보다 늦습니다")
    return period


def run(nd, cfg: dict, list_path: str, mode: str, limit: int = 0, start: str = "", end: str = "") -> int:
    log = nd.log
    blog_id = cfg["blogId"]
    items = period = None
    try:
        if start or end:
            period = parse_period(start, end)
    except ValueError as e:
        log.error("기간을 읽지 못했습니다: %s", e)
        return 1
    try:
        if list_path:
            items = load_list(list_path)
    except (OSError, ValueError) as e:
        log.error("목록 파일을 읽지 못했습니다: %s", e)
        return 1
    try:
        targets, failed = find_targets(nd, blog_id, items, period, limit)
    except Exception as e:  # noqa: BLE001
        log.error("블로그 글을 확인하지 못했습니다: %s", e)
        return 1
    if mode == "check" or not targets:
        return 1 if failed else 0

    from playwright.sync_api import sync_playwright

    state_path = nd.BASE_DIR / STATE_NAME
    try:
        state = _load_state(state_path)
    except (OSError, ValueError) as e:
        log.error("정리 기록(%s)을 읽지 못해 멈춥니다: %s", STATE_NAME, e)
        return 1
    done = 0
    with sync_playwright() as p:
        context = nd.launch_context(p, cfg)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.on("dialog", lambda d: d.accept())
            if not _login(nd, context, page, cfg):
                return 1
            for index, target in enumerate(targets):
                if limit and done >= limit:
                    break
                if index:
                    nd.page_wait_with_log(page, random.uniform(20, 60), "글 사이 대기")
                if nd.LOCK_PATH.exists():
                    nd.LOCK_PATH.touch()  # 30분이 넘어도 다른 실행이 끼어들지 않게 한다
                title, log_no = target["title"], target["log_no"]
                key = f"{blog_id}/{log_no}"
                try:
                    result = edit_post(nd, page, blog_id, log_no, target["sentences"], target["public"])
                    if mode == "rehearse":
                        log.info("연습 성공 (저장하지 않음): %s", title)
                        done += 1
                        continue
                    # 저장 버튼을 누르기 전에 원래 문단부터 남긴다
                    state[key] = {"title": title, "status": "saving", "changed": result["changed"],
                                  "saved_at": datetime.now(nd.KST).isoformat(timespec="seconds")}
                    _save_state(state_path, state)
                    saved = save_post(nd, page, blog_id, log_no, target["sentences"])
                    state[key]["status"] = "done" if saved else "unconfirmed"
                    _save_state(state_path, state)
                    if not saved:
                        raise CleanupError("저장됐는지 확인하지 못했습니다. 블로그에서 직접 확인해 주세요")
                    done += 1
                    log.info("정리 완료: %s (https://blog.naver.com/%s)", title, key)
                except Exception as e:  # noqa: BLE001
                    # 에디터 구조가 바뀌었거나 로그인이 막혔을 수 있으므로 다음 글로 넘어가지 않고 멈춘다
                    log.error("실패해서 멈춥니다: %s (%s)", title, e)
                    nd.screenshot(page, "cleanup_fail")
                    return 1
            log.info("전체 끝: %d개 %s", done, "연습함" if mode == "rehearse" else "정리함")
            return 1 if failed else 0
        finally:
            context.close()
