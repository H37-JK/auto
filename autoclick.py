# 지정한 화면 위치들을 순서대로 클릭하는 자동 클릭기 (추가 설치 필요 없음)
#   F8 : 지금 마우스가 있는 위치를 클릭 위치로 추가 (최대 POINTS곳, 다 찬 뒤 누르면 처음부터)
#        추가하는 동안은 클릭하지 않음. 다 지정한 뒤 F9를 눌러야 시작
#   F9 : 시작 / 일시정지
#   F10 : 종료
#   F7 : 지정한 위치 모두 지우기 (처음부터 다시 지정)
#   (전역으로 감지하므로 다른 창을 쓰고 있어도 반응함)
#   비상 정지: 마우스를 화면 왼쪽 위 모서리로 밀어 넣기
#
# 한 주기: 지정한 위치의 앞쪽 절반 → 3~5.5초 쉬고 → 나머지 절반 (10곳이면 5번, 쉬고, 5번) → 4~7초 쉬고 다음 주기
# 클릭 직후 커서와 앞에 있던 창(키보드 입력이 가는 창)을 원래대로 돌려놓음
# 마우스를 실제로 움직이므로, 켜 놓고 다른 작업을 하려면 '자동클릭 백그라운드 실행.bat' 을 쓰세요
import ctypes
import random
import sys
import time
from ctypes import wintypes

from click_cycle import POINTS, add_point, clicks_per_cycle, next_delay

MIN_SEC, MAX_SEC = 4.0, 7.0  # 주기 사이 무작위 간격(초)
HOLD_MIN, HOLD_MAX = 0.05, 0.12  # 누르고 떼는 사이 무작위 시간(초)
JITTER = 5  # 클릭 위치를 지정 좌표에서 x, y 각각 최대 이만큼(픽셀) 무작위로 흔들기

VK_ADD, VK_START, VK_QUIT, VK_RESET = 0x77, 0x78, 0x79, 0x76  # F8, F9, F10, F7
LEFTDOWN, LEFTUP = 0x0002, 0x0004

user32 = None


def setup():
    global user32
    if sys.platform != 'win32':
        raise RuntimeError('이 스크립트는 Windows 전용입니다.')
    user32 = ctypes.windll.user32
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        user32.SetProcessDPIAware()
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.GetAsyncKeyState.restype = ctypes.c_short


class KeyWatcher:
    """단축키를 한 번 누를 때마다 한 번만 알려줌.
    눌려 있는지(최상위 비트)가 바뀌는 순간을 보고, 두 번 확인하는 사이에 짧게 눌렀다 뗀 것은
    '마지막 확인 이후 눌림' 비트로 보충한다."""

    def __init__(self, vks, read):
        self.read = read  # vk -> GetAsyncKeyState 값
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
    return p.x, p.y


def click(x, y):
    # 항상 지정 좌표를 기준으로 흔들기 때문에 누적되지 않고 ±JITTER 범위를 벗어나지 않음
    x += random.randint(-JITTER, JITTER)
    y += random.randint(-JITTER, JITTER)
    ox, oy = cursor()
    foreground = user32.GetForegroundWindow()
    user32.SetCursorPos(x, y)
    time.sleep(0.02)
    user32.mouse_event(LEFTDOWN, 0, 0, 0, 0)
    time.sleep(random.uniform(HOLD_MIN, HOLD_MAX))  # 사람처럼 잠깐 누르고 있기
    user32.mouse_event(LEFTUP, 0, 0, 0, 0)
    time.sleep(0.02)
    user32.SetCursorPos(ox, oy)  # 마우스를 원래 자리로 돌려놓기
    if foreground and user32.GetForegroundWindow() != foreground:
        time.sleep(0.03)
        user32.SetForegroundWindow(foreground)  # 타자 치던 창으로 키보드 입력을 되돌림
    return x, y


def main():
    try:
        setup()
    except RuntimeError as exc:
        print(f'실행 불가: {exc}', file=sys.stderr)
        return 1

    print("=" * 50)
    print(f" 자동 클릭기 (최대 {POINTS}곳, 주기당 지정한 수만큼 클릭: 절반, 3~5.5초, 나머지 절반)")
    print(f"  F8 : 지금 마우스 위치를 클릭 위치로 추가 (최대 {POINTS}곳)")
    print("  F9 : 시작 / 일시정지 (위치를 다 지정한 뒤 F9를 눌러야 시작)")
    print("  F10 : 종료")
    print("  F7 : 위치 모두 지우기")
    print("  비상정지: 마우스를 화면 왼쪽 위 끝으로")
    print("=" * 50)
    print("\n클릭할 곳에 마우스를 올리고 F8로 지정하세요. 다 지정한 뒤 F9를 누르면 시작합니다...")

    keys = KeyWatcher((VK_ADD, VK_START, VK_QUIT, VK_RESET), user32.GetAsyncKeyState)
    targets = []
    done = 0  # 이번 주기에 누른 횟수
    paused = True
    next_click = 0.0
    count = 0

    while True:
        pressed = keys.pressed()
        if VK_QUIT in pressed:
            print("\nF10: 종료합니다.")
            break
        if VK_RESET in pressed and targets:
            targets, done, paused = [], 0, True
            print("\n위치를 모두 지웠습니다. F8로 다시 지정하세요.")
        if VK_ADD in pressed:
            targets = add_point(targets, cursor())
            done, paused = 0, True  # 지정하는 동안은 멈춤. F9를 눌러야 시작
            print(f"\n위치 {len(targets)}/{POINTS} 지정: {targets[-1]}  "
                  f"(한 주기 {clicks_per_cycle(len(targets))}번, 다 지정했으면 F9로 시작)")
        if VK_START in pressed and targets:
            paused, done = not paused, 0
            next_click = time.monotonic()  # 시작하면 바로 첫 클릭
            print("\n일시정지 (F9를 누르면 다시 시작)" if paused else "\n시작")
        x, y = cursor()
        if x <= 2 and y <= 2 and targets:
            print("\n마우스가 왼쪽 위 모서리에 있어 비상 정지했습니다.")
            break

        if targets and not paused and time.monotonic() >= next_click:
            pos = click(*targets[done % len(targets)])  # 지정 위치는 그대로, 실제 클릭 위치만 흔들림
            count += 1
            done += 1
            wait, finished = next_delay(done, len(targets), MIN_SEC, MAX_SEC)
            if finished:
                done = 0
            next_click = time.monotonic() + wait
            print(f"\r클릭 {count}회  주기 안 {done or clicks_per_cycle(len(targets))}번째 실제 {pos}  "
                  f"다음 클릭까지 {wait:.1f}초   ", end="", flush=True)

        time.sleep(0.03)

    time.sleep(1.5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
