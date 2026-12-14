# 윈도우·맥 공용: 클릭 순서·간격 계산과 '사용자가 지금 입력 중인지' 판단 (OS 기능은 쓰지 않음)
#
# 한 주기 = 지정한 위치들을 순서대로 한 바퀴 → PASS_DELAY초 쉬고 → 같은 위치들을 한 바퀴 더.
# 위치를 24곳 지정하면 한 주기에 24 + 24 = 48번 클릭하고, 다 끝나면 원래 주기 간격만큼 쉬었다가
# 다음 주기를 시작한다.
import random

POINTS = 24  # 지정할 수 있는 최대 위치 수 (24곳 × 2바퀴 = 한 주기 48번 클릭)
PASSES = 2  # 한 주기에 지정한 위치들을 몇 바퀴 돌지
PASS_DELAY = 3.0  # 첫 바퀴가 끝나고 두 번째 바퀴를 시작하기 전 기다리는 시간(초)
GAP_MIN, GAP_MAX = 0.3, 0.8  # 한 바퀴 안에서 위치 사이 간격(초)
IDLE_SEC = 0.6  # 사용자가 이 시간 동안 마우스·키보드를 안 써야 클릭함
OWN_MARGIN = 0.15  # 우리가 보낸 클릭이 입력으로 잡히는 시점의 오차(초)


def add_point(points, point, limit=POINTS):
    """위치를 하나 추가. 이미 다 찼으면 처음부터 새로 시작."""
    if len(points) >= limit:
        return [point]
    return points + [point]


def clicks_per_cycle(count, passes=PASSES):
    return count * passes


def next_delay(done, count, cycle_min, cycle_max, rng=random, passes=PASSES, pass_delay=PASS_DELAY):
    """done: 이번 주기에 지금까지 누른 횟수(방금 누른 것 포함), count: 지정한 위치 수.
    (다음 클릭까지 기다릴 초, 이번 주기가 끝났는지)를 돌려준다."""
    if done >= clicks_per_cycle(count, passes):
        return rng.uniform(cycle_min, cycle_max), True
    if done % count == 0:
        return pass_delay, False  # 한 바퀴가 끝났으면 다음 바퀴 전에 잠깐 쉼
    return rng.uniform(GAP_MIN, GAP_MAX), False


def user_busy(idle_sec, since_own_sec, idle_needed=IDLE_SEC, margin=OWN_MARGIN):
    """사용자가 방금까지 마우스나 키보드를 쓰고 있었으면 True (그럼 클릭을 잠시 미룸).
    idle_sec: OS가 알려주는 마지막 입력 이후 시간, since_own_sec: 우리가 마지막 클릭을 보낸 뒤 지난 시간.
    우리가 보낸 클릭도 입력으로 잡는 OS가 있어서, 마지막 입력이 우리 클릭보다 뒤일 때만 사용자 입력으로 본다."""
    if idle_sec >= idle_needed:
        return False
    return idle_sec < since_own_sec - margin
