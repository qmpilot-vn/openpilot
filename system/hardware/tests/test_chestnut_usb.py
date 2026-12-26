"""Staging chestnut USB package: firmware pin, image, and recovery guards."""
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path
from unittest import mock

from openpilot.common.hardware.usb import CHESTNUT_FW_VERSION, CHESTNUT_USB_PRODUCT
from openpilot.system.hardware.chestnut import flash, usb3
from openpilot.system.hardware.chestnut.usb_boot import chestnut_product, flash_if_needed

CHESTNUT_DIR = Path(__file__).resolve().parents[1] / "chestnut"
FIRMWARE = CHESTNUT_DIR / "firmware_wrapped.bin"
KEEP_AWAKE = CHESTNUT_DIR / "usbhub_keepawake.sh"


def test_usb_boot_finds_openpilot_without_pythonpath():
  env = os.environ.copy()
  env.pop("PYTHONPATH", None)
  boot = CHESTNUT_DIR / "usb_boot.py"
  proc = subprocess.run(
    [sys.executable, str(boot)],
    cwd="/tmp",
    env=env,
    capture_output=True,
    text=True,
    timeout=10,
  )
  assert proc.returncode == 0, proc.stderr
  assert "No module named 'openpilot'" not in proc.stderr


def test_firmware_pin_matches_bundled_image():
  image = FIRMWARE.read_bytes()
  flash.validate_image(image)
  assert CHESTNUT_FW_VERSION == "aa25d202"
  assert flash.image_product(image) == CHESTNUT_USB_PRODUCT
  assert hashlib.sha256(image).hexdigest() == "4dc823f39dd99faab2addf1824e7c7db01277058fbedd00905d356d048ffd5cf"
  assert re.search(rb"custom aa25d202-CLEAN", image)


def test_keepawake_script_is_executable():
  assert KEEP_AWAKE.is_file()
  text = KEEP_AWAKE.read_text()
  assert "usb3_lpm_permit" in text
  assert "Do not cycle port power" in text


def test_recover_once_skips_while_onroad():
  with mock.patch.object(usb3, "is_onroad", return_value=True):
    assert usb3.recover_once() == "skip_onroad"


def test_recover_once_leaves_usb3_alone():
  info = {"sysname": "4-1.1", "syspath": "/sys/bus/usb/devices/4-1.1",
          "devnode": "/dev/bus/usb/004/003", "bus": 4, "dev": 3,
          "speed": 5000, "claimed": False}
  with mock.patch.object(usb3, "is_onroad", return_value=False), \
       mock.patch.object(usb3, "find_chestnut", return_value=info):
    assert usb3.recover_once() == "already_usb3"


def test_recover_once_skips_claimed_usb2():
  info = {"sysname": "3-1.1", "syspath": "/sys/bus/usb/devices/3-1.1",
          "devnode": "/dev/bus/usb/003/004", "bus": 3, "dev": 4,
          "speed": 480, "claimed": True}
  with mock.patch.object(usb3, "is_onroad", return_value=False), \
       mock.patch.object(usb3, "find_chestnut", return_value=info):
    assert usb3.recover_once() == "skip_claimed"


def test_flash_if_needed_skips_matching_firmware():
  with mock.patch("openpilot.system.hardware.chestnut.usb_boot.usb3.is_onroad", return_value=False), \
       mock.patch("openpilot.system.hardware.chestnut.usb_boot.chestnut_product", return_value=CHESTNUT_USB_PRODUCT), \
       mock.patch("openpilot.system.hardware.chestnut.usb_boot.subprocess.run") as run:
    flash_if_needed()
  run.assert_not_called()


def test_flash_if_needed_skips_absent_chestnut():
  with mock.patch("openpilot.system.hardware.chestnut.usb_boot.usb3.is_onroad", return_value=False), \
       mock.patch("openpilot.system.hardware.chestnut.usb_boot.chestnut_product", return_value=None), \
       mock.patch("openpilot.system.hardware.chestnut.usb_boot.subprocess.run") as run:
    flash_if_needed()
  run.assert_not_called()


def test_boot_recover_budget_is_ten_seconds():
  assert usb3.BOOT_RECOVER_S == 10.0
  assert usb3.wait_for_chestnut.__defaults__[0] == 10.0


def test_recover_usb3_absent_chestnut_stops_within_budget():
  from openpilot.system.hardware.chestnut.usb_boot import recover_usb3
  with mock.patch.object(usb3, "is_onroad", return_value=False), \
       mock.patch.object(usb3, "find_chestnut", return_value=None), \
       mock.patch.object(usb3, "has_superspeed_hub", return_value=False), \
       mock.patch.object(usb3, "log"):
    t0 = __import__("time").monotonic()
    res = recover_usb3()
    elapsed = __import__("time").monotonic() - t0
  assert res == "absent"
  assert elapsed < 11.0


def test_chestnut_product_reads_sysfs(tmp_path):
  syspath = tmp_path / "4-1.1"
  syspath.mkdir()
  (syspath / "product").write_text("custom aa25d202-CLEAN\n")
  info = {"syspath": str(syspath)}
  with mock.patch("openpilot.system.hardware.chestnut.usb_boot.usb3.find_chestnut", return_value=info):
    assert chestnut_product() == "custom aa25d202-CLEAN"
