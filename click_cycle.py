# 윈도우·맥 공용: 클릭 순서·간격 계산과 '사용자가 지금 입력 중인지' 판단 (OS 기능은 쓰지 않음)
#
# 한 주기 = 지정한 위치들을 반으로 나눠, 앞쪽 절반을 순서대로 클릭 → 3~5.5초 쉬고 → 나머지 절반 클릭.
# 위치를 10곳 지정하면 5번 클릭, 3~5.5초 쉬고, 5번 클릭(한 주기 10번)하고, 다 끝나면 원래 주기 간격만큼
# 쉬었다가 다음 주기를 시작한다. 홀수면 앞쪽이 하나 더 많다(7곳이면 4번, 쉬고, 3번).
import random

POINTS = 48  # 지정할 수 있는 최대 위치 수 (한 주기에 지정한 수만큼 클릭)
PASS_MIN, PASS_MAX = 3.0, 5.5  # 앞쪽 절반을 다 누르고 나머지 절반을 시작하기 전 기다리는 시간(초), 주기마다 새로 뽑음
GAP_MIN, GAP_MAX = 0.3, 0.8  # 위치 사이 간격(초)
IDLE_SEC = 0.6  # 사용자가 이 시간 동안 마우스·키보드를 안 써야 클릭함
OWN_MARGIN = 0.15  # 우리가 보낸 클릭이 입력으로 잡히는 시점의 오차(초)


def add_point(points, point, limit=POINTS):
    """위치를 하나 추가. 이미 다 찼으면 처음부터 새로 시작."""
    if len(points) >= limit:
        return [point]
    return points + [point]


def clicks_per_cycle(count):
    """한 주기에 누르는 횟수 = 지정한 위치 수 (두 배가 아님)."""
    return count


def first_half(count):
    """쉬기 전에 누르는 앞쪽 절반의 개수. 홀수면 앞쪽이 하나 더 많다."""
    return (count + 1) // 2


def next_delay(done, count, cycle_min, cycle_max, rng=random, pass_min=PASS_MIN, pass_max=PASS_MAX):
    """done: 이번 주기에 지금까지 누른 횟수(방금 누른 것 포함), count: 지정한 위치 수.
    (다음 클릭까지 기다릴 초, 이번 주기가 끝났는지)를 돌려준다."""
    if done >= clicks_per_cycle(count):
        return rng.uniform(cycle_min, cycle_max), True
    if done == first_half(count):
        return rng.uniform(pass_min, pass_max), False  # 앞쪽 절반이 끝났으면 나머지 절반 전에 3~5.5초 쉼
    return rng.uniform(GAP_MIN, GAP_MAX), False


def user_busy(idle_sec, since_own_sec, idle_needed=IDLE_SEC, margin=OWN_MARGIN):
    """사용자가 방금까지 마우스나 키보드를 쓰고 있었으면 True (그럼 클릭을 잠시 미룸).
    idle_sec: OS가 알려주는 마지막 입력 이후 시간, since_own_sec: 우리가 마지막 클릭을 보낸 뒤 지난 시간.
    우리가 보낸 클릭도 입력으로 잡는 OS가 있어서, 마지막 입력이 우리 클릭보다 뒤일 때만 사용자 입력으로 본다."""
    if idle_sec >= idle_needed:
        return False
    return idle_sec < since_own_sec - margin
