import unittest

import autoclick
import autoclick_background


class FakeKeys:
    """GetAsyncKeyState 흉내: vk마다 읽을 값 목록을 차례로 돌려줌 (끝나면 0)."""

    def __init__(self, values):
        self.values = {vk: list(v) for vk, v in values.items()}

    def __call__(self, vk):
        seq = self.values.get(vk, [])
        return seq.pop(0) if seq else 0


class KeyWatcherTests(unittest.TestCase):
    def check(self, module):
        F8, F9 = module.VK_ADD, module.VK_START
        self.assertEqual((F8, F9), (0x77, 0x78))
        # 첫 값은 생성할 때 기록 지우기로 읽힘
        read = FakeKeys({F8: [1, 0x8000, 0x8000, 0, 0x0001, 0], F9: [0, 0, 0, 0, 0, 0]})
        watcher = module.KeyWatcher((F8, F9), read)
        self.assertEqual(watcher.pressed(), {F8})  # 누르기 시작
        self.assertEqual(watcher.pressed(), set())  # 계속 누르고 있음
        self.assertEqual(watcher.pressed(), set())  # 뗌
        self.assertEqual(watcher.pressed(), {F8})  # 확인 사이에 짧게 눌렀다 뗌
        self.assertEqual(watcher.pressed(), set())

    def test_normal_mode_keys(self):
        self.check(autoclick)

    def test_background_mode_keys(self):
        self.check(autoclick_background)

    def test_lparam_packs_client_coords(self):
        self.assertEqual(autoclick_background.lparam(10, 20), (20 << 16) | 10)


if __name__ == '__main__':
    unittest.main()
