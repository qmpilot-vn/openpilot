"""carrot comma.sh caps policy4 at 1.69 GHz. Leaving power save restores 2.65 GHz."""
from unittest import mock

from openpilot.system.hardware.tici.hardware import Tici


def _tici():
  hw = Tici.__new__(Tici)
  hw.amplifier = None
  return hw


def test_capped_cluster_is_raised(tmp_path):
  freq = tmp_path / 'scaling_max_freq'
  freq.write_text('1689600\n')
  hw = _tici()
  with mock.patch('openpilot.system.hardware.tici.hardware.sudo_write') as write:
    with mock.patch.object(hw, '_restore_big_cluster_freq', wraps=hw._restore_big_cluster_freq):
      # Point the helper at the temp file by replacing the path it opens.
      real_open = open

      def fake_open(path, *args, **kwargs):
        if path == '/sys/devices/system/cpu/cpufreq/policy4/scaling_max_freq':
          return real_open(freq, *args, **kwargs)
        return real_open(path, *args, **kwargs)

      with mock.patch('builtins.open', fake_open):
        hw._restore_big_cluster_freq()
  write.assert_called_once_with('2649600', '/sys/devices/system/cpu/cpufreq/policy4/scaling_max_freq')


def test_cluster_already_at_the_stock_step_is_left_alone(tmp_path):
  freq = tmp_path / 'scaling_max_freq'
  freq.write_text('2649600\n')
  hw = _tici()
  real_open = open

  def fake_open(path, *args, **kwargs):
    if path == '/sys/devices/system/cpu/cpufreq/policy4/scaling_max_freq':
      return real_open(freq, *args, **kwargs)
    return real_open(path, *args, **kwargs)

  with mock.patch('builtins.open', fake_open), mock.patch('openpilot.system.hardware.tici.hardware.sudo_write') as write:
    hw._restore_big_cluster_freq()
  write.assert_not_called()
