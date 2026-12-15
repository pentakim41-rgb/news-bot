# -*- mode: python ; coding: utf-8 -*-
# naver_draft.exe 빌드 설정 (네이버작업 탭이 실행하는 네이버 블로그 자동화)
# 빌드: python -m PyInstaller --noconfirm naver_draft.spec  → dist/naver_draft.exe
# 배포 zip에서는 naver-draft-automation/naver_draft.exe 위치에 둔다.
# 시작 파일 naver_draft_exe.py가 저장 경로를 exe 옆으로 맞춘 뒤 naver_draft.py를 실행한다.
from PyInstaller.utils.hooks import collect_data_files

block_cipher = None

a = Analysis(
    ['naver-draft-automation/naver_draft_exe.py'],
    pathex=['naver-draft-automation'],
    binaries=[],
    datas=collect_data_files('playwright'),
    hiddenimports=[
        'naver_draft',
        'playwright',
        'playwright.sync_api',
        'playwright._impl',
        'PIL',
        'PIL.Image',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter',
        'torch',
        'torchaudio',
        'tensorflow',
        'scipy',
        'numba',
        'llvmlite',
        'pandas',
        'numpy',
        'matplotlib',
        'sklearn',
        'IPython',
        'notebook',
        'pytest',
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='naver_draft',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    # 콘솔 프로그램으로 만든다: news-bot이 출력을 읽고 로그인 정보를 표준입력으로 넘긴다.
    # news-bot은 CREATE_NO_WINDOW로 실행하므로 검은 창은 뜨지 않는다.
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
