# CLAUDE.md

네이트/구글 트렌드 뉴스를 AI로 재작성해 블로그용 HTML을 만드는 Windows용 Tkinter 프로그램입니다.
저장소: https://github.com/pentakim41-rgb/news-bot (Public). 답변과 안내는 한국어로 합니다.

## 비밀정보 규칙 (가장 중요)
- `config.json`, `config_*.json`(예: `config_배포용.json`), `data/`, `github_uploaded_log.json`은 절대 커밋하지 않는다. `.gitignore`에 들어 있다.
- 새 설정 키를 추가하면 `config_manager.DEFAULT_CONFIG`와 `config.example.json`(모든 값 비움)을 함께 갱신한다.
- 코드에 토큰, API 키, 비밀번호를 하드코딩하지 않는다. 커밋 전 `git diff --cached`에서 `ghp_`, `github_pat_`, `AIza`, `hf_` 등 패턴을 검사한다.
- 토큰 값을 출력하거나 채팅에 옮기지 않는다. 확인이 필요하면 형식과 길이, 권한만 본다.

## 릴리스 절차
사용자가 "릴리스/커밋/푸시 해줘"라고 하면 아래 순서로 진행한다.

**버전 이름 규칙:** 버전은 `news-bot_년도월일시분` 하나로 관리한다 (예: 2026-11-29 22:04 → `news-bot_202611292204`). 릴리스를 시작할 때 시각을 한 번 정하고, 아래 모든 곳에 **같은 이름**을 쓴다. `v1.0.x` 같은 숫자 버전은 더 이상 쓰지 않는다 (`v1.0.3`까지가 예전 형식).

| 쓰는 곳 | 값 |
|---|---|
| `updater.py`의 `APP_VERSION` | `news-bot_년도월일시분` |
| 커밋 메시지 첫 줄 | `news-bot_년도월일시분: 요약` |
| git 태그 (푸시) | `news-bot_년도월일시분` |
| GitHub 릴리스 태그·제목 | `news-bot_년도월일시분` |
| zip 파일 / zip 안 최상위 폴더 | `news-bot_년도월일시분.zip` / `news-bot_년도월일시분/` |

버전 비교(`updater.is_newer`)는 이름 속 숫자로 하므로 나중 시각이 새 버전이고, 예전 `v1.0.3` exe도 새 형식을 새 버전으로 인식한다. 화면 표시는 `updater.display_version()`을 쓴다.

**저장소:** 깃허브 탭 ③(소스로 실행할 때만 보이고 배포용 exe에는 숨김, `gui.SHOW_PROGRAM_REPOS`)에서 정한 값(`config.json`의 `program_push_repo`, `program_release_repo`)을 쓴다. 시작할 때 읽어서 사용자에게 알린다:
`PUSH_REPO=$(python -c "import config_manager as c; print(c.get_program_repo('push'))")`, `RELEASE_REPO=$(python -c "import config_manager as c; print(c.get_program_repo('release'))")`.
- `config_배포용.json`의 `program_release_repo`를 `RELEASE_REPO`와 같게 맞춘다. 안 맞추면 배포판이 예전 저장소에서 새 버전을 찾는다.
- 릴리스 저장소는 Public이어야 한다 (업데이트 확인이 토큰 없이 읽는다).
- 이미 배포된 exe는 자기 config의 저장소(없으면 `pentakim41-rgb/news-bot`)를 계속 본다. 릴리스 저장소를 바꾸면 사용자에게 이 점을 알린다.

1. **버전 정하기:** `NAME="news-bot_$(date +%Y%m%d%H%M)"`. `updater.py`의 `APP_VERSION`을 `NAME`으로 바꾼다. 안 맞추면 로그인 창의 업데이트 알림이 잘못 표시된다.
2. **커밋·푸시·태그:** `git add -A` 후 비밀 패턴 검사 → 커밋 (`$NAME: 요약`) → `git push https://github.com/$PUSH_REPO.git main` → `git tag $NAME` → `git push https://github.com/$PUSH_REPO.git $NAME`.
3. **빌드 (exe 2개):**
   - `python -m PyInstaller --noconfirm "네이버블로그AI자동글쓰기.spec"` → `dist/네이버블로그AI자동글쓰기.exe`
   - `python -m PyInstaller --noconfirm naver_draft.spec` → `dist/naver_draft.exe` (네이버작업 탭용. 시작 파일은 `naver-draft-automation/naver_draft_exe.py`)
   - `build_release.bat`은 사용자 요청으로 수정하지 않는다.
4. **배포 config 검사:** zip에는 `config_배포용.json`을 `config.json`으로 넣는다. 넣기 전에 확인:
   - `github_login_token`이 Fine-grained(`github_pat_`)인지. Classic(`ghp_`) 토큰이면 **중단하고 사용자에게 알린다** (계정 전체 쓰기 권한이 공개됨).
   - 읽기 전용인지: `navermake`의 `users.json`에 일부러 틀린 sha(`"0"*40`)로 PUT → **403이면 읽기 전용**(정상), 409/422면 쓰기 권한이 있으므로 중단.
   - API 키, 업로드 토큰, `saved_id`/`saved_pw` 값이 비어 있는지.
5. **zip 만들기:** zip 이름은 `$NAME.zip`이다 (1번에서 정한 이름, zip 만드는 시각이 아님).
   Windows 경로 길이 제한 때문에 짧은 경로 `C:\nbpkg\$NAME\`에서 구성하고 Python `zipfile`로 압축한다 (Git Bash의 `tar -a`는 zip이 아닌 tar를 만들고, `Compress-Archive`는 긴 경로에서 실패한다).
   - 구성: exe, `config.json`(= `config_배포용.json`), `배포_안내.txt`, `github_uploaded_log.json`(`{}`), 빈 `data/` 하위 폴더 5개(`scraped_news`, `rewritten_news`, `image_prompts`, `images`, `html_output`), `ms-playwright/`, `naver-draft-automation/naver_draft.exe`.
   - `naver-draft-automation/`에는 `naver_draft.exe`만 넣는다. 개인 정보(`credentials.json`, `login_state.json`, `login_account.json`, `chrome-profile/`, 2·3번 계정용 `credentials_2.json`·`login_state_2.json`·`login_account_2.json`·`chrome-profile-2/` 등, `account_turn.json`, `state.json`, `cleanup_state.json`, `*cleanup-list*.json`, `config.json`, `logs/`, `tmp_images/`)는 절대 넣지 않는다. `config.json`이 없으면 기본값으로 실행된다.
   - 메인 exe를 exe로 실행할 때 `naver_draft.exe`가 있으면 그것을 실행하고, 없으면 `python naver_draft.py`로 실행한다 (`naver_runner.use_exe`). 소스로 실행할 때는 항상 python이다.
   - 이전 버전 스테이징 폴더가 있으면 이름을 바꿔 재사용하고 exe 2개와 config만 교체한다. 예전 이름의 메인 exe(`네이트뉴스AI블로그.exe`, 202612202120까지 쓰던 이름)가 남아 있으면 지운다.
   - 결과: 프로젝트 폴더 최상위 `$NAME.zip`. 압축 후 손상 검사와 config 재검사를 한다.
6. **GitHub 릴리스:** `gh release create $NAME $NAME.zip -R $RELEASE_REPO --title $NAME --notes-file <파일>`. 릴리스 설명에 적는 파일 이름도 같은 이름으로 쓴다.
   - 한글 여러 줄 설명은 `--notes`로 넘기면 깨지므로 반드시 `--notes-file`을 쓴다.
   - Git Bash에서는 `gh`가 PATH에 없을 수 있다: `"/c/Program Files/GitHub CLI/gh.exe"`.
7. **정리 (항상):**
   - **GitHub 릴리스는 최근 2개만** 남기고 삭제한다: `gh release delete <tag> -R $RELEASE_REPO --yes`. git 태그는 지우지 않는다(`--cleanup-tag` 쓰지 않음).
   - **프로젝트 폴더의 `news-bot_*.zip`은 최신 3개만** 남기고 삭제한다. 이름의 시각 순으로 판단한다.
   - 무엇을 지웠는지 사용자에게 보고한다.

## 알아둘 구조
- `updater.py`: 깃허브 탭 ③ '릴리스할 저장소'의 GitHub 최신 릴리스 조회 및 zip 다운로드. 첨부 파일 중 `.zip`이면 이름과 관계없이 받는다. 로그인 창 상단의 "현재 버전 / 최신 버전 [다운로드]"가 사용한다.
- `google_trends_scraper.py`: 구글 트렌드 RSS(`trends.google.co.kr/trending/rss`)가 1순위, 실패 시 Playwright 화면 수집. 제목에 한글이 없는 기사는 제외한다.
- 썸네일 스타일 "텍스트 썸네일"은 AI 이미지 생성 없이 `thumbnail_maker`로 제목 PNG를 만든다.
- AI 이미지 스타일은 글마다 이미지를 최대 3장 만든다. `ai_writer`가 소제목 1~3번째에 맞춘 `image_prompts` 3개를 받고, `html_builder`가 N번째 이미지를 N번째 `##` 소제목 아래에 넣는다. 1번째 이미지만 실패 시 텍스트 썸네일로 대신하고, 2·3번째는 실패하면 뺀다(`generate_thumbnail(allow_fallback=False)`).
- 로그인 DB는 `pentakim41-rgb/navermake`의 `users.json`. 일반 로그인은 읽기만 하고, 계정 추가·삭제·비밀번호 변경(관리자 웹)만 쓰기 토큰이 필요하다.
- 네이버작업 탭 계정은 3개다. 체크한 계정마다 `naver_draft.py`를 차례로 실행하고, 한 글은 한 계정에만 쓴다(처리 기록 `state.json` 공유, 글 이름으로 구분). 글을 가져올 저장소는 계정마다 따로 정하고(`naver-draft-automation/config.json`의 `repo`/`repo_2`/`repo_3`, 환경변수 `NAVER_REPO`로 전달), 같은 저장소를 쓰는 계정끼리는 글을 나눠 쓴다. `repo_2`/`repo_3` 키가 없는 예전 설정은 `repo`를 같이 쓴다. 주제(`topic`/`topic_2`/`topic_3`)는 구분용 표시일 뿐이다. 1번은 예전 파일 그대로, 2·3번은 환경변수 `NAVER_ACCOUNT_SLOT`/`NAVER_BLOG_ID`로 `credentials_2.json`, `chrome-profile-2` 등 전용 파일을 쓴다(`naver_draft.apply_account_slot`). 계정당 글 수는 `NAVER_MAX_POSTS`. 체크는 `config.json`의 `naver_accounts_enabled`, 블로그 아이디는 `naver-draft-automation/config.json`의 `blogId`/`blogId_2`/`blogId_3`.
- `naver-draft-automation/experience_cleanup.py`: 블로그글 수정 탭(지금은 비활성, `gui.BLOG_EDIT_TAB_ENABLED = False`)의 경험 문장 정리(메뉴마다 체크박스로 적용 여부를 정하고 💾 설정 저장 후 ▶ 실행). `naver_draft.py --clean-from 날짜 --clean-to 날짜`(기간)이나 `--clean-experience 목록.json`(둘 다 쓰면 합침)에 `--clean-mode check|rehearse|apply`를 붙여 실행한다. 기간으로 고르면 패턴으로 찾는다. 목록은 `[{"title", "sentences"}]`이고, `sentences`가 없으면 패턴으로 찾는다. 소제목이 "직접 겪어보며 느낀 점"이면 섹션을 통째로 지운다. 네이버는 짧은 시간에 많이 읽으면 한동안 응답하지 않으므로 글마다 1~2초 쉰다. 본문을 통째로 바꾸지 않고 문장만 선택해 지우며, 지운 뒤 문단이 예상과 다르면 저장하지 않는다. 원래 문단은 `cleanup_state.json`에 남긴다.
- `repo_size_monitor.py`: 깃허브 탭 업로드 저장소들과 네이버작업 탭 계정들의 저장소 용량을 3일에 한 번(켤 때·업로드 성공 때 마지막 확인 `github_size_checked_at`에서 3일이 지났으면) 확인해 800MB·900MB에서 저장소마다 한 번씩 알린다. 알린 기록은 `config.json`의 `github_size_alerts`. 사용자는 알림을 받으면 새 저장소로 바꾼다.
- 관리자 웹(`admin_web.py`, 127.0.0.1:5000)은 따로 로그인하지 않는다. 관리자모드 팝업에서 `users.json`의 관리자 계정으로 인증되면 `start_admin_server()`가 한 번만 쓰는 입장권(2분)을 주소에 붙여 브라우저를 열고, 입장권을 확인한 브라우저 세션만 들여보낸다. 주소만 쳐서 들어오면 403. (예전 `admin_web_user`/`admin_web_pass` 설정은 없어졌다)

## 보안 관련 미해결 사항
- `users.json`이 공개 저장소(`navermake`)에 있어 아이디 목록과 비밀번호 해시가 공개돼 있다. 비공개 저장소로 이전을 권고 중이다.
- 예전 배포 config에 있던 Classic `repo` 토큰은 폐기 권고 중이다.

## 여러 PC에서 작업할 때
- 작업 시작 전 `git pull`.
- 새 PC에서는 `git clone` 후 `config.json`, `config_배포용.json`, `data/`를 USB 등으로 직접 옮긴다 (git에 없음).
- Claude 기억 파일은 `claude-memory/`에 있다 (git에 없음, 공개 저장소라 커밋 금지). `~/.claude/projects/d---------news-bot/memory`가 이 폴더로 연결(정션)되어 있다. 새 PC에서는 이 폴더도 옮긴 뒤 `claude-memory/새PC_기억연결.bat`을 한 번 실행한다 (프로젝트 경로는 어디든 된다. 폴더를 옮기면 다시 실행).
- 환경: `pip install -r requirements.txt pyinstaller`, `python -m playwright install chromium`, `winget install GitHub.cli` 후 `gh auth login`.
