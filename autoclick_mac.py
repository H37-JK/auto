# macOS 자동 클릭기: 지정한 위치들을 순서대로 클릭 (추가 설치 필요 없음)
#   1  : 지금 마우스가 있는 위치를 클릭 위치로 추가 (최대 POINTS곳, 다 찬 뒤 누르면 처음부터)
#   2  : 시작 (1로 위치를 다 지정한 뒤 2를 눌러야 클릭을 시작함)
#   F9 : 일시정지 / 다시 시작
#   F10 : 종료 (Ctrl+C 도 가능)
#   F7 : 지정한 위치 모두 지우기 (처음부터 다시 지정)
#   (전역으로 감지함. 맥북은 기본 설정이면 fn 키를 같이 눌러야 F7, F9, F10으로 인식됨)
#   (키보드 뷰어/손쉬운 사용 키보드로 누른 키도 인식함)
#   비상 정지: 마우스를 화면 왼쪽 위 모서리로 밀어 넣기
# 한 주기: 지정한 위치의 앞쪽 절반 → 3~5.5초 쉬고 → 나머지 절반 (10곳이면 5번, 쉬고, 5번) → 6.5~8.5초 쉬고 다음 주기
# 실행 중에도 타자·마우스를 써도 됨:
#   - 클릭하는 동안에는 1, 2 키를 무시하므로 글을 쓰다 1, 2를 쳐도 클릭기가 반응하지 않음
#   - 마우스나 키보드를 쓰는 동안(그리고 멈춘 뒤 IDLE_SEC초 동안)은 클릭을 미룸
#   - 클릭마다 커서를 바로 원래 자리로, 타자 치던 앱·창을 다시 앞으로 돌려놓음
# 처음 실행할 때 시스템 설정 > 개인정보 보호 및 보안 에서 터미널에
# '손쉬운 사용'과 '입력 모니터링' 권한을 줘야 클릭과 키 입력이 동작합니다.
import ctypes
import ctypes.util
import queue
import random
import sys
import threading
import time

from click_cycle import POINTS, add_point, clicks_per_cycle, next_delay, user_busy

MIN_SEC, MAX_SEC = 6.5, 8.5  # 주기 사이 간격(초)
HOLD_MIN, HOLD_MAX = 0.05, 0.12  # 누르고 떼는 사이 무작위 시간(초)
JITTER = 3  # 클릭 위치 흔들림(픽셀)

# macOS 가상 키코드: 1(숫자줄), 1(숫자패드), 2(숫자줄), 2(숫자패드), F9, F10, F7
KEY_ADD, KEY_ADD_PAD, KEY_START, KEY_START_PAD = 18, 83, 19, 84
KEY_PAUSE, KEY_QUIT, KEY_RESET = 101, 109, 98
ADD_KEYS = {KEY_ADD, KEY_ADD_PAD}
START_KEYS = {KEY_START, KEY_START_PAD}  # 시작(멈춰 있을 때만)
HID_STATE = 1  # kCGEventSourceStateHIDSystemState
HID_TAP = 0  # kCGHIDEventTap
LEFT_DOWN, LEFT_UP, MOUSE_MOVED = 1, 2, 5  # kCGEventLeftMouseDown / Up / MouseMoved
LEFT_BUTTON = 0
ANY_INPUT = 0xFFFFFFFF  # kCGAnyInputEventType
ACTIVATE_WAIT = 0.25  # 비활성 창을 활성화하는 클릭 뒤 기다리는 시간(초)
ON_SCREEN_ONLY, NO_WINDOW = 1, 0  # kCGWindowListOptionOnScreenOnly, kCGNullWindowID
CF_NUMBER_INT = 9  # kCFNumberIntType
CF_UTF8 = 0x08000100  # kCFStringEncodingUTF8
FIELD_CLICK_STATE = 1  # kCGMouseEventClickState: 1=한 번 클릭, 2=더블클릭, 3=트리플클릭
SESSION_TAP = 1  # kCGSessionEventTap: 키보드 뷰어 같은 소프트웨어 키 입력도 지나감
HEAD_INSERT = 0  # kCGHeadInsertEventTap
LISTEN_ONLY = 1  # kCGEventTapOptionListenOnly
KEY_DOWN = 10  # kCGEventKeyDown
TAP_DISABLED = (0xFFFFFFFE, 0xFFFFFFFF)  # 시간초과/사용자 입력으로 탭이 꺼짐
FIELD_AUTOREPEAT, FIELD_KEYCODE = 8, 9  # kCGKeyboardEventAutorepeat / Keycode
HOTKEYS = (KEY_ADD, KEY_ADD_PAD, KEY_START, KEY_START_PAD, KEY_PAUSE, KEY_QUIT, KEY_RESET)
ACTIVATE_IGNORING_OTHER_APPS = 1 << 1  # NSApplicationActivateIgnoringOtherApps
# 같은 키가 이 시간(초) 안에 또 들어오면 한 번으로 침 (원격 앱이 한 번 누름을 두 번 보내는 경우)
DEBOUNCE = 0.35
# 원격 데스크톱 앱(휴대폰 키보드)은 키코드 없이 글자만 실어 보내는 경우가 있어 글자로도 확인
CHAR_KEYS = {'1': KEY_ADD, '2': KEY_START, '': KEY_PAUSE, '': KEY_QUIT, '': KEY_RESET}
TAP_CALLBACK = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p)


class CGPoint(ctypes.Structure):
    _fields_ = [('x', ctypes.c_double), ('y', ctypes.c_double)]


class CGRect(ctypes.Structure):
    _fields_ = [('x', ctypes.c_double), ('y', ctypes.c_double), ('w', ctypes.c_double), ('h', ctypes.c_double)]


def normalize(code):
    """숫자줄·숫자패드 키를 한 가지로 묶음."""
    if code in ADD_KEYS:
        return KEY_ADD
    if code in START_KEYS:
        return KEY_START
    return code


def apply_keys(pressed, running, has_targets):
    """눌린 키로 할 일을 정함. 클릭하는 동안(running)은 1, 2를 무시해서 타자를 쳐도 반응하지 않음.
    돌려주는 값: {'quit', 'reset', 'add', 'start', 'pause', 'resume'} 중 해당하는 것들."""
    actions = set()
    if KEY_QUIT in pressed:
        actions.add('quit')
    if KEY_RESET in pressed and has_targets:
        actions.add('reset')
    if not running and KEY_ADD in pressed:
        actions.add('add')
    if not running and KEY_START in pressed and (has_targets or 'add' in actions):
        actions.add('start')
    if KEY_PAUSE in pressed and (has_targets or 'add' in actions):
        actions.add('pause' if running else 'resume')
    return actions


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
    cg.CGEventSourceButtonState.restype = ctypes.c_bool
    cg.CGEventSourceButtonState.argtypes = [ctypes.c_int32, ctypes.c_uint32]
    cg.CGEventSourceSecondsSinceLastEventType.restype = ctypes.c_double
    cg.CGEventSourceSecondsSinceLastEventType.argtypes = [ctypes.c_int32, ctypes.c_uint32]
    cg.AXIsProcessTrusted.restype = ctypes.c_bool
    cg.AXUIElementCreateApplication.restype = ctypes.c_void_p
    cg.AXUIElementCreateApplication.argtypes = [ctypes.c_int]
    cg.AXUIElementCopyAttributeValue.restype = ctypes.c_int32
    cg.AXUIElementCopyAttributeValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    cg.AXUIElementSetAttributeValue.restype = ctypes.c_int32
    cg.AXUIElementSetAttributeValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    cg.AXUIElementPerformAction.restype = ctypes.c_int32
    cg.AXUIElementPerformAction.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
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
    cf.CFEqual.restype = ctypes.c_bool
    cf.CFEqual.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    cf.CFStringCreateWithCString.restype = ctypes.c_void_p
    cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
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


class Focus:
    """클릭 전에 앞에 있던 앱과 그 앱의 창(키보드 입력이 가는 곳)을 기억했다가, 클릭 때문에
    바뀌었으면 되돌린다. 실패해도 클릭에는 영향이 없도록 모든 오류를 삼킨다."""

    def __init__(self, cg, cf):
        self.cg, self.cf = cg, cf
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library('objc'))
        ctypes.cdll.LoadLibrary('/System/Library/Frameworks/AppKit.framework/AppKit')
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        objc.objc_autoreleasePoolPush.restype = ctypes.c_void_p
        objc.objc_autoreleasePoolPop.argtypes = [ctypes.c_void_p]
        self.objc = objc
        addr = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
        self.send_id = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(addr)
        self.send_int = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(addr)
        self.send_activate = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)(addr)
        self.workspace = objc.objc_getClass(b'NSWorkspace')
        self.focused_attr = cf.CFStringCreateWithCString(None, b'AXFocusedWindow', CF_UTF8)
        self.main_attr = cf.CFStringCreateWithCString(None, b'AXMain', CF_UTF8)
        self.raise_action = cf.CFStringCreateWithCString(None, b'AXRaise', CF_UTF8)
        self.true = ctypes.c_void_p.in_dll(cf, 'kCFBooleanTrue')

    def sel(self, name):
        return self.objc.sel_registerName(name)

    def _front_app(self):
        ws = self.send_id(self.workspace, self.sel(b'sharedWorkspace'))
        app = self.send_id(ws, self.sel(b'frontmostApplication'))
        if not app:
            return None, -1
        return app, self.send_int(app, self.sel(b'processIdentifier'))

    def _focused_window(self, pid):
        ax_app = self.cg.AXUIElementCreateApplication(pid)
        if not ax_app:
            return None
        win = ctypes.c_void_p()
        try:
            err = self.cg.AXUIElementCopyAttributeValue(ax_app, self.focused_attr, ctypes.byref(win))
        finally:
            self.cf.CFRelease(ax_app)
        return win.value if err == 0 and win.value else None

    def save(self):
        try:
            pool = self.objc.objc_autoreleasePoolPush()
            try:
                app, pid = self._front_app()
                if not app:
                    return None
                self.send_id(app, self.sel(b'retain'))
                return app, pid, self._focused_window(pid)
            finally:
                self.objc.objc_autoreleasePoolPop(pool)
        except Exception:
            return None

    def restore(self, saved):
        if not saved:
            return
        app, pid, win = saved
        try:
            pool = self.objc.objc_autoreleasePoolPush()
            try:
                _, current_pid = self._front_app()
                current_win = self._focused_window(pid)
                changed = current_pid != pid or (win and current_win and not self.cf.CFEqual(win, current_win))
                if changed:
                    self.send_activate(app, self.sel(b'activateWithOptions:'), ACTIVATE_IGNORING_OTHER_APPS)
                    if win:
                        self.cg.AXUIElementSetAttributeValue(win, self.main_attr, self.true)
                        self.cg.AXUIElementPerformAction(win, self.raise_action)
                if current_win:
                    self.cf.CFRelease(current_win)
            finally:
                self.objc.objc_autoreleasePoolPop(pool)
        except Exception:
            pass
        finally:
            try:
                if win:
                    self.cf.CFRelease(win)
                self.send_id(app, self.sel(b'release'))
            except Exception:
                pass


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
        code = normalize(code)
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
    try:
        focus = Focus(cg, cf)
    except Exception:
        focus = None  # 앞 창 되돌리기를 못 써도 클릭은 동작

    def cursor():
        ev = cg.CGEventCreate(None)
        p = cg.CGEventGetLocation(ev)
        cf.CFRelease(ev)
        return round(p.x), round(p.y)

    def held():
        return {key for key in HOTKEYS if cg.CGEventSourceKeyState(HID_STATE, key)}

    def post(kind, x, y):
        ev = cg.CGEventCreateMouseEvent(None, kind, CGPoint(x, y), LEFT_BUTTON)
        if kind != MOUSE_MOVED:
            # 같은 자리를 연달아 누르면 맥이 더블/트리플클릭으로 묶어 버려 앱이 클릭을 덜 셈.
            # 매번 '한 번 클릭'으로 표시해서 지정한 횟수만큼 따로따로 클릭되게 함
            cg.CGEventSetIntegerValueField(ev, FIELD_CLICK_STATE, 1)
        cg.CGEventPost(HID_TAP, ev)
        cf.CFRelease(ev)

    def buttons_held():
        return any(cg.CGEventSourceButtonState(HID_STATE, b) for b in (0, 1, 2))

    def idle_seconds():
        return cg.CGEventSourceSecondsSinceLastEventType(HID_STATE, ANY_INPUT)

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
        origin = cursor()
        saved = focus.save() if focus else None
        try:
            try:
                inactive = needs_activation(windows(), x, y)
            except Exception:
                inactive = False
            if inactive:
                press(x, y)  # 비활성 창이면 먼저 한 번 눌러 활성화
                time.sleep(ACTIVATE_WAIT)
            press(x, y)
        finally:
            # 커서를 바로 원래 자리로 (CGWarp 대신 이동 이벤트를 보내서 마우스가 잠깐 멈추지 않게)
            post(MOUSE_MOVED, *origin)
            if focus:
                time.sleep(0.1)
                focus.restore(saved)  # 클릭 때문에 앞으로 나온 앱·창이 있으면 타자 치던 창으로 되돌림
        return x, y

    print('=' * 50)
    print(f' macOS 자동 클릭기 (최대 {POINTS}곳, 주기당 지정한 수만큼 클릭: 절반, 3~5.5초, 나머지 절반)')
    print(f'  1  : 지금 마우스 위치를 클릭 위치로 추가 (최대 {POINTS}곳, 다 찬 뒤 누르면 처음부터)')
    print('  2  : 시작 (위치를 다 지정한 뒤 2를 눌러야 클릭 시작)')
    print('  F9 : 일시정지 / 다시 시작')
    print('  F10 또는 Ctrl+C : 종료')
    print('  F7 : 위치 모두 지우기')
    print('  비상정지: 마우스를 화면 왼쪽 위 끝으로')
    print('  클릭하는 동안에는 1, 2 키를 무시하니 타자·마우스를 쓰셔도 됩니다')
    print('=' * 50)
    if not cg.AXIsProcessTrusted():
        print('\n주의: 손쉬운 사용 권한이 없어 클릭이 무시될 수 있습니다.')
        print('시스템 설정 > 개인정보 보호 및 보안 > 손쉬운 사용 에서 터미널을 켜고 다시 실행하세요.')
    keys = start_key_tap(cg, cf)
    if keys is None:
        print('\n주의: 키 감시를 시작하지 못해 실제 키보드 입력만 인식합니다(키보드 뷰어 입력은 무시됨).')
        print('시스템 설정 > 개인정보 보호 및 보안 > 입력 모니터링 에서 터미널을 켜고 다시 실행하세요.')
    print('\n클릭할 곳에 마우스를 올리고 1로 지정하세요. 다 지정한 뒤 2를 누르면 시작합니다...', flush=True)

    previous = held()
    targets, done, paused, next_click, count = [], 0, True, 0.0, 0
    last_own = float('-inf')  # 마지막으로 클릭을 보낸 시각(time.monotonic)
    try:
        while True:
            if keys is not None:
                pressed = drain(keys)  # 실제 키보드 + 키보드 뷰어
            else:
                current = held()
                pressed = {normalize(k) for k in current - previous}
                previous = current
            actions = apply_keys(pressed, not paused, bool(targets))
            if 'quit' in actions:
                print('\nF10: 종료합니다.')
                break
            if 'reset' in actions:
                targets, done, paused = [], 0, True
                print('\n위치를 모두 지웠습니다. 1로 다시 지정하세요.', flush=True)
            if 'add' in actions:
                targets = add_point(targets, cursor())
                done = 0
                print(f'\n위치 {len(targets)}/{POINTS} 지정: {targets[-1]}  '
                      f'(한 주기 {clicks_per_cycle(len(targets))}번, 다 지정했으면 2를 눌러 시작)', flush=True)
            if actions & {'start', 'resume'}:
                paused, done = False, 0
                next_click = time.monotonic()  # 시작하면 바로 첫 클릭
                print('\n시작 (F9: 일시정지)', flush=True)
            elif 'pause' in actions:
                paused, done = True, 0
                print('\n일시정지 (F9: 다시 시작, 멈춘 동안 1로 위치 추가 가능)', flush=True)
            x, y = cursor()
            if targets and x <= 2 and y <= 2:
                print('\n마우스가 왼쪽 위 모서리에 있어 비상 정지했습니다.')
                break
            now = time.monotonic()
            if targets and not paused and now >= next_click:
                if buttons_held() or user_busy(idle_seconds(), now - last_own):
                    time.sleep(0.03)  # 사용자가 마우스·키보드를 쓰는 중이면 잠시 미룸
                    continue
                pos = click(*targets[done % len(targets)])
                last_own = time.monotonic()
                count += 1
                done += 1
                print(f'\r클릭 {count}회  주기 안 {done}/{clicks_per_cycle(len(targets))}번째 실제 {pos}   ',
                      end='', flush=True)
                wait, finished = next_delay(done, len(targets), MIN_SEC, MAX_SEC)
                if finished:
                    done = 0
                next_click = time.monotonic() + wait
            time.sleep(0.03)
    except KeyboardInterrupt:
        print('\n종료합니다.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
