# macOS 자동 클릭기: 4~7초 무작위 간격으로 지정한 위치들을 순서대로 클릭 (추가 설치 필요 없음)
#   1  : 지금 마우스가 있는 위치를 클릭 위치로 추가 (최대 POINTS곳, 다 찬 뒤 누르면 처음부터)
#   9  : 시작 / 일시정지 (1로 위치를 지정해도 9를 누르기 전에는 클릭하지 않음. F9도 같음)
#   F10 : 종료 (Ctrl+C 도 가능)
#   F7 : 지정한 위치 모두 지우기 (처음부터 다시 지정)
#   (전역으로 감지함. 맥북은 기본 설정이면 fn 키를 같이 눌러야 F7, F9, F10으로 인식됨)
#   (키보드 뷰어/손쉬운 사용 키보드로 누른 키도 인식함)
#   비상 정지: 마우스를 화면 왼쪽 위 모서리로 밀어 넣기
# 처음 실행할 때 시스템 설정 > 개인정보 보호 및 보안 에서 터미널에
# '손쉬운 사용'과 '입력 모니터링' 권한을 줘야 클릭과 키 입력이 동작합니다.
import ctypes
import ctypes.util
import queue
import random
import sys
import threading
import time

MIN_SEC, MAX_SEC = 6.5, 8.5  # 주기 간격(초)
HOLD_MIN, HOLD_MAX = 0.05, 0.12  # 누르고 떼는 사이 무작위 시간(초)
JITTER = 3  # 클릭 위치 흔들림(픽셀)
POINTS = 9  # 클릭할 위치 개수
GAP_MIN, GAP_MAX = 0.3, 0.8  # 한 주기 안에서 위치 사이 간격(초)

# macOS 가상 키코드: 1(숫자줄), 1(숫자패드), F9, F10, F7, 9(숫자줄), 9(숫자패드)
KEY_ADD, KEY_ADD_PAD, KEY_PAUSE, KEY_QUIT, KEY_RESET = 18, 83, 101, 109, 98
KEY_START, KEY_START_PAD = 25, 92
ADD_KEYS = {KEY_ADD, KEY_ADD_PAD}
START_KEYS = {KEY_PAUSE, KEY_START, KEY_START_PAD}  # 시작/일시정지
HID_STATE = 1  # kCGEventSourceStateHIDSystemState
HID_TAP = 0  # kCGHIDEventTap
LEFT_DOWN, LEFT_UP = 1, 2  # kCGEventLeftMouseDown / Up
LEFT_BUTTON = 0
ACTIVATE_WAIT = 0.25  # 비활성 창을 활성화하는 클릭 뒤 기다리는 시간(초)
ON_SCREEN_ONLY, NO_WINDOW = 1, 0  # kCGWindowListOptionOnScreenOnly, kCGNullWindowID
CF_NUMBER_INT = 9  # kCFNumberIntType
FIELD_CLICK_STATE = 1  # kCGMouseEventClickState: 1=한 번 클릭, 2=더블클릭, 3=트리플클릭
SESSION_TAP = 1  # kCGSessionEventTap: 키보드 뷰어 같은 소프트웨어 키 입력도 지나감
HEAD_INSERT = 0  # kCGHeadInsertEventTap
LISTEN_ONLY = 1  # kCGEventTapOptionListenOnly
KEY_DOWN = 10  # kCGEventKeyDown
TAP_DISABLED = (0xFFFFFFFE, 0xFFFFFFFF)  # 시간초과/사용자 입력으로 탭이 꺼짐
FIELD_AUTOREPEAT, FIELD_KEYCODE = 8, 9  # kCGKeyboardEventAutorepeat / Keycode
HOTKEYS = (KEY_ADD, KEY_ADD_PAD, KEY_PAUSE, KEY_START, KEY_START_PAD, KEY_QUIT, KEY_RESET)
# 같은 키가 이 시간(초) 안에 또 들어오면 한 번으로 침 (원격 앱이 한 번 누름을 두 번 보내는 경우)
DEBOUNCE = 0.35
# 원격 데스크톱 앱(휴대폰 키보드)은 키코드 없이 글자만 실어 보내는 경우가 있어 글자로도 확인
CHAR_KEYS = {'1': KEY_ADD, '9': KEY_PAUSE, '\uf70c': KEY_PAUSE, '\uf70d': KEY_QUIT, '\uf70a': KEY_RESET}
TAP_CALLBACK = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p)


class CGPoint(ctypes.Structure):
    _fields_ = [('x', ctypes.c_double), ('y', ctypes.c_double)]


class CGRect(ctypes.Structure):
    _fields_ = [('x', ctypes.c_double), ('y', ctypes.c_double), ('w', ctypes.c_double), ('h', ctypes.c_double)]


def needs_activation(windows, x, y):
    """windows: 화면 앞쪽부터 (창번호, 레이어, (x, y, 너비, 높이)).
    (x, y) 아래의 일반 창이 맨 앞 창이 아니면(=비활성 창이면) True.
    크롬 창을 여러 개 띄웠을 때, 뒤에 있는 창은 첫 클릭이 활성화에만 쓰이기 때문."""
    normal = [(num, rect) for num, layer, rect in windows if layer == 0]
    if not normal:
        return False
    for num, (wx, wy, ww, wh) in normal:
        if wx <= x < wx + ww and wy <= y < wy + wh:
            return num != normal[0][0]
    return False


def load():
    if sys.platform != 'darwin':
        raise RuntimeError('이 스크립트는 macOS 전용입니다.')
    cg = ctypes.cdll.LoadLibrary('/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices')
    cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library('CoreFoundation'))
    cg.CGEventCreate.restype = ctypes.c_void_p
    cg.CGEventCreate.argtypes = [ctypes.c_void_p]
    cg.CGEventGetLocation.restype = CGPoint
    cg.CGEventGetLocation.argtypes = [ctypes.c_void_p]
    cg.CGEventCreateMouseEvent.restype = ctypes.c_void_p
    cg.CGEventCreateMouseEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint32, CGPoint, ctypes.c_uint32]
    cg.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
    cg.CGEventSourceKeyState.restype = ctypes.c_bool
    cg.CGEventSourceKeyState.argtypes = [ctypes.c_int32, ctypes.c_uint16]
    cg.CGWarpMouseCursorPosition.argtypes = [CGPoint]
    cg.AXIsProcessTrusted.restype = ctypes.c_bool
    cg.CGEventTapCreate.restype = ctypes.c_void_p
    cg.CGEventTapCreate.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
                                    ctypes.c_uint64, TAP_CALLBACK, ctypes.c_void_p]
    cg.CGEventTapEnable.argtypes = [ctypes.c_void_p, ctypes.c_bool]
    cg.CGEventGetIntegerValueField.restype = ctypes.c_int64
    cg.CGEventGetIntegerValueField.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    cg.CGEventSetIntegerValueField.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int64]
    cg.CGEventKeyboardGetUnicodeString.restype = None
    cg.CGEventKeyboardGetUnicodeString.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
                                                   ctypes.POINTER(ctypes.c_ulong), ctypes.c_void_p]
    cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
    cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    cg.CGRectMakeWithDictionaryRepresentation.restype = ctypes.c_bool
    cg.CGRectMakeWithDictionaryRepresentation.argtypes = [ctypes.c_void_p, ctypes.POINTER(CGRect)]
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    cf.CFArrayGetCount.restype = ctypes.c_long
    cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
    cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
    cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
    cf.CFDictionaryGetValue.restype = ctypes.c_void_p
    cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    cf.CFNumberGetValue.restype = ctypes.c_bool
    cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    cf.CFMachPortCreateRunLoopSource.restype = ctypes.c_void_p
    cf.CFMachPortCreateRunLoopSource.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long]
    cf.CFRunLoopGetCurrent.restype = ctypes.c_void_p
    cf.CFRunLoopAddSource.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    cf.CFRunLoopRun.restype = None
    return cg, cf


def event_text(cg, event):
    """키 이벤트에 실린 글자. 휴대폰 원격 키보드는 키코드 대신 이것만 채우기도 한다."""
    buf = (ctypes.c_uint16 * 4)()
    length = ctypes.c_ulong(0)
    cg.CGEventKeyboardGetUnicodeString(event, 4, ctypes.byref(length), buf)
    return ''.join(chr(c) for c in buf[:length.value])


def tap_handler(cg, keys, clock=time.monotonic):
    """이벤트 탭 콜백: 핫키가 새로 눌리면(자동 반복 제외) keys 큐에 넣는다."""
    state = {}
    last = {}

    def put(code):
        code = KEY_ADD if code in ADD_KEYS else KEY_PAUSE if code in START_KEYS else code
        now = clock()
        if now - last.get(code, -DEBOUNCE) >= DEBOUNCE:
            last[code] = now
            keys.put(code)

    def handle(_proxy, kind, event, _info):
        if kind in TAP_DISABLED:
            if state.get('port'):
                cg.CGEventTapEnable(state['port'], True)
        elif kind == KEY_DOWN and not cg.CGEventGetIntegerValueField(event, FIELD_AUTOREPEAT):
            code = cg.CGEventGetIntegerValueField(event, FIELD_KEYCODE)
            if code not in HOTKEYS:
                code = CHAR_KEYS.get(event_text(cg, event))
            if code is not None:
                put(code)
        return event

    return handle, state


def start_key_tap(cg, cf):
    """키 입력을 이벤트 탭으로 받는다. 실제 키보드뿐 아니라 키보드 뷰어처럼
    프로그램이 만든 키 입력도 들어온다. 실패하면 None(권한 없음 등)."""
    keys = queue.Queue()
    handle, state = tap_handler(cg, keys)
    callback = TAP_CALLBACK(handle)
    ready = threading.Event()

    def run():
        port = cg.CGEventTapCreate(SESSION_TAP, HEAD_INSERT, LISTEN_ONLY, 1 << KEY_DOWN, callback, None)
        if not port:
            ready.set()
            return
        state['port'] = port
        source = cf.CFMachPortCreateRunLoopSource(None, port, 0)
        mode = ctypes.c_void_p.in_dll(cf, 'kCFRunLoopCommonModes')
        cf.CFRunLoopAddSource(cf.CFRunLoopGetCurrent(), source, mode)
        cg.CGEventTapEnable(port, True)
        ready.set()
        cf.CFRunLoopRun()

    thread = threading.Thread(target=run, daemon=True)
    thread.callback = callback  # 콜백이 가비지 컬렉션되지 않도록 붙잡아 둠
    thread.start()
    ready.wait(2)
    return keys if state.get('port') else None


def drain(keys):
    pressed = set()
    while True:
        try:
            pressed.add(keys.get_nowait())
        except queue.Empty:
            return pressed


def main():
    try:
        cg, cf = load()
    except (RuntimeError, OSError) as exc:
        print(f'실행 불가: {exc}', file=sys.stderr)
        return 1

    def cursor():
        ev = cg.CGEventCreate(None)
        p = cg.CGEventGetLocation(ev)
        cf.CFRelease(ev)
        return round(p.x), round(p.y)

    def held():
        return {key for key in HOTKEYS if cg.CGEventSourceKeyState(HID_STATE, key)}

    def post(kind, x, y):
        ev = cg.CGEventCreateMouseEvent(None, kind, CGPoint(x, y), LEFT_BUTTON)
        # 같은 자리를 연달아 누르면 맥이 더블/트리플클릭으로 묶어 버려 앱이 클릭을 덜 셈.
        # 매번 '한 번 클릭'으로 표시해서 지정한 횟수만큼 따로따로 클릭되게 함
        cg.CGEventSetIntegerValueField(ev, FIELD_CLICK_STATE, 1)
        cg.CGEventPost(HID_TAP, ev)
        cf.CFRelease(ev)

    keys_ = {name: ctypes.c_void_p.in_dll(cg, name)
             for name in ('kCGWindowNumber', 'kCGWindowLayer', 'kCGWindowBounds')}

    def number(d, name):
        value = ctypes.c_int(0)
        ref = cf.CFDictionaryGetValue(d, keys_[name])
        if ref:
            cf.CFNumberGetValue(ref, CF_NUMBER_INT, ctypes.byref(value))
        return value.value

    def windows():
        """화면에 보이는 창 목록(앞쪽부터)."""
        info = cg.CGWindowListCopyWindowInfo(ON_SCREEN_ONLY, NO_WINDOW)
        if not info:
            return []
        result = []
        try:
            for i in range(cf.CFArrayGetCount(info)):
                d = cf.CFArrayGetValueAtIndex(info, i)
                rect = CGRect()
                bounds = cf.CFDictionaryGetValue(d, keys_['kCGWindowBounds'])
                if bounds and cg.CGRectMakeWithDictionaryRepresentation(bounds, ctypes.byref(rect)):
                    result.append((number(d, 'kCGWindowNumber'), number(d, 'kCGWindowLayer'),
                                   (rect.x, rect.y, rect.w, rect.h)))
        finally:
            cf.CFRelease(info)
        return result

    def press(x, y):
        post(LEFT_DOWN, x, y)
        try:
            time.sleep(random.uniform(HOLD_MIN, HOLD_MAX))
        finally:
            post(LEFT_UP, x, y)

    def click(x, y):
        x += random.randint(-JITTER, JITTER)
        y += random.randint(-JITTER, JITTER)
        try:
            inactive = needs_activation(windows(), x, y)
        except Exception:
            inactive = False
        if inactive:
            press(x, y)  # 비활성 창이면 먼저 한 번 눌러 활성화
            time.sleep(ACTIVATE_WAIT)
        post(LEFT_DOWN, x, y)
        try:
            time.sleep(random.uniform(HOLD_MIN, HOLD_MAX))
        finally:
            post(LEFT_UP, x, y)
        return x, y

    def restore(origin, last):
        # 한 주기가 끝난 뒤에 한 번만 원래 자리로 돌림 (클릭마다 왔다갔다하면 커서가 깜빡임)
        # 그 사이 사용자가 마우스를 움직였으면 건드리지 않음
        if origin and last and abs(cursor()[0] - last[0]) <= 1 and abs(cursor()[1] - last[1]) <= 1:
            time.sleep(0.02)
            cg.CGWarpMouseCursorPosition(CGPoint(*origin))

    def gap():
        return random.uniform(MIN_SEC, MAX_SEC)

    print('=' * 50)
    print(f' macOS 자동 클릭기 ({POINTS}곳, {MIN_SEC:g}~{MAX_SEC:g}초 무작위 간격)')
    print(f'  1  : 지금 마우스 위치를 클릭 위치로 추가 (최대 {POINTS}곳, 다 찬 뒤 누르면 처음부터)')
    print('  9  : 시작 / 일시정지 (위치를 다 지정한 뒤 9를 눌러야 클릭 시작)')
    print('  F10 또는 Ctrl+C : 종료')
    print('  F7 : 위치 모두 지우기')
    print('  비상정지: 마우스를 화면 왼쪽 위 끝으로')
    print('=' * 50)
    if not cg.AXIsProcessTrusted():
        print('\n주의: 손쉬운 사용 권한이 없어 클릭이 무시될 수 있습니다.')
        print('시스템 설정 > 개인정보 보호 및 보안 > 손쉬운 사용 에서 터미널을 켜고 다시 실행하세요.')
    keys = start_key_tap(cg, cf)
    if keys is None:
        print('\n주의: 키 감시를 시작하지 못해 실제 키보드 입력만 인식합니다(키보드 뷰어 입력은 무시됨).')
        print('시스템 설정 > 개인정보 보호 및 보안 > 입력 모니터링 에서 터미널을 켜고 다시 실행하세요.')
    print('\n첫 번째 클릭할 곳에 마우스를 올리고 1을 누르세요. 다 지정한 뒤 9를 누르면 시작합니다...', flush=True)

    previous = held()
    targets, step, paused, next_click, count = [], 0, True, 0.0, 0
    origin = last = None
    try:
        while True:
            if keys is not None:
                pressed = drain(keys)  # 실제 키보드 + 키보드 뷰어
            else:
                current = held()
                pressed = current - previous
                previous = current
                pressed = {KEY_PAUSE if k in START_KEYS else k for k in pressed}
            if KEY_QUIT in pressed:
                print('\nF10: 종료합니다.')
                break
            if KEY_RESET in pressed and targets:
                targets, step = [], 0
                restore(origin, last)  # 주기 중간에 끊겼으면 커서를 돌려놓음
                origin = None
                print('\n위치를 모두 지웠습니다. 1로 다시 지정하세요.', flush=True)
            if ADD_KEYS & pressed:
                if len(targets) >= POINTS:
                    targets = []
                targets.append(cursor())
                step, paused = 0, True  # 지정하는 동안은 멈춤. 9를 눌러야 시작
                restore(origin, last)  # 주기 중간에 끊겼으면 커서를 돌려놓음
                origin = None
                print(f'\n위치 {len(targets)}/{POINTS} 지정: {targets[-1]}  (다 지정했으면 9를 눌러 시작)', flush=True)
            if KEY_PAUSE in pressed and targets:  # 9 또는 F9
                paused, step = not paused, 0
                restore(origin, last)  # 주기 중간에 끊겼으면 커서를 돌려놓음
                origin = None
                next_click = time.monotonic()  # 9를 누르면 바로 첫 클릭
                print('\n일시정지 (9를 누르면 다시 시작)' if paused else '\n시작', flush=True)
            x, y = cursor()
            if targets and x <= 2 and y <= 2:
                print('\n마우스가 왼쪽 위 모서리에 있어 비상 정지했습니다.')
                break
            if targets and not paused and time.monotonic() >= next_click:
                step %= len(targets)
                if step == 0:
                    origin = cursor()
                pos = last = click(*targets[step])
                count += 1
                print(f'\r클릭 {count}회  위치 {step + 1}번 실제 {pos}   ', end='', flush=True)
                step += 1
                if step < len(targets):
                    next_click = time.monotonic() + random.uniform(GAP_MIN, GAP_MAX)
                else:
                    step = 0
                    next_click = time.monotonic() + gap()
                    restore(origin, last)
                    origin = None
            time.sleep(0.03)
    except KeyboardInterrupt:
        print('\n종료합니다.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
