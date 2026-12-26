"""VinFast: keep the wheel straight through a stop by reading the model path.

At a stop the model curvature is not a reliable turn request. The predicted
path is only a few metres long, and a small lateral offset becomes a large
curvature even when the path itself stays straight. On 000001f7 the path was
still about 30 m long and ended less than 1 m off centre, while the model
curvature was already about 0.013.

The path heading separates the two cases. A stop keeps the path heading
within about 4 degrees. A real turn bends the path past 5 degrees. Lateral
offset alone is not used, because a wheel that already yanked can leave the
path end off centre while the heading is still flat. A blinker or the driver
on the wheel follows the request immediately.

The hold uses speed, because the VF6 standstill flag drops out while the car
is still creeping. It starts when the car brakes toward a stop or is already
crawling, and it stays on until the car is back above 8 km/h. Slow driving
that never stopped is left alone.

On unless /data/qmpilot/VfStopStraight is 0.
"""
import math
import os
from pathlib import Path

from openpilot.common.realtime import DT_CTRL

KPH = 1 / 3.6
CREEP_KPH = 3.0
HOLD_END_KPH = 8.0
APPROACH_KPH = 6.0
BRAKE_A = -0.15

# Stop paths on 00000217, 00000218 and 000001f7 stayed under about 4 degrees
# of heading. Lateral offset alone is not a turn: a yanked wheel can leave the
# path end more than 1 m off centre while the heading is still flat.
# A short path makes the heading noisy, so it needs a larger bend.
TURN_HEAD_DEG = 5.0
SHORT_PATH_M = 5.0
SHORT_TURN_HEAD_DEG = 8.0
TURN_HOLD_S = 0.20
# 00000222 796.4 s: pulling 0.010 to zero at 0.05 /s took 0.2 s and the VF6
# wheel ran on to 14 deg, then snapped back at about 115 deg/s. 0.02 /s takes
# 0.5 s for that same pull.
STRAIGHT_RATE = 0.02
TURN_RATE = 0.08

PARAM = "VfStopStraight"
STORE_DIRS = (Path("/data/qmpilot"), Path("/persist/qmpilot"))
PARAM_PATH = None
PARAM_CHECK_FRAMES = 100


def _paths(path=None) -> list[Path]:
  if path is not None:
    return [Path(path)]
  return [d / PARAM for d in STORE_DIRS]


def stop_straight_enabled(path=PARAM_PATH) -> bool:
  """Default ON. The first readable 0/1 wins."""
  for p in _paths(path):
    try:
      text = p.read_text(encoding="utf-8").strip().lower()
    except OSError:
      continue
    if text in ("0", "false"):
      return False
    if text in ("1", "true"):
      return True
  return True


def set_stop_straight(on: bool, path=PARAM_PATH) -> None:
  text = "1" if on else "0"
  for dest in _paths(path):
    try:
      dest.parent.mkdir(parents=True, exist_ok=True)
      tmp = dest.with_name(dest.name + ".tmp")
      tmp.write_text(text, encoding="utf-8")
      os.replace(tmp, dest)
    except OSError:
      pass


def _slew(current: float, target: float, rate: float, dt: float) -> float:
  step = rate * dt
  return current + min(step, max(-step, target - current))


def path_is_straight(path_x, path_y) -> bool | None:
  """True when the predicted path stays straight. None when there is no path."""
  if path_x is None or path_y is None:
    return None
  n = min(len(path_x), len(path_y))
  if n < 3:
    return None
  i0 = max(0, n - 4)
  dx = float(path_x[n - 1]) - float(path_x[i0])
  dy = float(path_y[n - 1]) - float(path_y[i0])
  heading = abs(math.degrees(math.atan2(dy, dx))) if dx or dy else 0.0
  limit = SHORT_TURN_HEAD_DEG if float(path_x[n - 1]) < SHORT_PATH_M else TURN_HEAD_DEG
  return heading < limit


class StopStraight:
  def __init__(self, param_path=PARAM_PATH):
    self.param_path = param_path
    self.enabled = stop_straight_enabled(param_path)
    self._check = 0
    self.holding = False
    self.releasing = False
    self.turning = False
    self.out = 0.0
    self._turn_t = 0.0

  def _update_hold(self, v_kph: float, a_ego: float, standstill: bool) -> None:
    crawling = standstill or v_kph < CREEP_KPH
    approaching = v_kph < APPROACH_KPH and a_ego < BRAKE_A
    if crawling or approaching:
      self.holding = True
      self.releasing = False
    elif self.holding and v_kph >= HOLD_END_KPH:
      self.holding = False
      self.releasing = True

  def _update_turn(self, straight: bool | None, dt: float) -> None:
    if straight is False:
      self._turn_t += dt
    else:
      self._turn_t = 0.0
      self.turning = False
    if self._turn_t >= TURN_HOLD_S:
      self.turning = True

  def update(self, curvature: float, v_ego: float, a_ego: float, standstill: bool, lat_active: bool,
             blinker: bool = False, steering_pressed: bool = False, dt: float = DT_CTRL,
             path_x=None, path_y=None) -> float:
    self._check += 1
    if self._check >= PARAM_CHECK_FRAMES:
      self._check = 0
      self.enabled = stop_straight_enabled(self.param_path)

    k_in = float(curvature)
    if not self.enabled:
      self.holding = False
      self.releasing = False
      self.turning = False
      self.out = k_in
      return k_in

    v_kph = float(v_ego) / KPH
    self._update_hold(v_kph, float(a_ego), bool(standstill))
    straight = path_is_straight(path_x, path_y)
    self._update_turn(straight, dt)

    if not lat_active:
      if not self.holding:
        self.out = k_in
      return self.out

    # The path decides. Model curvature is ignored while the path itself is
    # still straight, because that curvature is the stop yank.
    follow = blinker or steering_pressed or self.turning
    if self.holding and not follow:
      k = _slew(self.out, 0.0, STRAIGHT_RATE, dt)
    elif self.holding and follow:
      k = _slew(self.out, k_in, TURN_RATE, dt)
    elif self.releasing:
      k = _slew(self.out, k_in, TURN_RATE, dt)
      if abs(k - k_in) < 0.0005:
        self.releasing = False
        k = k_in
    else:
      k = k_in

    self.out = k
    return k
