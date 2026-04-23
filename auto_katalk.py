"""
카카오톡 자동 발송기 프로그램
- PC 카카오톡을 자동으로 제어하여 메시지를 발송합니다.
- 대화방 목록 관리, 메시지 입력, 간격 설정, 예약 발송 기능을 제공합니다.
"""

import tkinter as tk
from tkinter import ttk, messagebox, filedialog, scrolledtext
import threading
import time
import json
import os
import sys
import datetime
import ctypes
from pathlib import Path

try:
    import pyautogui
    import pyperclip
    import win32gui
    import win32con
    import win32api
    import win32clipboard
    import struct
except ImportError:
    messagebox.showerror(
        "모듈 없음",
        "필요한 모듈이 설치되지 않았습니다.\n"
        "pip install pyautogui pyperclip pywin32 를 실행해주세요."
    )
    sys.exit(1)

# 고DPI 지원
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

# pyautogui 안전 설정
pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.05

# ─── 설정 파일 경로 ─────────────────────────────────────────────
# PyInstaller exe에서도 exe 위치 기준으로 config 저장
if getattr(sys, 'frozen', False):
    CONFIG_DIR = Path(sys.executable).parent
else:
    CONFIG_DIR = Path(__file__).parent
CONFIG_FILE = CONFIG_DIR / "config.json"
LOG_FILE = CONFIG_DIR / "send_log.txt"


# ─── 카카오톡 제어 엔진 (Win32 API 직접 제어) ────────────────────
class KakaoTalkEngine:
    """PC 카카오톡 창을 Win32 API로 직접 제어하여 메시지를 발송하는 엔진"""

    WM_SETTEXT = 0x000C
    WM_KEYDOWN = 0x0100
    WM_KEYUP = 0x0101
    VK_RETURN = 0x0D
    EM_REPLACESEL = 0x00C2

    @staticmethod
    def find_kakao_main():
        """카카오톡 메인 창 핸들을 찾습니다."""
        return win32gui.FindWindow(None, "카카오톡")

    @staticmethod
    def find_chat_window(room_name):
        """특정 이름의 채팅방 창을 찾습니다. (정확 일치 우선, 포함 매칭 차선)"""
        exact = []
        partial = []

        def enum_cb(hwnd, _):
            if win32gui.IsWindowVisible(hwnd):
                cls = win32gui.GetClassName(hwnd)
                title = win32gui.GetWindowText(hwnd)
                if cls == "EVA_Window_Dblclk" and title != "카카오톡" and title:
                    if title == room_name:
                        exact.append(hwnd)
                    elif room_name in title:
                        partial.append(hwnd)

        win32gui.EnumWindows(enum_cb, None)

        if exact:
            return exact[0]
        if partial:
            return partial[0]
        return None

    @staticmethod
    def find_edit_in_chat(chat_hwnd):
        """채팅방 내 메시지 입력창(RICHEDIT50W)을 찾습니다."""
        edit = win32gui.FindWindowEx(chat_hwnd, None, "RICHEDIT50W", None)
        return edit

    @staticmethod
    def activate_window(hwnd):
        """창을 활성화합니다."""
        try:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(hwnd)
            time.sleep(0.3)
            return True
        except Exception:
            try:
                # SetForegroundWindow 권한 우회
                win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
                ctypes.windll.user32.SetForegroundWindow(hwnd)
                time.sleep(0.3)
                return True
            except Exception:
                return False

    @staticmethod
    def find_search_edit(kakao_hwnd):
        """카카오톡 메인 창에서 검색바 Edit 컨트롤을 찾습니다."""
        result = []

        def enum_child(hwnd, lst):
            if win32gui.GetClassName(hwnd) == "Edit" and win32gui.IsWindowVisible(hwnd):
                r = win32gui.GetWindowRect(hwnd)
                w, h = r[2] - r[0], r[3] - r[1]
                if w > 50 and h > 10:  # 검색바는 크기가 있는 Edit
                    lst.append(hwnd)

        win32gui.EnumChildWindows(kakao_hwnd, enum_child, result)
        return result[0] if result else None

    # 사용자 설정 좌표 (카카오톡 창 기준 상대좌표)
    # GUI에서 "좌표 설정" 버튼으로 설정
    search_bar_pos = None     # 검색바 클릭 위치 (x, y)
    first_result_pos = None   # 검색 결과 첫 항목 위치 (x, y)
    search_close_pos = None   # 검색 닫기(X) 버튼 위치 (x, y)

    @staticmethod
    def open_chat_room(room_name):
        """친구 탭 검색바 → 이름 입력 → 결과 더블클릭으로 대화창을 엽니다."""
        if not KakaoTalkEngine.search_bar_pos or not KakaoTalkEngine.first_result_pos:
            return False, "좌표가 설정되지 않았습니다. '좌표 설정' 버튼을 먼저 눌러주세요."

        kakao = KakaoTalkEngine.find_kakao_main()
        if not kakao:
            return False, "카카오톡 창을 찾을 수 없습니다."

        if not KakaoTalkEngine.activate_window(kakao):
            return False, "카카오톡 창을 활성화할 수 없습니다."

        time.sleep(0.5)
        rect = win32gui.GetWindowRect(kakao)

        sb = KakaoTalkEngine.search_bar_pos
        fr = KakaoTalkEngine.first_result_pos

        # 1. 검색바 클릭
        pyautogui.click(rect[0] + sb[0], rect[1] + sb[1])
        time.sleep(0.3)

        # 2. 검색어 입력 (Ctrl+A 금지 - 카카오톡 친구추가 단축키)
        pyautogui.press("home")
        time.sleep(0.03)
        pyautogui.hotkey("shift", "end")
        time.sleep(0.03)
        pyperclip.copy(room_name)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(1.0)

        # 3. 검색 결과 첫 번째 항목 더블클릭
        pyautogui.doubleClick(rect[0] + fr[0], rect[1] + fr[1])
        time.sleep(1.5)

        return True, "대화방 열기 시도"

    @staticmethod
    def send_text_to_edit(edit_hwnd, text):
        """채팅 입력창에 텍스트를 입력하고 전송합니다."""
        # pyautogui로 직접 입력 (win32 WM_PASTE가 안 먹힐 때 대비)
        pyperclip.copy(text)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.2)
        pyautogui.press("enter")
        time.sleep(0.2)

    @staticmethod
    def find_foreground_chat():
        """현재 활성(포그라운드) 창이 카카오톡 채팅방이면 반환합니다."""
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return None
        cls = win32gui.GetClassName(hwnd)
        title = win32gui.GetWindowText(hwnd)
        if cls == "EVA_Window_Dblclk" and title and title != "카카오톡":
            # RICHEDIT50W가 있는지 확인 (채팅방인지)
            edit = win32gui.FindWindowEx(hwnd, None, "RICHEDIT50W", None)
            if edit:
                return hwnd
        return None

    @staticmethod
    def open_and_get_chat(room_name):
        """대화방을 열고 (chat_hwnd, edit_hwnd) 반환. 실패 시 (None, 에러메시지)."""
        chat_hwnd = KakaoTalkEngine.find_chat_window(room_name)

        if not chat_hwnd:
            success, msg = KakaoTalkEngine.open_chat_room(room_name)
            if not success:
                return None, msg

            for _ in range(3):
                time.sleep(0.5)
                chat_hwnd = KakaoTalkEngine.find_chat_window(room_name)
                if chat_hwnd:
                    break

            if not chat_hwnd:
                chat_hwnd = KakaoTalkEngine.find_foreground_chat()

            if not chat_hwnd:
                return None, f"[{room_name}] 채팅방 창을 찾을 수 없습니다."

        KakaoTalkEngine.activate_window(chat_hwnd)
        time.sleep(0.3)

        edit_hwnd = KakaoTalkEngine.find_edit_in_chat(chat_hwnd)
        if not edit_hwnd:
            return None, f"[{room_name}] 메시지 입력창을 찾을 수 없습니다."

        return chat_hwnd, edit_hwnd

    @staticmethod
    def close_and_clear_search(chat_hwnd):
        """대화창 닫고 검색 닫기 버튼(X)을 클릭합니다."""
        win32gui.PostMessage(chat_hwnd, win32con.WM_CLOSE, 0, 0)
        time.sleep(0.3)

        # 검색 닫기(X) 좌표가 설정되어 있으면 클릭
        if KakaoTalkEngine.search_close_pos:
            kakao = KakaoTalkEngine.find_kakao_main()
            if kakao:
                KakaoTalkEngine.activate_window(kakao)
                time.sleep(0.2)
                rect = win32gui.GetWindowRect(kakao)
                sc = KakaoTalkEngine.search_close_pos
                pyautogui.click(rect[0] + sc[0], rect[1] + sc[1])
                time.sleep(0.3)

    @staticmethod
    def copy_image_to_clipboard(image_path):
        """이미지를 비트맵으로 클립보드에 복사합니다 (Pillow + win32clipboard)."""
        abs_path = os.path.abspath(image_path)
        if not os.path.exists(abs_path):
            return False, f"파일 없음: {abs_path}"

        try:
            from PIL import Image
            import io

            img = Image.open(abs_path)
            output = io.BytesIO()
            img.convert("RGB").save(output, "BMP")
            bmp_data = output.getvalue()[14:]  # BMP 파일 헤더 제거
            output.close()
            img.close()

            win32clipboard.OpenClipboard()
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32clipboard.CF_DIB, bmp_data)
            win32clipboard.CloseClipboard()
            return True, "클립보드 복사 완료"
        except Exception as e:
            try:
                win32clipboard.CloseClipboard()
            except Exception:
                pass
            return False, f"클립보드 복사 실패: {e}"

    @staticmethod
    def send_image_via_dialog(chat_hwnd, image_path):
        """채팅창 파일 첨부 다이얼로그를 통해 이미지를 전송합니다."""
        abs_path = os.path.abspath(image_path)
        if not os.path.exists(abs_path):
            return False, f"파일 없음: {abs_path}"

        KakaoTalkEngine.activate_window(chat_hwnd)
        time.sleep(0.3)

        # 채팅창 하단 클립(+) 버튼 영역 클릭
        rect = win32gui.GetWindowRect(chat_hwnd)
        w = rect[2] - rect[0]
        h = rect[3] - rect[1]
        # 클립 버튼: 좌하단 (입력창 왼쪽)
        pyautogui.click(rect[0] + 22, rect[3] - 45)
        time.sleep(0.5)

        # "사진" 메뉴 항목 클릭 (클립 버튼 바로 위에 메뉴가 뜸)
        pyautogui.click(rect[0] + 60, rect[3] - 80)
        time.sleep(1.0)

        # 파일 열기 다이얼로그에서 파일 경로 입력
        # 다이얼로그의 파일명 입력란에 경로 입력 후 Enter
        pyperclip.copy(abs_path)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.3)
        pyautogui.press("enter")
        time.sleep(1.0)

        # 전송 확인 (이미지 미리보기에서 Enter)
        pyautogui.press("enter")
        time.sleep(0.5)

        return True, f"IMG OK: {os.path.basename(abs_path)}"

    @staticmethod
    def send_message_and_image(room_name, message, image_paths):
        """대화방에 이미지와 메시지를 함께 전송합니다."""
        # 1. 채팅방 열기/찾기
        chat_hwnd = KakaoTalkEngine.find_chat_window(room_name)

        if not chat_hwnd:
            success, msg = KakaoTalkEngine.open_chat_room(room_name)
            if not success:
                return False, msg
            for _ in range(3):
                time.sleep(0.5)
                chat_hwnd = KakaoTalkEngine.find_chat_window(room_name)
                if chat_hwnd:
                    break
            if not chat_hwnd:
                chat_hwnd = KakaoTalkEngine.find_foreground_chat()
            if not chat_hwnd:
                return False, f"[{room_name}] 채팅방 창을 찾을 수 없습니다."

        # 2. 활성화
        KakaoTalkEngine.activate_window(chat_hwnd)
        time.sleep(0.3)

        edit_hwnd = KakaoTalkEngine.find_edit_in_chat(chat_hwnd)
        if not edit_hwnd:
            return False, f"[{room_name}] 입력창을 찾을 수 없습니다."

        results = []

        # 3. 이미지 먼저 전송
        KakaoTalkEngine.activate_window(chat_hwnd)
        time.sleep(0.2)
        for img_path in image_paths:
            # 방법1: 클립보드 복사 후 Ctrl+V
            ok, img_msg = KakaoTalkEngine.copy_image_to_clipboard(img_path)
            if ok:
                pyautogui.hotkey("ctrl", "v")
                time.sleep(1.0)
                pyautogui.press("enter")
                time.sleep(0.5)
                results.append(f"IMG OK: {os.path.basename(img_path)}")
            else:
                # 방법2: 파일 다이얼로그 방식
                ok2, msg2 = KakaoTalkEngine.send_image_via_dialog(chat_hwnd, img_path)
                results.append(msg2 if ok2 else f"IMG FAIL: {os.path.basename(img_path)}")

        # 4. 이미지 후 텍스트 전송
        if message:
            time.sleep(0.3)
            KakaoTalkEngine.activate_window(chat_hwnd)
            time.sleep(0.2)
            KakaoTalkEngine.send_text_to_edit(edit_hwnd, message)
            results.append("MSG OK")

        # 5. 대화창 닫기 + 검색 이름 지우기
        KakaoTalkEngine.close_and_clear_search(chat_hwnd)

        return True, f"[{room_name}] {', '.join(results)}"


# ─── 메인 애플리케이션 ──────────────────────────────────────────
class AutoKatalkApp:
    """카카오톡 자동 발송기 메인 GUI 애플리케이션"""

    # 색상 테마
    BG_COLOR = "#1a1a2e"
    FRAME_BG = "#16213e"
    ACCENT = "#0f3460"
    HIGHLIGHT = "#e94560"
    TEXT_COLOR = "#eee"
    ENTRY_BG = "#0f3460"
    BTN_BG = "#e94560"
    BTN_FG = "#fff"
    SUCCESS = "#00b894"
    WARNING = "#fdcb6e"

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("카카오톡 자동 발송기")
        self.root.geometry("1100x620")
        self.root.minsize(1000, 550)
        self.root.configure(bg=self.BG_COLOR)
        self.root.resizable(True, True)

        # 상태 변수
        self.is_sending = False
        self.send_thread = None
        self.stop_event = threading.Event()
        self.scheduled_timer = None
        self.sent_count = 0
        self.fail_count = 0
        self.image_paths = []  # 첨부 이미지 경로 목록

        # 스타일 설정
        self._setup_styles()

        # GUI 구성
        self._build_gui()

        # 설정 로드
        self._load_config()

        # 창 닫기 이벤트
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # 아이콘 설정
        icon_path = CONFIG_DIR / "app_icon.ico"
        if icon_path.exists():
            self.root.iconbitmap(str(icon_path))

    def _setup_styles(self):
        style = ttk.Style()
        style.theme_use("clam")

        style.configure("TFrame", background=self.BG_COLOR)
        style.configure("Card.TFrame", background=self.FRAME_BG)
        style.configure(
            "TLabel",
            background=self.BG_COLOR,
            foreground=self.TEXT_COLOR,
            font=("맑은 고딕", 10),
        )
        style.configure(
            "Card.TLabel",
            background=self.FRAME_BG,
            foreground=self.TEXT_COLOR,
            font=("맑은 고딕", 10),
        )
        style.configure(
            "Title.TLabel",
            background=self.BG_COLOR,
            foreground=self.HIGHLIGHT,
            font=("맑은 고딕", 18, "bold"),
        )
        style.configure(
            "Section.TLabel",
            background=self.FRAME_BG,
            foreground=self.WARNING,
            font=("맑은 고딕", 11, "bold"),
        )
        style.configure(
            "Status.TLabel",
            background=self.BG_COLOR,
            foreground=self.SUCCESS,
            font=("맑은 고딕", 10, "bold"),
        )
        style.configure(
            "Send.TButton",
            font=("맑은 고딕", 12, "bold"),
            padding=(20, 10),
        )

    def _build_gui(self):
        # ─── 상단 바 ─────────────────────────────────────
        topbar = tk.Frame(self.root, bg=self.HIGHLIGHT, height=50)
        topbar.pack(fill=tk.X)
        topbar.pack_propagate(False)

        tk.Label(topbar, text="  카카오톡 자동 발송기", bg=self.HIGHLIGHT, fg="#fff",
                 font=("맑은 고딕", 15, "bold")).pack(side=tk.LEFT, padx=10)

        self.status_label = tk.Label(topbar, text="  대기 중  ", bg="#00b894", fg="#fff",
                                     font=("맑은 고딕", 10, "bold"))
        self.status_label.pack(side=tk.RIGHT, padx=15)

        self.stats_label = tk.Label(topbar, text="성공: 0  |  실패: 0  |  총: 0",
                                     bg=self.HIGHLIGHT, fg="#ffdddd", font=("맑은 고딕", 10))
        self.stats_label.pack(side=tk.RIGHT, padx=10)

        # ─── 메인 3단 분할 ────────────────────────────────
        body = tk.Frame(self.root, bg=self.BG_COLOR)
        body.pack(fill=tk.BOTH, expand=True, padx=10, pady=8)
        body.columnconfigure(0, weight=3, minsize=280)
        body.columnconfigure(1, weight=2, minsize=250)
        body.columnconfigure(2, weight=3, minsize=300)
        body.rowconfigure(0, weight=1)

        # ═══ 1열: 대화방 + 메시지 ═══
        col1 = tk.Frame(body, bg=self.BG_COLOR)
        col1.grid(row=0, column=0, sticky="nsew", padx=(0, 4))

        # 대화방
        r_card = tk.Frame(col1, bg=self.FRAME_BG)
        r_card.pack(fill=tk.BOTH, expand=True, pady=(0, 4))

        r_top = tk.Frame(r_card, bg=self.FRAME_BG)
        r_top.pack(fill=tk.X, padx=8, pady=(8, 4))
        tk.Label(r_top, text="대화방 목록", bg=self.FRAME_BG, fg=self.WARNING,
                 font=("맑은 고딕", 11, "bold")).pack(side=tk.LEFT)
        self.room_count_label = tk.Label(r_top, text="0개", bg=self.FRAME_BG,
                                          fg="#aaa", font=("맑은 고딕", 9))
        self.room_count_label.pack(side=tk.RIGHT)

        r_input = tk.Frame(r_card, bg=self.FRAME_BG)
        r_input.pack(fill=tk.X, padx=8)
        self.room_entry = tk.Entry(r_input, font=("맑은 고딕", 10), bg=self.ENTRY_BG,
                                    fg=self.TEXT_COLOR, insertbackground=self.TEXT_COLOR, relief=tk.FLAT)
        self.room_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4)
        self.room_entry.bind("<Return>", lambda e: self._add_room())
        for txt, cmd, bg in [("추가", self._add_room, self.ACCENT), ("삭제", self._remove_room, "#636e72")]:
            tk.Button(r_input, text=txt, command=cmd, bg=bg, fg="#fff",
                      font=("맑은 고딕", 9, "bold"), relief=tk.FLAT, cursor="hand2",
                      padx=8).pack(side=tk.LEFT, padx=(3, 0))

        self.room_listbox = tk.Listbox(r_card, height=6, font=("맑은 고딕", 10), bg=self.ENTRY_BG,
                                        fg=self.TEXT_COLOR, selectbackground=self.HIGHLIGHT,
                                        selectforeground="#fff", relief=tk.FLAT, activestyle="none")
        self.room_listbox.pack(fill=tk.BOTH, expand=True, padx=8, pady=4)

        r_btm = tk.Frame(r_card, bg=self.FRAME_BG)
        r_btm.pack(fill=tk.X, padx=8, pady=(0, 8))
        tk.Button(r_btm, text="전체삭제", command=self._clear_rooms, bg="#2d3436", fg="#fff",
                  font=("맑은 고딕", 9), relief=tk.FLAT, cursor="hand2", padx=6).pack(side=tk.LEFT)
        tk.Button(r_btm, text="파일 불러오기", command=self._load_rooms_from_file, bg=self.ACCENT,
                  fg="#fff", font=("맑은 고딕", 9), relief=tk.FLAT, cursor="hand2", padx=6).pack(side=tk.RIGHT)

        # 메시지 탭 (5개)
        m_card = tk.Frame(col1, bg=self.FRAME_BG)
        m_card.pack(fill=tk.BOTH, expand=True, pady=(4, 0))

        msg_nb_style = ttk.Style()
        msg_nb_style.configure("Msg.TNotebook", background=self.FRAME_BG)
        msg_nb_style.configure("Msg.TNotebook.Tab", background=self.ACCENT, foreground=self.TEXT_COLOR,
                               font=("맑은 고딕", 9, "bold"), padding=(8, 3))
        msg_nb_style.map("Msg.TNotebook.Tab", background=[("selected", self.HIGHLIGHT)],
                         foreground=[("selected", "#fff")])

        msg_notebook = ttk.Notebook(m_card, style="Msg.TNotebook")
        msg_notebook.pack(fill=tk.BOTH, expand=True, padx=4, pady=(4, 0))

        self.msg_texts = []
        for i in range(5):
            tab = tk.Frame(msg_notebook, bg=self.FRAME_BG)
            msg_notebook.add(tab, text=f" 메시지{i+1} ")
            txt = scrolledtext.ScrolledText(tab, height=4, font=("맑은 고딕", 10),
                                            bg=self.ENTRY_BG, fg=self.TEXT_COLOR,
                                            insertbackground=self.TEXT_COLOR, relief=tk.FLAT, wrap=tk.WORD)
            txt.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
            self.msg_texts.append(txt)

        # 이미지
        img_row = tk.Frame(m_card, bg=self.FRAME_BG)
        img_row.pack(fill=tk.X, padx=8, pady=(4, 4))
        tk.Label(img_row, text="첨부:", bg=self.FRAME_BG, fg="#aaa", font=("맑은 고딕", 9)).pack(side=tk.LEFT)
        self.img_count_label = tk.Label(img_row, text="이미지 0개", bg=self.FRAME_BG, fg="#aaa",
                                         font=("맑은 고딕", 9))
        self.img_count_label.pack(side=tk.LEFT, padx=5)
        for txt, cmd, bg in [("삭제", self._remove_image, "#636e72"), ("추가", self._add_image, self.ACCENT)]:
            tk.Button(img_row, text=txt, command=cmd, bg=bg, fg="#fff",
                      font=("맑은 고딕", 9), relief=tk.FLAT, cursor="hand2", padx=6).pack(side=tk.RIGHT, padx=(3, 0))
        tk.Button(img_row, text="전체삭제", command=self._clear_images, bg="#2d3436", fg="#fff",
                  font=("맑은 고딕", 9), relief=tk.FLAT, cursor="hand2", padx=6).pack(side=tk.RIGHT)

        self.img_listbox = tk.Listbox(m_card, height=2, font=("맑은 고딕", 9), bg=self.ENTRY_BG,
                                       fg=self.TEXT_COLOR, selectbackground=self.HIGHLIGHT,
                                       selectforeground="#fff", relief=tk.FLAT, activestyle="none")
        self.img_listbox.pack(fill=tk.X, padx=8, pady=(0, 8))

        # ═══ 2열: 설정 + 발송 버튼 ═══
        col2 = tk.Frame(body, bg=self.BG_COLOR)
        col2.grid(row=0, column=1, sticky="nsew", padx=4)

        # 탭 스타일
        nb_style = ttk.Style()
        nb_style.configure("Dark.TNotebook", background=self.BG_COLOR)
        nb_style.configure("Dark.TNotebook.Tab", background=self.ACCENT, foreground=self.TEXT_COLOR,
                           font=("맑은 고딕", 10, "bold"), padding=(12, 4))
        nb_style.map("Dark.TNotebook.Tab", background=[("selected", self.HIGHLIGHT)],
                     foreground=[("selected", "#fff")])

        notebook = ttk.Notebook(col2, style="Dark.TNotebook")
        notebook.pack(fill=tk.BOTH, expand=True)

        # 탭1: 발송 설정
        t1 = tk.Frame(notebook, bg=self.FRAME_BG)
        notebook.add(t1, text=" 발송 설정 ")

        si = tk.Frame(t1, bg=self.FRAME_BG)
        si.pack(fill=tk.X, padx=12, pady=12)
        fields = [
            ("발송 간격(초)", "interval_var", "3", 0),
            ("반복 횟수", "repeat_var", "1", 1),
        ]
        for label, var_name, default, row in fields:
            tk.Label(si, text=label, bg=self.FRAME_BG, fg=self.TEXT_COLOR,
                     font=("맑은 고딕", 10)).grid(row=row, column=0, sticky=tk.W, pady=6)
            sv = tk.StringVar(value=default)
            setattr(self, var_name, sv)
            tk.Entry(si, textvariable=sv, width=8, font=("맑은 고딕", 10), bg=self.ENTRY_BG,
                     fg=self.TEXT_COLOR, insertbackground=self.TEXT_COLOR, relief=tk.FLAT
                     ).grid(row=row, column=1, padx=(10, 0), pady=6, ipady=3, sticky=tk.W)

        tk.Label(si, text="(0 = 무한반복)", bg=self.FRAME_BG, fg="#888",
                 font=("맑은 고딕", 9)).grid(row=1, column=1, padx=(100, 0), pady=6, sticky=tk.W)

        # 예약
        sep = tk.Frame(t1, bg="#333", height=1)
        sep.pack(fill=tk.X, padx=12, pady=4)
        sch = tk.Frame(t1, bg=self.FRAME_BG)
        sch.pack(fill=tk.X, padx=12, pady=(4, 12))
        self.schedule_enabled = tk.BooleanVar(value=False)
        tk.Checkbutton(sch, text="예약 발송", variable=self.schedule_enabled, command=self._toggle_schedule,
                       bg=self.FRAME_BG, fg=self.TEXT_COLOR, selectcolor=self.ENTRY_BG,
                       activebackground=self.FRAME_BG, activeforeground=self.TEXT_COLOR,
                       font=("맑은 고딕", 10)).pack(side=tk.LEFT)
        self.schedule_time_var = tk.StringVar(value="09:00")
        self.schedule_entry = tk.Entry(sch, textvariable=self.schedule_time_var, width=6,
                                        font=("맑은 고딕", 10), bg=self.ENTRY_BG, fg=self.TEXT_COLOR,
                                        insertbackground=self.TEXT_COLOR, relief=tk.FLAT, state=tk.DISABLED)
        self.schedule_entry.pack(side=tk.LEFT, padx=10, ipady=3)
        tk.Label(sch, text="HH:MM", bg=self.FRAME_BG, fg="#888", font=("맑은 고딕", 9)).pack(side=tk.LEFT)

        # 탭2: 좌표 설정
        t2 = tk.Frame(notebook, bg=self.FRAME_BG)
        notebook.add(t2, text=" 좌표 설정 ")

        tk.Label(t2, text="카카오톡 친구탭에서 위치를 지정하세요.", bg=self.FRAME_BG, fg="#aaa",
                 font=("맑은 고딕", 9)).pack(anchor=tk.W, padx=12, pady=(12, 8))

        for txt, ctype, num in [
            ("검색바 위치 설정", "search", "1"),
            ("검색결과 첫 항목 위치 설정", "result", "2"),
            ("검색 닫기(X) 버튼 위치 설정", "close", "3"),
        ]:
            tk.Button(t2, text=f"{num}. {txt}  (3초 후 마우스 위치 저장)",
                      command=lambda c=ctype: self._set_coord(c), bg=self.ACCENT, fg="#fff",
                      font=("맑은 고딕", 9, "bold"), relief=tk.FLAT, cursor="hand2",
                      padx=8, pady=4).pack(fill=tk.X, padx=12, pady=3)

        self.coord_label = tk.Label(t2, text="검색바: 미설정  |  검색결과: 미설정",
                                     bg=self.FRAME_BG, fg=self.SUCCESS, font=("맑은 고딕", 10, "bold"))
        self.coord_label.pack(anchor=tk.W, padx=12, pady=(8, 12))

        # 발송 버튼
        btn_frame = tk.Frame(col2, bg=self.BG_COLOR)
        btn_frame.pack(fill=tk.X, pady=(8, 0))

        self.btn_start = tk.Button(btn_frame, text="발송 시작", command=self._start_sending,
                                    bg=self.HIGHLIGHT, fg="#fff", font=("맑은 고딕", 14, "bold"),
                                    relief=tk.FLAT, cursor="hand2", pady=10)
        self.btn_start.pack(fill=tk.X, pady=(0, 4))

        self.btn_stop = tk.Button(btn_frame, text="발송 중지", command=self._stop_sending,
                                   bg="#636e72", fg="#fff", font=("맑은 고딕", 12, "bold"),
                                   relief=tk.FLAT, cursor="hand2", pady=6, state=tk.DISABLED)
        self.btn_stop.pack(fill=tk.X)

        # ═══ 3열: 로그 ═══
        col3 = tk.Frame(body, bg=self.BG_COLOR)
        col3.grid(row=0, column=2, sticky="nsew", padx=(4, 0))

        log_card = tk.Frame(col3, bg=self.FRAME_BG)
        log_card.pack(fill=tk.BOTH, expand=True)

        log_top = tk.Frame(log_card, bg=self.FRAME_BG)
        log_top.pack(fill=tk.X, padx=8, pady=(8, 4))
        tk.Label(log_top, text="발송 로그", bg=self.FRAME_BG, fg=self.WARNING,
                 font=("맑은 고딕", 11, "bold")).pack(side=tk.LEFT)
        for txt, cmd in [("지우기", self._clear_log), ("저장", self._save_log), ("통계초기화", self._reset_stats)]:
            tk.Button(log_top, text=txt, command=cmd, bg="#2d3436", fg="#fff",
                      font=("맑은 고딕", 9), relief=tk.FLAT, cursor="hand2", padx=5).pack(side=tk.RIGHT, padx=2)

        self.log_text = scrolledtext.ScrolledText(log_card, font=("Consolas", 9), bg="#0a0a1a", fg="#00ff88",
                                                   insertbackground="#00ff88", relief=tk.FLAT,
                                                   state=tk.DISABLED, wrap=tk.WORD)
        self.log_text.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))

        # ─── 하단 ────────────────────────────────────────
        tk.Label(self.root, text="  PC 카카오톡 로그인 필수 | 발송 중 마우스/키보드 사용 금지",
                 bg=self.BG_COLOR, fg="#555", font=("맑은 고딕", 9)).pack(side=tk.BOTTOM, pady=(0, 5))

    # ─── 대화방 관리 ─────────────────────────────────────
    def _add_room(self):
        room = self.room_entry.get().strip()
        if not room:
            return
        # 중복 확인
        rooms = self.room_listbox.get(0, tk.END)
        if room in rooms:
            messagebox.showwarning("중복", f"'{room}'은(는) 이미 등록되어 있습니다.")
            return
        self.room_listbox.insert(tk.END, room)
        self.room_entry.delete(0, tk.END)
        self._update_room_count()

    def _remove_room(self):
        selection = self.room_listbox.curselection()
        if not selection:
            messagebox.showinfo("선택 필요", "삭제할 대화방을 선택해주세요.")
            return
        for idx in reversed(selection):
            self.room_listbox.delete(idx)
        self._update_room_count()

    def _clear_rooms(self):
        if self.room_listbox.size() == 0:
            return
        if messagebox.askyesno("확인", "모든 대화방을 삭제하시겠습니까?"):
            self.room_listbox.delete(0, tk.END)
            self._update_room_count()

    def _update_room_count(self):
        count = self.room_listbox.size()
        self.room_count_label.configure(text=f"{count}개")

    def _load_rooms_from_file(self):
        filepath = filedialog.askopenfilename(
            title="대화방 목록 파일 선택",
            filetypes=[("텍스트 파일", "*.txt"), ("모든 파일", "*.*")],
        )
        if not filepath:
            return
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                lines = f.readlines()
            count = 0
            existing = set(self.room_listbox.get(0, tk.END))
            for line in lines:
                room = line.strip()
                if room and room not in existing:
                    self.room_listbox.insert(tk.END, room)
                    existing.add(room)
                    count += 1
            self._update_room_count()
            self._log(f"파일에서 {count}개 대화방 불러옴: {filepath}")
        except Exception as e:
            messagebox.showerror("오류", f"파일 읽기 실패: {e}")

    # ─── 이미지 관리 ───────────────────────────────────────
    def _add_image(self):
        filepaths = filedialog.askopenfilenames(
            title="이미지 파일 선택",
            filetypes=[
                ("이미지 파일", "*.png *.jpg *.jpeg *.gif *.bmp *.webp"),
                ("모든 파일", "*.*"),
            ],
        )
        if not filepaths:
            return
        for fp in filepaths:
            if fp not in self.image_paths:
                self.image_paths.append(fp)
                self.img_listbox.insert(tk.END, os.path.basename(fp))
        self._update_img_count()

    def _remove_image(self):
        selection = self.img_listbox.curselection()
        if not selection:
            messagebox.showinfo("선택 필요", "삭제할 이미지를 선택해주세요.")
            return
        for idx in reversed(selection):
            self.img_listbox.delete(idx)
            del self.image_paths[idx]
        self._update_img_count()

    def _clear_images(self):
        if not self.image_paths:
            return
        self.image_paths.clear()
        self.img_listbox.delete(0, tk.END)
        self._update_img_count()

    def _update_img_count(self):
        count = len(self.image_paths)
        self.img_count_label.configure(text=f"이미지 {count}개")

    # ─── 예약 발송 ───────────────────────────────────────
    # ─── 좌표 설정 ────────────────────────────────────
    def _set_coord(self, coord_type):
        """3초 카운트다운 후 마우스 위치를 좌표로 저장합니다."""
        kakao = KakaoTalkEngine.find_kakao_main()
        if not kakao:
            messagebox.showerror("오류", "카카오톡 창을 찾을 수 없습니다.")
            return

        labels = {"search": "검색바", "result": "검색결과 첫 항목", "close": "검색 닫기(X) 버튼"}
        label_text = labels.get(coord_type, coord_type)
        messagebox.showinfo(
            "좌표 설정",
            f"확인을 누르면 3초 카운트다운 후\n"
            f"현재 마우스 위치를 [{label_text}] 좌표로 저장합니다.\n\n"
            f"카카오톡 화면에서 [{label_text}] 위치에\n"
            f"마우스를 올려놓고 기다리세요."
        )

        for i in range(3, 0, -1):
            self._log(f"좌표 설정 {i}초...")
            self.root.update()
            time.sleep(1)

        mx, my = pyautogui.position()
        rect = win32gui.GetWindowRect(kakao)
        rel_x = mx - rect[0]
        rel_y = my - rect[1]

        if coord_type == "search":
            KakaoTalkEngine.search_bar_pos = (rel_x, rel_y)
        elif coord_type == "result":
            KakaoTalkEngine.first_result_pos = (rel_x, rel_y)
        elif coord_type == "close":
            KakaoTalkEngine.search_close_pos = (rel_x, rel_y)
        self._log(f"{label_text} 좌표 설정: ({rel_x}, {rel_y})")

        self._update_coord_label()

    def _update_coord_label(self):
        sb = KakaoTalkEngine.search_bar_pos
        fr = KakaoTalkEngine.first_result_pos
        sc = KakaoTalkEngine.search_close_pos
        sb_t = f"({sb[0]},{sb[1]})" if sb else "미설정"
        fr_t = f"({fr[0]},{fr[1]})" if fr else "미설정"
        sc_t = f"({sc[0]},{sc[1]})" if sc else "미설정"
        self.coord_label.configure(text=f"검색바: {sb_t} | 결과: {fr_t} | 닫기: {sc_t}")

    def _toggle_schedule(self):
        if self.schedule_enabled.get():
            self.schedule_entry.configure(state=tk.NORMAL)
        else:
            self.schedule_entry.configure(state=tk.DISABLED)

    # ─── 발송 제어 ───────────────────────────────────────
    def _validate_inputs(self):
        rooms = self.room_listbox.get(0, tk.END)
        if not rooms:
            messagebox.showwarning("입력 필요", "대화방을 1개 이상 등록해주세요.")
            return False

        has_msg = any(t.get("1.0", tk.END).strip() for t in self.msg_texts)
        if not has_msg and not self.image_paths:
            messagebox.showwarning("입력 필요", "발송할 메시지 또는 이미지를 1개 이상 등록해주세요.")
            return False

        try:
            interval = float(self.interval_var.get())
            if interval < 0.5:
                messagebox.showwarning("설정 오류", "발송 간격은 최소 0.5초 이상이어야 합니다.")
                return False
        except ValueError:
            messagebox.showwarning("설정 오류", "발송 간격을 올바른 숫자로 입력해주세요.")
            return False

        try:
            repeat = int(self.repeat_var.get())
            if repeat < 0:
                messagebox.showwarning("설정 오류", "반복 횟수는 0 이상이어야 합니다.")
                return False
        except ValueError:
            messagebox.showwarning("설정 오류", "반복 횟수를 올바른 숫자로 입력해주세요.")
            return False

        if self.schedule_enabled.get():
            try:
                datetime.datetime.strptime(self.schedule_time_var.get(), "%H:%M")
            except ValueError:
                messagebox.showwarning("설정 오류", "예약 시간을 HH:MM 형식으로 입력해주세요.")
                return False

        return True

    def _start_sending(self):
        if not self._validate_inputs():
            return

        # 카카오톡 확인
        kakao = KakaoTalkEngine.find_kakao_main()
        if not kakao:
            messagebox.showerror(
                "카카오톡 없음",
                "PC 카카오톡이 실행되어 있지 않습니다.\n카카오톡을 실행하고 로그인 후 다시 시도해주세요."
            )
            return

        if self.schedule_enabled.get():
            self._start_scheduled()
        else:
            self._start_immediate()

    def _start_immediate(self):
        self.is_sending = True
        self.stop_event.clear()
        self.btn_start.configure(state=tk.DISABLED)
        self.btn_stop.configure(state=tk.NORMAL)
        self._update_status("발송 중...")

        self.send_thread = threading.Thread(target=self._send_worker, daemon=True)
        self.send_thread.start()

    def _start_scheduled(self):
        target_time_str = self.schedule_time_var.get()
        now = datetime.datetime.now()
        target = now.replace(
            hour=int(target_time_str.split(":")[0]),
            minute=int(target_time_str.split(":")[1]),
            second=0,
            microsecond=0,
        )
        if target <= now:
            target += datetime.timedelta(days=1)

        wait_seconds = (target - now).total_seconds()
        self._log(f"예약 발송 설정: {target.strftime('%Y-%m-%d %H:%M')} (약 {int(wait_seconds)}초 후)")
        self._update_status(f"예약 대기 중 ({target.strftime('%H:%M')})")

        self.btn_start.configure(state=tk.DISABLED)
        self.btn_stop.configure(state=tk.NORMAL)
        self.stop_event.clear()

        def schedule_worker():
            remaining = wait_seconds
            while remaining > 0 and not self.stop_event.is_set():
                time.sleep(min(1, remaining))
                remaining -= 1
            if not self.stop_event.is_set():
                self.root.after(0, self._start_immediate)

        self.send_thread = threading.Thread(target=schedule_worker, daemon=True)
        self.send_thread.start()

    def _send_worker(self):
        rooms = list(self.room_listbox.get(0, tk.END))
        # 5개 탭에서 비어있지 않은 메시지 수집
        messages = []
        for txt_widget in self.msg_texts:
            m = txt_widget.get("1.0", tk.END).strip()
            if m:
                messages.append(m)
        image_paths = list(self.image_paths)
        interval = float(self.interval_var.get())
        repeat = int(self.repeat_var.get())
        infinite = repeat == 0
        has_images = len(image_paths) > 0

        current_round = 0

        try:
            while infinite or current_round < repeat:
                if self.stop_event.is_set():
                    break

                current_round += 1
                round_label = f"[{current_round}회차]" if not infinite else f"[{current_round}회차/무한]"
                self.root.after(0, self._log, f"─── {round_label} 발송 시작 (메시지 {len(messages)}개) ───")

                for i, room in enumerate(rooms):
                    if self.stop_event.is_set():
                        break

                    self.root.after(
                        0, self._update_status,
                        f"발송 중... {round_label} ({i + 1}/{len(rooms)})"
                    )

                    # 대화방 열기
                    result = KakaoTalkEngine.open_and_get_chat(room)
                    if isinstance(result[1], str) and result[0] is None:
                        success, msg = False, result[1]
                    else:
                        chat_hwnd, edit_hwnd = result
                        success = True
                        sent_parts = []

                        # 이미지 전송
                        if has_images:
                            KakaoTalkEngine.activate_window(chat_hwnd)
                            time.sleep(0.2)
                            for img_path in image_paths:
                                ok, _ = KakaoTalkEngine.copy_image_to_clipboard(img_path)
                                if ok:
                                    pyautogui.hotkey("ctrl", "v")
                                    time.sleep(1.0)
                                    pyautogui.press("enter")
                                    time.sleep(0.5)
                                    sent_parts.append(f"IMG:{os.path.basename(img_path)}")

                        # 메시지 1~5 순차 전송
                        for mi, m in enumerate(messages):
                            if self.stop_event.is_set():
                                break
                            KakaoTalkEngine.send_text_to_edit(edit_hwnd, m)
                            time.sleep(0.2)
                            sent_parts.append(f"MSG{mi+1}")

                        # 전부 보낸 후 대화창 닫기
                        KakaoTalkEngine.close_and_clear_search(chat_hwnd)
                        msg = f"[{room}] {', '.join(sent_parts)}"

                    timestamp = datetime.datetime.now().strftime("%H:%M:%S")
                    if success:
                        self.sent_count += 1
                        self.root.after(0, self._log, f"[{timestamp}] OK {msg}")
                    else:
                        self.fail_count += 1
                        self.root.after(0, self._log, f"[{timestamp}] FAIL {msg}")
                        # 실패 시 카카오톡 메인 창으로 복귀 + 검색 닫기
                        kakao = KakaoTalkEngine.find_kakao_main()
                        if kakao:
                            KakaoTalkEngine.activate_window(kakao)
                            time.sleep(0.2)
                            if KakaoTalkEngine.search_close_pos:
                                rect = win32gui.GetWindowRect(kakao)
                                sc = KakaoTalkEngine.search_close_pos
                                pyautogui.click(rect[0] + sc[0], rect[1] + sc[1])
                                time.sleep(0.3)

                    self.root.after(0, self._update_stats)

                    # 다음 발송까지 대기
                    if not self.stop_event.is_set() and (i < len(rooms) - 1 or infinite or current_round < repeat):
                        wait_remaining = interval
                        while wait_remaining > 0 and not self.stop_event.is_set():
                            time.sleep(min(0.5, wait_remaining))
                            wait_remaining -= 0.5

                self.root.after(0, self._log, f"─── {round_label} 발송 완료 ───")

        except Exception as e:
            self.root.after(0, self._log, f"오류 발생: {e}")
        finally:
            self.root.after(0, self._sending_finished)

    def _sending_finished(self):
        self.is_sending = False
        self.btn_start.configure(state=tk.NORMAL)
        self.btn_stop.configure(state=tk.DISABLED)
        self._update_status("발송 완료")
        self._log("발송 작업이 종료되었습니다.")

    def _stop_sending(self):
        self.stop_event.set()
        self._update_status("중지 중...")
        self._log("발송 중지 요청됨...")
        self.btn_stop.configure(state=tk.DISABLED)

    # ─── 로그 ────────────────────────────────────────────
    def _log(self, message):
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, f"[{timestamp}] {message}\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _clear_log(self):
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _save_log(self):
        filepath = filedialog.asksaveasfilename(
            title="로그 저장",
            defaultextension=".txt",
            filetypes=[("텍스트 파일", "*.txt")],
            initialfile=f"katalk_log_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.txt",
        )
        if filepath:
            content = self.log_text.get("1.0", tk.END)
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(content)
            self._log(f"로그 저장 완료: {filepath}")

    # ─── 상태/통계 ───────────────────────────────────────
    def _update_status(self, text):
        colors = {"중": ("#fdcb6e", "#000"), "완료": ("#00b894", "#fff"), "대기": ("#74b9ff", "#fff")}
        bg, fg = "#00b894", "#fff"
        for key, (b, f) in colors.items():
            if key in text:
                bg, fg = b, f
                break
        self.status_label.configure(text=f"  {text}  ", bg=bg, fg=fg)

    def _update_stats(self):
        total = self.sent_count + self.fail_count
        self.stats_label.configure(
            text=f"성공: {self.sent_count}  |  실패: {self.fail_count}  |  총: {total}"
        )

    def _reset_stats(self):
        self.sent_count = 0
        self.fail_count = 0
        self._update_stats()

    # ─── 설정 저장/로드 ──────────────────────────────────
    def _save_config(self):
        config = {
            "rooms": list(self.room_listbox.get(0, tk.END)),
            "messages": [t.get("1.0", tk.END).strip() for t in self.msg_texts],
            "image_paths": self.image_paths,
            "interval": self.interval_var.get(),
            "repeat": self.repeat_var.get(),
            "schedule_enabled": self.schedule_enabled.get(),
            "schedule_time": self.schedule_time_var.get(),
            "search_bar_pos": KakaoTalkEngine.search_bar_pos,
            "first_result_pos": KakaoTalkEngine.first_result_pos,
            "search_close_pos": KakaoTalkEngine.search_close_pos,
        }
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(config, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _load_config(self):
        if not CONFIG_FILE.exists():
            return
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                config = json.load(f)

            for room in config.get("rooms", []):
                self.room_listbox.insert(tk.END, room)
            self._update_room_count()

            # 메시지 복원 (5개 탭)
            saved_msgs = config.get("messages", [])
            # 하위 호환: 이전 단일 메시지 지원
            if not saved_msgs:
                old_msg = config.get("message", "")
                if old_msg:
                    saved_msgs = [old_msg]
            for i, m in enumerate(saved_msgs):
                if i < len(self.msg_texts) and m:
                    self.msg_texts[i].insert("1.0", m)

            # 이미지 경로 복원
            for img_path in config.get("image_paths", []):
                if os.path.exists(img_path):
                    self.image_paths.append(img_path)
                    self.img_listbox.insert(tk.END, os.path.basename(img_path))
            self._update_img_count()

            self.interval_var.set(config.get("interval", "3"))
            self.repeat_var.set(config.get("repeat", "1"))
            self.schedule_enabled.set(config.get("schedule_enabled", False))
            self.schedule_time_var.set(config.get("schedule_time", "09:00"))
            self._toggle_schedule()

            # 좌표 복원
            sb = config.get("search_bar_pos")
            fr = config.get("first_result_pos")
            sc = config.get("search_close_pos")
            if sb:
                KakaoTalkEngine.search_bar_pos = tuple(sb)
            if fr:
                KakaoTalkEngine.first_result_pos = tuple(fr)
            if sc:
                KakaoTalkEngine.search_close_pos = tuple(sc)
            self._update_coord_label()

            self._log("이전 설정을 불러왔습니다.")
        except Exception:
            pass

    # ─── 종료 ────────────────────────────────────────────
    def _on_close(self):
        if self.is_sending:
            if not messagebox.askyesno("확인", "발송 중입니다. 정말 종료하시겠습니까?"):
                return
            self.stop_event.set()
        self._save_config()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


# ─── 실행 ────────────────────────────────────────────────
if __name__ == "__main__":
    app = AutoKatalkApp()
    app.run()
