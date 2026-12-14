import unittest

import click_cycle as cycle


class FixedRandom:
    """구간마다 다른 값을 돌려줘 어느 대기인지 구분할 수 있게 함: 클릭 간격 0.3, 절반 사이 쉬기 3.0, 주기 간격 4.0."""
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

    def test_10_points_click_5_then_3_seconds_then_5(self):
        waits, clicks = self.schedule(10)
        self.assertEqual(clicks, 10)  # 두 배가 아니라 지정한 수만큼
        self.assertEqual(waits[4], 3.0)  # 5번째 클릭 뒤 3초
        self.assertTrue(all(w == cycle.GAP_MIN for i, w in enumerate(waits[:-1]) if i != 4))
        self.assertEqual(waits[-1], 4.0)  # 다 누르면 원래 주기 간격

    def test_48_points_click_24_then_24(self):
        self.assertEqual(cycle.POINTS, 48)
        waits, clicks = self.schedule(48)
        self.assertEqual(clicks, 48)
        self.assertEqual(waits.index(3.0), 23)

    def test_odd_count_front_half_is_bigger(self):
        waits, clicks = self.schedule(7)
        self.assertEqual(clicks, 7)
        self.assertEqual(waits.index(3.0), 3)  # 4번 누르고 3초

    def test_single_point(self):
        waits, clicks = self.schedule(1)
        self.assertEqual((clicks, waits), (1, [4.0]))

    def test_add_point_limit(self):
        points = []
        for i in range(48):
            points = cycle.add_point(points, i)
        self.assertEqual(len(points), 48)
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


class PassDelayRangeTests(unittest.TestCase):
    def test_break_between_halves_is_random_3_to_5_5_seconds(self):
        import random
        rng = random.Random(1)
        waits = {round(cycle.next_delay(5, 10, 4.0, 7.0, rng=rng)[0], 3) for _ in range(500)}
        self.assertTrue(all(3.0 <= w <= 5.5 for w in waits))
        self.assertGreater(len(waits), 50)  # 고정값이 아님
        self.assertEqual((cycle.PASS_MIN, cycle.PASS_MAX), (3.0, 5.5))
