import queue
import unittest
import autoclick_mac as app


class FakeCG:
    def __init__(self, fields):
        self.fields, self.enabled = fields, []

    def CGEventGetIntegerValueField(self, event, field):
        return self.fields[event][field]

    def CGEventKeyboardGetUnicodeString(self, event, size, length, buf):
        text = self.fields[event].get('text', '')
        import ctypes
        arr = ctypes.cast(buf, ctypes.POINTER(ctypes.c_uint16))
        for i, ch in enumerate(text[:size]):
            arr[i] = ord(ch)
        length._obj.value = len(text[:size])

    def CGEventTapEnable(self, port, on):
        self.enabled.append((port, on))


class ActivationTests(unittest.TestCase):
    # 앞쪽부터: 메뉴바(레이어 25), 크롬1(맨 앞), 크롬2, 크롬3
    WINDOWS = [(1, 25, (0, 0, 1440, 25)),
               (10, 0, (0, 25, 500, 800)),
               (20, 0, (500, 25, 500, 800)),
               (30, 0, (1000, 25, 440, 800))]

    def test_front_window_is_clicked_once(self):
        self.assertFalse(app.needs_activation(self.WINDOWS, 100, 300))

    def test_back_windows_need_activation(self):
        self.assertTrue(app.needs_activation(self.WINDOWS, 700, 300))
        self.assertTrue(app.needs_activation(self.WINDOWS, 1200, 300))

    def test_overlap_uses_topmost_window(self):
        wins = [(10, 0, (0, 0, 800, 800)), (20, 0, (400, 0, 800, 800))]
        self.assertFalse(app.needs_activation(wins, 600, 100))  # 크롬1이 덮고 있음
        self.assertTrue(app.needs_activation(wins, 1000, 100))

    def test_no_window_under_point(self):
        self.assertFalse(app.needs_activation(self.WINDOWS, 5000, 5000))


class MacKeyTapTests(unittest.TestCase):
    def make(self, fields, clock=None):
        cg = FakeCG(fields)
        keys = queue.Queue()
        self.now = [0.0]
        handle, state = app.tap_handler(cg, keys, clock or (lambda: self.now[0]))
        return cg, keys, handle, state

    def test_software_and_hardware_hotkeys_are_queued(self):
        fields = {'one': {app.FIELD_AUTOREPEAT: 0, app.FIELD_KEYCODE: app.KEY_ADD},
                  'a': {app.FIELD_AUTOREPEAT: 0, app.FIELD_KEYCODE: 0}}
        _, keys, handle, _ = self.make(fields)
        self.assertEqual(handle(None, app.KEY_DOWN, 'one', None), 'one')
        handle(None, app.KEY_DOWN, 'a', None)
        self.assertEqual(app.drain(keys), {app.KEY_ADD})
        self.assertEqual(app.drain(keys), set())

    def test_add_key_is_number_one(self):
        self.assertEqual(app.KEY_ADD, 18)  # kVK_ANSI_1
        fields = {'pad': {app.FIELD_AUTOREPEAT: 0, app.FIELD_KEYCODE: app.KEY_ADD_PAD}}
        _, keys, handle, _ = self.make(fields)
        handle(None, app.KEY_DOWN, 'pad', None)
        self.assertTrue(app.ADD_KEYS & app.drain(keys))

    def test_remote_keyboard_text_one_adds_point(self):
        # 원격 앱이 키코드 0에 글자 '1'만 실어 보내는 경우
        fields = {'remote': {app.FIELD_AUTOREPEAT: 0, app.FIELD_KEYCODE: 0, 'text': '1'},
                  'a': {app.FIELD_AUTOREPEAT: 0, app.FIELD_KEYCODE: 0, 'text': 'a'}}
        _, keys, handle, _ = self.make(fields)
        handle(None, app.KEY_DOWN, 'remote', None)
        handle(None, app.KEY_DOWN, 'a', None)
        self.assertEqual(app.drain(keys), {app.KEY_ADD})

    def test_double_delivery_counts_once(self):
        # 원격 앱이 한 번 누름을 키코드와 글자로 두 번 보내도 위치는 한 번만 추가
        fields = {'code': {app.FIELD_AUTOREPEAT: 0, app.FIELD_KEYCODE: app.KEY_ADD},
                  'text': {app.FIELD_AUTOREPEAT: 0, app.FIELD_KEYCODE: 0, 'text': '1'}}
        _, keys, handle, _ = self.make(fields)
        handle(None, app.KEY_DOWN, 'code', None)
        self.now[0] = 0.05
        handle(None, app.KEY_DOWN, 'text', None)
        self.assertEqual(keys.qsize(), 1)
        self.now[0] = 1.0
        handle(None, app.KEY_DOWN, 'code', None)
        self.assertEqual(keys.qsize(), 2)

    def test_two_is_start_key(self):
        self.assertEqual(app.KEY_START, 19)  # kVK_ANSI_2
        fields = {'two': {app.FIELD_AUTOREPEAT: 0, app.FIELD_KEYCODE: app.KEY_START},
                  'pad': {app.FIELD_AUTOREPEAT: 0, app.FIELD_KEYCODE: app.KEY_START_PAD},
                  'text': {app.FIELD_AUTOREPEAT: 0, app.FIELD_KEYCODE: 0, 'text': '2'}}
        _, keys, handle, _ = self.make(fields)
        for i, name in enumerate(('two', 'pad', 'text')):
            self.now[0] = i * 1.0
            handle(None, app.KEY_DOWN, name, None)
            self.assertEqual(app.drain(keys), {app.KEY_START})

    def test_nine_is_no_longer_a_hotkey(self):
        fields = {'nine': {app.FIELD_AUTOREPEAT: 0, app.FIELD_KEYCODE: 25, 'text': '9'}}
        _, keys, handle, _ = self.make(fields)
        handle(None, app.KEY_DOWN, 'nine', None)
        self.assertEqual(app.drain(keys), set())

    def test_autorepeat_is_ignored(self):
        fields = {'held': {app.FIELD_AUTOREPEAT: 1, app.FIELD_KEYCODE: app.KEY_PAUSE}}
        _, keys, handle, _ = self.make(fields)
        handle(None, app.KEY_DOWN, 'held', None)
        self.assertEqual(app.drain(keys), set())

    def test_disabled_tap_is_reenabled(self):
        cg, _, handle, state = self.make({})
        state['port'] = 'port'
        handle(None, app.TAP_DISABLED[0], None, None)
        self.assertEqual(cg.enabled, [('port', True)])


class MacKeyActionTests(unittest.TestCase):
    def test_one_adds_and_two_starts_while_stopped(self):
        self.assertEqual(app.apply_keys({app.KEY_ADD}, running=False, has_targets=False), {'add'})
        self.assertEqual(app.apply_keys({app.KEY_START}, running=False, has_targets=True), {'start'})

    def test_two_without_points_does_nothing(self):
        self.assertEqual(app.apply_keys({app.KEY_START}, running=False, has_targets=False), set())

    def test_typing_one_or_two_while_running_is_ignored(self):
        self.assertEqual(app.apply_keys({app.KEY_ADD, app.KEY_START}, running=True, has_targets=True), set())

    def test_f9_pauses_and_resumes(self):
        self.assertEqual(app.apply_keys({app.KEY_PAUSE}, running=True, has_targets=True), {'pause'})
        self.assertEqual(app.apply_keys({app.KEY_PAUSE}, running=False, has_targets=True), {'resume'})

    def test_quit_and_reset_work_while_running(self):
        self.assertEqual(app.apply_keys({app.KEY_QUIT, app.KEY_RESET}, running=True, has_targets=True),
                         {'quit', 'reset'})


if __name__ == '__main__':
    unittest.main()
