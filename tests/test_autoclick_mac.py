import queue
import unittest
import autoclick_mac as app


class FakeCG:
    def __init__(self, fields):
        self.fields, self.enabled = fields, []

    def CGEventGetIntegerValueField(self, event, field):
        return self.fields[event][field]

    def CGEventTapEnable(self, port, on):
        self.enabled.append((port, on))


class MacKeyTapTests(unittest.TestCase):
    def make(self, fields):
        cg = FakeCG(fields)
        keys = queue.Queue()
        handle, state = app.tap_handler(cg, keys)
        return cg, keys, handle, state

    def test_software_and_hardware_hotkeys_are_queued(self):
        fields = {'f8': {app.FIELD_AUTOREPEAT: 0, app.FIELD_KEYCODE: app.KEY_ADD},
                  'a': {app.FIELD_AUTOREPEAT: 0, app.FIELD_KEYCODE: 0}}
        _, keys, handle, _ = self.make(fields)
        self.assertEqual(handle(None, app.KEY_DOWN, 'f8', None), 'f8')
        handle(None, app.KEY_DOWN, 'a', None)
        self.assertEqual(app.drain(keys), {app.KEY_ADD})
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


if __name__ == '__main__':
    unittest.main()
