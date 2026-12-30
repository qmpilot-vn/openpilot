"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import contextlib
import os
import time

from openpilot.system.hardware.hw import Paths
from openpilot.selfdrive.ui.ui_state import ui_state, ChestnutState
from openpilot.sunnypilot.models.fetcher import ModelFetcher
from openpilot.sunnypilot.models.helpers import get_active_bundle
from openpilot.sunnypilot.models.model_name import DEFAULT_BIG_MODEL, DEFAULT_MODEL

ACTIVE_BUNDLE_KEYS = {
  "qcom": "ModelManager_ActiveBundle",
  "chestnut": "ModelManager_ActiveBundleChestnut",
}

MODEL_SYNC_KEYS = ("ModelManager_LastSyncTime", "ModelManager_LastSyncTimeChestnut")
MODEL_SYNC_TIMEOUT = 20.0


def model_cache_size_mb() -> float:
  model_root = Paths.model_root()
  total = 0
  if os.path.isdir(model_root):
    for name in os.listdir(model_root):
      with contextlib.suppress(OSError):
        total += os.path.getsize(os.path.join(model_root, name))
  return total / (1024 ** 2)


def is_big_bundle(bundle) -> bool:
  return int(getattr(bundle, "index", 0) or 0) >= ModelFetcher.CHESTNUT_INDEX_OFFSET


def source_for_bundle(bundle) -> str:
  return "chestnut" if is_big_bundle(bundle) else "qcom"


def active_source() -> str:
  chestnut = bool(ui_state.chestnut_present)
  chestnut_active = ui_state.chestnut_active
  chestnut_loading = ui_state.chestnut_loading
  offroad = ui_state.is_offroad()
  state_valid = chestnut_active is not None or chestnut_loading is not None
  big_active = chestnut and (not state_valid or bool(chestnut_active) or bool(chestnut_loading) or offroad)
  return "chestnut" if big_active else "qcom"


def bundles_for_source(source: str):
  bundles = list(ui_state.sm["modelManagerSP"].availableBundles)
  want_big = source == "chestnut"
  return [bundle for bundle in bundles if is_big_bundle(bundle) == want_big]


def default_model(source: str) -> str:
  return DEFAULT_BIG_MODEL if source == "chestnut" else DEFAULT_MODEL


def default_model_name(source: str) -> str:
  return f"{default_model(source)} (Default)"


def get_selected_bundle(params=None, source: str = "qcom"):
  params = params or ui_state.params
  return get_active_bundle(params, chestnut=(source == "chestnut"))


def selected_name(source: str, short: bool = False) -> str:
  bundle = get_selected_bundle(ui_state.params, source)
  if bundle is None:
    return default_model_name(source)
  return bundle.internalName if short else bundle.displayName


def big_model_state() -> str | None:
  return {ChestnutState.UNCOMPILED: "failed",
          ChestnutState.FAILED: "failed",
          ChestnutState.LOADING: "loading"}.get(ui_state.chestnut_state)


def carrying_model() -> tuple[str | None, str | None, str | None]:
  source = active_source()
  if source == "chestnut":
    bundle = get_selected_bundle(ui_state.params, "chestnut")
    if bundle:
      return "chestnut", bundle.internalName, bundle.displayName
    name = default_model_name("chestnut")
    return "chestnut", name, name
  bundle = get_selected_bundle(ui_state.params, "qcom")
  if bundle:
    return "qcom", bundle.internalName, bundle.displayName
  name = default_model_name("qcom")
  return "qcom", name, name


def model_info() -> tuple[str, str, str]:
  """(active source, active model name, other model name) from the params slots."""
  source = active_source()
  other = "qcom" if source == "chestnut" else "chestnut"
  return source, selected_name(source), selected_name(other)


def refresh_model_list() -> None:
  for key in MODEL_SYNC_KEYS:
    ui_state.params.put(key, 0)


def refresh_in_progress(started_at: float | None) -> bool:
  if started_at is None or time.monotonic() - started_at > MODEL_SYNC_TIMEOUT:
    return False
  return not all(ui_state.params.get(key) for key in MODEL_SYNC_KEYS)


def resolve_bundle_by_ref(ref: str):
  for source in ("qcom", "chestnut"):
    for bundle in bundles_for_source(source):
      if bundle.ref == ref:
        return bundle, source
  return None
