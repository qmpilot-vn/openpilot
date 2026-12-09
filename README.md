# VinFast Safety Gate

Hai máy tính cùng đưa ý định lái vào một panda gate. Gate là firmware STM32H7 đứng giữa hai nguồn và CAN xe. Chỉ gate được phát frame điều khiển VinFast ra chassis. SOC1 là nguồn chính. SOC2 là comma 3X, nguồn dự phòng, phải phát frame liên tục để gate chuyển quyền trong khoảng 300 ms sau khi SOC1 đỏ.

Nhánh này là phần SOC2, nằm trong cây sunnypilot. Firmware và tool bench nằm ở repo `gate-panda`.

## Lấy code

| Phần | Ở đâu | Commit đang dùng |
| --- | --- | --- |
| SOC2 trên C3X | https://github.com/ronnguyen185/qmpilot/tree/soc2gate và https://github.com/ronnguyen185/sunnypilot/tree/soc2gate | `4e264cd` full soc2gate, trên `release-tizi` `04a4124` |
| Firmware + bench | https://gitlab.phenikaax.com/vehicle-team/gate-panda.git nhánh `dev-soc2` | GitLab đang ở `8601ec5`. Commit `7a62804` (decode `CAR_STATE` `0x501`) đang nằm trên C3X `/data/gate-panda` và trong `gate-panda.bundle` của gói bàn giao |

```bash
git clone -b soc2gate git@github.com:ronnguyen185/qmpilot.git openpilot
git clone gate-panda.bundle gate-panda
cd gate-panda && git checkout dev-soc2
```

Trên C3X `10.42.0.116` (user `comma`):

- `/data/openpilot` là nhánh `soc2gate` tại `4e264cd`
- `/data/gate-panda` là nhánh `dev-soc2` tại `7a62804`
- `comma.service` đang khởi động `/data/starpilot`, không phải cây này. Muốn chạy gate thì trỏ service hoặc `launch_openpilot.sh` vào `/data/openpilot`

Hai commit SOC2 trên `04a4124`:

1. `103a71e` Add COMMA_GATE / soc2Gate SOC2 secondary client stack.
2. `4e264cd` full soc2gate. Thêm `car_state.py`, nút engage, và script kiểm tra.

## Sơ đồ

Bus trên firmware gate cố định trong `gate-panda/board/custom/main.c`:

| Bus gate | Vai trò | Nối với |
| --- | --- | --- |
| 0 | Chassis VinFast | Dây xe |
| 1 | SOC2, nguồn phụ | Panda trong C3X |
| 2 | SOC1, nguồn chính | CANable / SocketCAN `can0` |

```text
SOC1 ──► gate bus 2 ─┐
                     │  gate-panda H7
C3X  ──► gate bus 1 ─┤  chọn nguồn, kẹp an toàn, phát OEM
                     │
xe   ◄── gate bus 0 ─┘
```

Trên C3X, bus panda khác bus gate:

| Bus C3X | Việc của nó khi bật gate |
| --- | --- |
| 0 | Chassis vào `card` → `carState`. Bench thường dùng chính bus này để nói với gate bus 1, khi đó `GateSOC2Bus=0` |
| 1 | Radar CAN-FD, không thuộc đường gate |
| 2 | Mặc định của `GateSOC2Bus`. Dây production: C3X bus 2 ↔ gate bus 1. Parser camera trên bus này không dùng khi đang ở mode gate |

Luồng lúc chạy trên xe:

```text
C3X bus 0 → card → carState → controlsd → carControl
                                              │
                                              ▼
                                            soc2d 100 Hz
                                              │  0x400, 0x410, 0x411
                                              ▼
                         C3X GateSOC2Bus → gate bus 1 → gate bus 0 → xe
```

`card` vẫn đọc chassis. Safety `soc2Gate` chặn frame điều khiển OEM do C3X phát. Lực lái và gia tốc ra xe đi qua transcoder trong firmware gate (`0x37A`, `0x32D`, `0x131`, `0x132`).

## Protocol v2

CAN-FD, ID 11 bit, little-endian, 500 kbit/s / 2 Mbit/s. CRC là CRC-16/CCITT-FALSE (`poly 0x1021`, `init 0xFFFF`). Byte layout đầy đủ nằm ở `gate-panda/gate-soc2/docs/PROTOCOL_SPECS.md`.

SOC gửi vào gate:

| Frame | ID | Dài | Tốc độ | Nội dung |
| --- | --- | --- | --- | --- |
| `SOURCE_HEALTH` | `0x400` | 4 | 50 Hz | `health_counter`, `source_available` |
| `CMD_LAT` | `0x410` | 12 | 100 Hz | type + unit + int32 góc, 0.001 °/LSB |
| `CMD_LON` | `0x411` | 12 | 100 Hz | type + unit + int32 gia tốc, 0.001 m/s²/LSB |

`CMD_LAT` và `CMD_LON` dùng chung `control_cycle_counter` và phải tới trong 15 ms. CRC của CMD phủ byte `[0..9]`.

Gate gửi lại cho cả hai SOC:

| Frame | ID | Dài | Tốc độ | Nội dung |
| --- | --- | --- | --- | --- |
| `GATE_STATUS` | `0x500` | 16 | 50 Hz | state, health SOC1/SOC2, cờ an toàn |
| `CAR_STATE` | `0x501` | 16 | 50 Hz | tốc độ, góc lái, thắng, mô-men. SOC chỉ nhận, không phát |

Timeout: `SOURCE_HEALTH` ≥ 120 ms thì nguồn đó RED. `CMD_LAT` hoặc `CMD_LON` ≥ 60 ms thì RED.

`CAR_STATE` `0x501`, CRC phủ byte `[0..13]`:

| Offset | Kiểu | Ý nghĩa |
| --- | --- | --- |
| 0 | int32 LE | `v_ego` m/s, scale 0.001 |
| 4 | int32 LE | góc lái độ, scale 0.001 |
| 8 | uint8 | đứng yên |
| 9 | uint8 | thắng: pedal > 0.5% hoặc ESC braking |
| 10 | uint8 | ABS |
| 11 | uint8 | ESC |
| 12 | int16 LE | mô-men lái Nm, scale 0.01 |
| 14 | uint16 LE | CRC |

Trên brand `gate`, cạnh lên của `brake_pressed` thành `pedalPressed` và hủy engage.

Map từ `carControl` trong `soc2d`:

| Field gate | Nguồn | Ghi chú |
| --- | --- | --- |
| góc | `actuators.steeringAngleDeg` | `round(deg / 0.001)` |
| gia tốc | `actuators.accel` | `round(m/s² / 0.001)` |
| lat active | `enabled && latActive` | hoãn `GateLatDelayS` giây, trong lúc đó LAT inactive để EPS nhận preamble trung tính `0x37A` |
| lon active | `enabled && longActive` | bật ngay |
| `source_available` | `health.py` | `carControl` tươi < 50 ms, `carState.canValid` tươi < 100 ms, và `controlsd`, `card`, `selfdrived`, `soc2d` đang chạy |

Bench (`GateSOC2BenchNoChassis=1`) không đọc `carControl`. `soc2d` phát mục tiêu cố định và `source_available=1`. Chế độ này chỉ để bàn, không lái xe.

## State machine của gate

Chạy 100 Hz trong `board/custom/main.c`.

| State | Nguồn đang lái | Vào state |
| --- | --- | --- |
| `PRIMARY_ACTIVE` | SOC1 | Mặc định khi SOC1 xanh |
| `SECONDARY_ACTIVE` | SOC2 | SOC1 RED, SOC2 GREEN, giữ 300 ms |
| `MRM_ACTIVE` | Nội bộ gate | Cả hai RED, hoặc có `mrm_request` |
| `ISOLATED` | Không ai | MRM xong |

LED trên panda comma 3X: xanh là SOC1, dương là SOC2, đỏ là MRM hoặc isolated.

SOC2 là hot standby. Gate chỉ dùng lệnh SOC2 sau khi SOC1 mất. Nếu SOC2 ngừng phát khi đang standby thì không kịp nhận xe.

## File nào làm việc gì

Trong nhánh `soc2gate`:

| File | Việc |
| --- | --- |
| `selfdrive/gate/soc2d.py` | Daemon 100 Hz. `carControl` hoặc mục tiêu bench → frame gate → `sendcan` |
| `selfdrive/gate/emitter_loop.py` | Nhịp 50/100 Hz, counter, hoãn LAT |
| `selfdrive/gate/gate_encode.py` | Dựng `0x400` / `0x410` / `0x411`. Cùng byte với encoder C của SOC1 |
| `selfdrive/gate/gate_crc.py` | CRC-16/CCITT-FALSE |
| `selfdrive/gate/health.py` | `source_available` |
| `selfdrive/gate/gate_params.py` | Đọc `GateSOC2*`. Key mới ghi ở `/data/gate_bench/`, vì ghi thẳng `/data/params/d/` bị Params xóa |
| `selfdrive/gate/gate_status.py` | Giải `GATE_STATUS` `0x500` |
| `selfdrive/gate/car_state.py` | Giải `CAR_STATE` `0x501` |
| `selfdrive/gate/enable_bench_soc2.sh` | Bật bench: COMMA_GATE, bus 0, lat 150°, lon 0, delay 3 s, không cần chassis |
| `selfdrive/gate/verify_soc2d.py` | Kiểm tra tốc độ TX và `GATE_STATUS` khi stack đang chạy |
| `selfdrive/gate/test_soc2_cmd.py` | So payload với `soc2_cmd.sh`, có chế độ `--observe` và `--tx` |
| `opendbc_repo/opendbc/car/gate/` | Brand `gate` / platform `COMMA_GATE`. Không parse DBC VinFast |
| `opendbc_repo/opendbc/safety/modes/soc2_gate.h` | Safety `soc2Gate` `@36`. Whitelist ID gate, chặn OEM TX |
| `system/manager/process_config.py` | `soc2d` chạy khi onroad, `GateSOC2Enabled`, và `CP.brand == "gate"` hoặc bundle `COMMA_GATE` |
| `common/params_keys.h` | Khai báo `GateSOC2Enabled`, `GateSOC2Bus`, `GateLatDelayS`, `GateSOC2BenchNoChassis`, `GateSOC2BenchLat`, `GateSOC2BenchLon` |

Trong `gate-panda`:

| File | Việc |
| --- | --- |
| `board/custom/main.c` | State machine, map bus, tick 100 Hz |
| `board/custom/protocol.h` | Parser v2, dựng `GATE_STATUS` và `CAR_STATE` |
| `board/custom/transcoder.h` | Lệnh gate → frame VinFast |
| `board/custom/health_monitor.h` | GREEN / YELLOW / RED từng nguồn |
| `board/custom/safety_envelope.h` | Kẹp góc, gia tốc, jerk |
| `board/custom/mrm.h` | Minimal-risk maneuver |
| `gate-soc2/soc2/` | Bench Python: emit, verify, decode `0x501` |
| `gate-soc2/docs/PROTOCOL_SPECS.md` | Spec byte |
| `gate-soc2/docs/CAR_STATE.md` | Spec `0x501` |
| `gate-soc2/docs/C3X_SOC2.md` | Cách tích hợp C3X |
| `build.sh`, `flash_gate.sh`, `check_gate_running.sh` | Build và nạp `panda_custom_canfd.bin.signed` |

Ảnh firmware gate là `board/obj/panda_custom_canfd.bin.signed`. `python3 board/flash.py` nạp firmware panda stock, không phải gate.

## Bật trên C3X

Bench, không cần chassis trên C3X. Script ghi param vào `/data/gate_bench/` và đặt `CarPlatformBundle` = `COMMA_GATE`.

```bash
cd /data/openpilot
./selfdrive/gate/enable_bench_soc2.sh
# đổi mục tiêu: ./selfdrive/gate/enable_bench_soc2.sh GateSOC2BenchLat=90 GateLatDelayS=2
```

Rồi tắt stack đang chiếm panda và chạy cây này:

```bash
sudo systemctl stop comma
cd /data/openpilot && ./launch_openpilot.sh
```

Kỳ vọng: `deviceState.started=1`, process `soc2d` sống, log có `bench_no_chassis=True`.

Param:

| Param | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `GateSOC2Enabled` | 0 | 1 thì chạy `soc2d` và safety `soc2Gate` |
| `GateSOC2Bus` | 2 | Bus panda C3X dùng để phát. Bench đã kiểm là 0 |
| `GateLatDelayS` | 0 | Giây hoãn LAT sau engage. 0 nghĩa là dùng `steerActuatorDelay` |
| `GateSOC2BenchNoChassis` | 0 | 1 thì phát mục tiêu cố định, không cần `carState` |
| `GateSOC2BenchLat` / `GateSOC2BenchLon` | 150 / 0 | Độ và m/s² của mục tiêu bench |
| `GateForceIgnition` | | Cho phép UI bench khi không có dây ignition |

Trên xe thật: `GateSOC2Bus=2`, `GateSOC2BenchNoChassis=0`, chassis có trên C3X bus 0, fingerprint `COMMA_GATE`. Không có `carState` tươi thì `source_available` về 0 và gate không tin SOC2.

## Kiểm tra

Không cần phần cứng:

```bash
cd /data/openpilot && pytest selfdrive/gate/tests/
cd /data/gate-panda/gate-soc2/soc2 && ./run_offline_tests.sh
```

Safety, sau khi đã build `libsafety.so`:

```bash
cd /data/openpilot/opendbc_repo/opendbc/safety/tests
scons -j$(nproc) -D
pytest test_soc2_gate.py
```

Firmware, panda cắm USB:

```bash
cd /data/gate-panda
./build.sh
./flash_gate.sh --build
./check_gate_running.sh --no-can          # bootstub=False, up_to_date=True
./check_gate_running.sh --listen 5        # 0x500 khoảng 50 Hz
```

Bench khi openpilot đã dừng. C3X phát, máy USB của gate nghe bus 1:

```bash
# C3X
cd /data/gate-panda/gate-soc2
export C3X_SOC2_BUS=0
./soc2_cmd.sh --lat 150 --lon 0 --lat-delay-s 3 --listen

# máy giữ USB gate
./wake_bus1.sh --reset --listen
```

Khi không có SOC1, `GATE_STATUS` nên là `SECONDARY_ACTIVE` và `sec_health=GREEN`.

Stack openpilot đang chạy:

```bash
python3 /data/openpilot/selfdrive/gate/verify_soc2d.py --bus 0
python3 /data/openpilot/selfdrive/gate/test_soc2_cmd.py \
  --observe --bus 0 --lat 150 --lon 0 --lat-delay-s 3 --seconds 10 --listen --require
```

| Thấy | Nhìn chỗ này |
| --- | --- |
| `sec_health=RED` | `GateSOC2Bus` có trùng dây không. Trên gate chạy `./wake_bus1.sh --reset`. Bus 1 bị BUS_OFF thì bật stream C3X trước rồi reset gate |
| `source_available=0` | `card`, `controlsd`, `selfdrived`, `soc2d` có sống không. `carState` có tươi không. Bench thì `GateSOC2BenchNoChassis=1` |
| Không có process `soc2d` | `GateSOC2Enabled=1` và brand/bundle là `gate` / `COMMA_GATE`. Param nằm ở `/data/gate_bench/` |
| C3X vẫn phát OEM | `CarParams` cũ. Khởi động lại sau khi đổi param và xác nhận safety `soc2Gate` |
| Engage mà EPS không vào | LAT còn trong `GateLatDelayS`. LON phải active trong khoảng hoãn đó |
| USB báo busy | Một client USB tại một thời điểm |

Vector bench đã biết của `0x37A`: steer 150°, AOLAct, alive 0 → `77 00 00 04 98 A4 64 00`.

## Việc còn trên máy

- `7a62804` chưa có trên GitLab `origin/dev-soc2`. Nhánh `main` của gate-panda cũng hơn origin 1 commit (`0f11812`, thêm thư mục `gate-soc2`).
- C3X không có SSH key GitHub. Đẩy nhánh từ laptop.
- Working tree `/data/openpilot` có staged bản backup `_backup_model_stack_20260817` và hai file lẻ. Các file đó không thuộc commit `4e264cd`.
- Panda nội bộ đang nạp firmware StarPilot H7 đã sửa interrupt-rate, không phải `panda_custom_canfd`. Muốn xe đi qua gate thì nạp ảnh gate và dừng `/data/starpilot`.

## Đọc tiếp

| Muốn | File |
| --- | --- |
| Các bước trên C3X, dài hơn | `selfdrive/gate/README.md` |
| Sơ đồ chung hai repo | `selfdrive/gate/ARCHITECTURE.md` |
| Byte protocol | `gate-panda/gate-soc2/docs/PROTOCOL_SPECS.md` |
| `0x501` | `gate-panda/gate-soc2/docs/CAR_STATE.md` |
| Vì sao SOC2 giống SOC1 trên dây | `gate-panda/gate-soc2/docs/SOC1_TO_GATE.md` và `gate-soc2/docs/C3X_SOC2.md` |
| Build, flash, relay bench | `gate-panda/README.md` và `gate-panda/SAFETY_GATE.md` |

## License

Cây openpilot/sunnypilot phát hành theo MIT. Xem `LICENSE`. Phần bắt nguồn từ openpilot của comma.ai giữ disclaimer gốc: đây là phần mềm nghiên cứu, người chạy tự chịu trách nhiệm pháp lý địa phương, không có bảo hành.
