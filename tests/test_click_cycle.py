import unittest

import click_cycle as cycle


class FixedRandom:
    def uniform(self, a, b):
        return a


class CycleTests(unittest.TestCase):
    def schedule(self, count):
        """한 주기 동안 클릭 사이 대기시간 목록과, 주기가 끝났는지."""
        waits, done = [], 0
        while True:
            done += 1
            wait, finished = cycle.next_delay(done, count, 4.0, 7.0, rng=FixedRandom())
            waits.append(wait)
            if finished:
                return waits, done

    def test_24_points_make_48_clicks_with_3_second_break(self):
        self.assertEqual(cycle.POINTS, 24)
        waits, clicks = self.schedule(24)
        self.assertEqual(clicks, 48)
        self.assertEqual(waits[23], 3.0)  # 24번째 클릭 뒤 3초 쉬고 두 번째 바퀴
        self.assertTrue(all(w == cycle.GAP_MIN for i, w in enumerate(waits[:-1]) if i != 23))
        self.assertEqual(waits[-1], 4.0)  # 48번 다 누르면 원래 주기 간격

    def test_fewer_points_repeat_twice(self):
        waits, clicks = self.schedule(5)
        self.assertEqual(clicks, 10)
        self.assertEqual(waits[4], 3.0)

    def test_single_point(self):
        waits, clicks = self.schedule(1)
        self.assertEqual((clicks, waits[0], waits[1]), (2, 3.0, 4.0))

    def test_add_point_limit(self):
        points = []
        for i in range(24):
            points = cycle.add_point(points, i)
        self.assertEqual(len(points), 24)
        self.assertEqual(cycle.add_point(points, 'new'), ['new'])


class UserBusyTests(unittest.TestCase):
    def test_idle_user_is_not_busy(self):
        self.assertFalse(cycle.user_busy(idle_sec=2.0, since_own_sec=10.0))

    def test_recent_user_input_is_busy(self):
        self.assertTrue(cycle.user_busy(idle_sec=0.1, since_own_sec=5.0))
        self.assertTrue(cycle.user_busy(idle_sec=0.1, since_own_sec=float('inf')))

    def test_our_own_click_is_not_counted_as_user_input(self):
        # 마지막 입력이 우리 클릭(0.3초 전)이면 사용자 입력이 아님
        self.assertFalse(cycle.user_busy(idle_sec=0.3, since_own_sec=0.3))

    def test_user_input_after_our_click_is_busy(self):
        self.assertTrue(cycle.user_busy(idle_sec=0.1, since_own_sec=0.5))


if __name__ == '__main__':
    unittest.main()
