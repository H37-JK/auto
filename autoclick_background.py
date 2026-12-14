# 백그라운드 자동 클릭기: 마우스 커서를 움직이지 않고 창에 직접 클릭 신호를 보냄
# 켜 놓은 동안에도 마우스와 키보드를 자유롭게 쓸 수 있음 (추가 설치 필요 없음)
#   F8 : 지금 마우스가 있는 위치(그 창)를 클릭 위치로 추가 (최대 POINTS곳, 다 찬 뒤 누르면 처음부터)
#        추가하는 동안은 클릭하지 않음. 다 지정한 뒤 F9를 눌러야 시작
#   F9 : 시작 / 일시정지
#   F10 : 종료
#   F7 : 지정한 위치 모두 지우기 (처음부터 다시 지정)
#   (전역으로 감지하므로 다른 창을 쓰고 있어도 반응함)
# 한 주기: 지정한 위치를 한 바퀴 → 3초 쉬고 → 한 바퀴 더 (24곳이면 48번) → 4~7초 쉬고 다음 주기
# 주의: 클릭할 창을 최소화하면 안 됨 (다른 창 뒤에 가려지는 건 대부분 괜찮음)
#       창을 옮기거나 크기를 바꾸면 F8로 위치를 다시 지정하세요.
#       일부 프로그램/게임은 이 방식의 클릭을 무시할 수 있음 -> 그때는 autoclick.py 사용
import ctypes
import random
import sys
import time
from ctypes import wintypes

from click_cycle import POINTS, add_point, clicks_per_cycle, next_delay, user_busy

MIN_SEC, MAX_SEC = 4.0, 7.0  # 주기 사이 무작위 간격(초)
HOLD_MIN, HOLD_MAX = 0.05, 0.12  # 누르고 떼는 사이 무작위 시간(초)
JITTER = 5  # 클릭 위치를 지정 좌표에서 x, y 각각 최대 이만큼(픽셀) 무작위로 흔들기

VK_ADD, VK_START, VK_QUIT, VK_RESET = 0x77, 0x78, 0x79, 0x76  # F8, F9, F10, F7
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0200, 0x0201, 0x0202
MK_LBUTTON = 0x0001
GA_ROOT = 2
VK_LBUTTON, VK_RBUTTON, VK_MBUTTON = 0x01, 0x02, 0x04

user32 = kernel32 = None


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.UINT), ('dwTime', wintypes.DWORD)]


def setup():
    global user32, kernel32
    if sys.platform != 'win32':
        raise RuntimeError('이 스크립트는 Windows 전용입니다.')
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        user32.SetProcessDPIAware()
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    kernel32.GetTickCount.restype = wintypes.DWORD


class KeyWatcher:
    """단축키를 한 번 누를 때마다 한 번만 알려줌 (autoclick.py와 같음)."""

    def __init__(self, vks, read):
        self.read = read
        self.down = {vk: False for vk in vks}
        for vk in vks:
            read(vk)  # 이전에 눌린 기록 지우기

    def pressed(self):
        result = set()
        for vk in self.down:
            state = self.read(vk) & 0xFFFF
            is_down = bool(state & 0x8000)
            if (is_down and not self.down[vk]) or (not is_down and state & 0x0001):
                result.add(vk)
            self.down[vk] = is_down
        return result


def cursor():
    p = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p


def idle_seconds():
    info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    user32.GetLastInputInfo(ctypes.byref(info))
    return ((kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0


def title(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(user32.GetAncestor(hwnd, GA_ROOT), buf, 256)
    return buf.value or "(제목 없음)"


def pick_target():
    # 커서 아래 창과, 그 창 안에서의 좌표를 기억
    p = cursor()
    hwnd = user32.WindowFromPoint(p)
    cp = wintypes.POINT(p.x, p.y)
    user32.ScreenToClient(hwnd, ctypes.byref(cp))
    return hwnd, cp.x, cp.y


def mouse_busy():
    # 사용자가 지금 마우스 버튼을 누르고 있으면(드래그 등) 클릭을 잠시 미룸
    return any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (VK_LBUTTON, VK_RBUTTON, VK_MBUTTON))


def near(a, b, dist):
    return abs(a.x - b.x) <= dist and abs(a.y - b.y) <= dist


def lparam(x, y):
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


def click(hwnd, x, y):
    # 항상 지정 좌표를 기준으로 흔들기 때문에 누적되지 않고 ±JITTER 범위를 벗어나지 않음
    x += random.randint(-JITTER, JITTER)
    y += random.randint(-JITTER, JITTER)
    lp = lparam(x, y)
    # 이 스크립트는 커서를 움직이지 않음. 다만 일부 프로그램은 클릭 신호를 받으면
    # 스스로 커서를 클릭 위치로 옮기거나 창을 앞으로 가져오므로, 그런 경우 되돌려 놓음
    before = cursor()
    foreground = user32.GetForegroundWindow()
    spot = wintypes.POINT(x, y)
    user32.ClientToScreen(hwnd, ctypes.byref(spot))
    user32.PostMessageW(hwnd, WM_MOUSEMOVE, 0, lp)
    time.sleep(0.02)
    user32.PostMessageW(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, lp)
    time.sleep(random.uniform(HOLD_MIN, HOLD_MAX))  # 사람처럼 잠깐 누르고 있기
    user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, lp)
    time.sleep(0.05)
    after = cursor()
    if near(after, spot, 2) and not near(before, spot, 2):
        user32.SetCursorPos(before.x, before.y)  # 프로그램이 커서를 끌어갔으면 원래 자리로
    if foreground and user32.GetForegroundWindow() != foreground:
        user32.SetForegroundWindow(foreground)  # 프로그램이 앞으로 튀어나왔으면 타자 치던 창으로
    return x, y


def main():
    try:
        setup()
    except RuntimeError as exc:
        print(f'실행 불가: {exc}', file=sys.stderr)
        return 1

    print("=" * 50)
    print(f" 백그라운드 자동 클릭기 (최대 {POINTS}곳 × 2바퀴 = 주기당 최대 {clicks_per_cycle(POINTS)}번)")
    print("  마우스와 키보드는 자유롭게 쓰셔도 됩니다")
    print(f"  F8 : 지금 마우스 위치를 클릭 위치로 추가 (최대 {POINTS}곳)")
    print("  F9 : 시작 / 일시정지 (위치를 다 지정한 뒤 F9를 눌러야 시작)")
    print("  F10 : 종료")
    print("  F7 : 위치 모두 지우기")
    print("  클릭할 창은 최소화하지 마세요")
    print("=" * 50)
    print("\n클릭할 곳에 마우스를 올리고 F8로 지정하세요. 다 지정한 뒤 F9를 누르면 시작합니다...")

    keys = KeyWatcher((VK_ADD, VK_START, VK_QUIT, VK_RESET), user32.GetAsyncKeyState)
    targets = []
    done = 0  # 이번 주기에 누른 횟수
    paused = True
    next_click = 0.0
    count = 0
    last_own = float('-inf')

    while True:
        pressed = keys.pressed()
        if VK_QUIT in pressed:
            print("\nF10: 종료합니다.")
            break
        if VK_RESET in pressed and targets:
            targets, done, paused = [], 0, True
            print("\n위치를 모두 지웠습니다. F8로 다시 지정하세요.")
        if VK_ADD in pressed:
            target = pick_target()
            targets = add_point(targets, target)
            done, paused = 0, True  # 지정하는 동안은 멈춤. F9를 눌러야 시작
            print(f"\n위치 {len(targets)}/{POINTS} 지정: [{title(target[0])}] 창 안 좌표 ({target[1]}, {target[2]})  "
                  f"(한 주기 {clicks_per_cycle(len(targets))}번, 다 지정했으면 F9로 시작)")
        if VK_START in pressed and targets:
            paused, done = not paused, 0
            next_click = time.monotonic()  # 시작하면 바로 첫 클릭
            print("\n일시정지 (F9를 누르면 다시 시작)" if paused else "\n시작")

        if targets and not all(user32.IsWindow(t[0]) for t in targets):
            print("\n클릭하던 창이 닫혔습니다. F8로 위치를 다시 지정하세요.")
            targets, done, paused = [], 0, True

        now = time.monotonic()
        if targets and not paused and now >= next_click:
            if mouse_busy() or user_busy(idle_seconds(), now - last_own):
                time.sleep(0.03)  # 사용자가 마우스·키보드를 쓰는 중이면 잠시 미룸
                continue
            target = targets[done % len(targets)]
            if user32.IsIconic(user32.GetAncestor(target[0], GA_ROOT)):
                print(f"\r창이 최소화되어 있어 위치 {done % len(targets) + 1}번 클릭은 건너뜁니다.          ",
                      end="", flush=True)
            else:
                pos = click(*target)
                last_own = time.monotonic()
                count += 1
                print(f"\r클릭 {count}회  위치 {done % len(targets) + 1}번 창 안 실제 {pos}  ", end="", flush=True)
            done += 1
            wait, finished = next_delay(done, len(targets), MIN_SEC, MAX_SEC)
            if finished:
                done = 0
            next_click = time.monotonic() + wait
            print(f"다음 클릭까지 {wait:.1f}초   ", end="", flush=True)

        time.sleep(0.03)

    time.sleep(1.5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
