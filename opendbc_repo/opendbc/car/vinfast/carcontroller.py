"""_NATIVE_SHIM — logic is loaded from carcontroller_impl*.so (same Python/ABI as build)."""
import importlib.machinery
import importlib.util
import sys
from pathlib import Path

_IMPL_STEM = "carcontroller_impl"
_dir = Path(__file__).resolve().parent
_so = next((p for suf in importlib.machinery.EXTENSION_SUFFIXES if (p := _dir / f"{_IMPL_STEM}{suf}").is_file()), None)
if _so is None:
  raise ImportError(
    "Missing native %s*.so — rebuild with opendbc_repo/scripts/package_vinfast_so.sh using Python %s"
    % (_IMPL_STEM, ".".join(map(str, sys.version_info[:3])))
  )
# Load under the extension's short name so PyInit_<stem> matches, then publish as this module.
_spec = importlib.util.spec_from_file_location(_IMPL_STEM, _so)
assert _spec and _spec.loader
_mod = importlib.util.module_from_spec(_spec)
sys.modules[_IMPL_STEM] = _mod
try:
  _spec.loader.exec_module(_mod)
finally:
  sys.modules.pop(_IMPL_STEM, None)
# Cython tags classes with __module__=_IMPL_STEM; car_helpers needs opendbc.car.<brand>.*
for _attr in dir(_mod):
  _obj = getattr(_mod, _attr)
  if getattr(_obj, "__module__", None) == _IMPL_STEM:
    try:
      _obj.__module__ = __name__
    except (AttributeError, TypeError):
      pass
_mod.__name__ = __name__
_mod.__package__ = __package__
_mod.__file__ = str(_so)
_mod.__loader__ = _spec.loader
_mod.__spec__ = _spec
sys.modules[__name__] = _mod

# The packed controller keeps reengage. This wrapper feeds the plan-driven
# torque boost for every VinFast before that controller runs.
from opendbc.car.vinfast import steer_torque as _steer_torque

_CarControllerImpl = _mod.CarController


class CarController:
  def __init__(self, *args, **kwargs):
    self._impl = _CarControllerImpl(*args, **kwargs)
    self._adaptive_torque = True

  def _update_adaptive_torque(self, CC, CC_SP, CS):
    try:
      out = getattr(CS, "out", CS)
      plan_accel, lane_change = _steer_torque.hint_from_params(getattr(CC_SP, "params", None))
      _steer_torque.ADAPTIVE_TORQUE.update(
        lat_active=bool(getattr(CC, "latActive", False)),
        cmd_deg=float(CC.actuators.steeringAngleDeg),
        actual_deg=float(out.steeringAngleDeg),
        plan_accel=plan_accel,
        lane_change=lane_change,
        steering_pressed=bool(out.steeringPressed),
      )
    except (TypeError, ValueError, AttributeError):
      _steer_torque.ADAPTIVE_TORQUE.boost = 0.0

  def update(self, CC, CC_SP, CS, now_nanos):
    if self._adaptive_torque:
      self._update_adaptive_torque(CC, CC_SP, CS)
    return self._impl.update(CC, CC_SP, CS, now_nanos)

  def __getattr__(self, name):
    return getattr(self._impl, name)


_mod.CarController = CarController
