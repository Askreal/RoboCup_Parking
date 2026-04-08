# Omni Docking Controller

A ROS 2 node for autonomous docking of an omnidirectional robot using LiDAR-based station detection and a 4-phase PID controller.

---

## Overview

The controller guides the robot from any starting position into a docking station using a **sequential phased approach** — fixing heading first, then lateral alignment, then committing to a final blind dock. This avoids the instability of trying to correct all three axes simultaneously, especially as the LiDAR loses accuracy at close range.

**Best recorded docking time: 7.4 seconds**

---

## Requirements

| Dependency | Version |
|---|---|
| ROS 2 | Humble or later |
| Python | 3.8+ |
| `geometry_msgs` | Standard ROS 2 package |
| LiDAR perception node | Must publish `/station_vector` |

---

## ROS 2 Topics

| Topic | Type | Direction | Description |
|---|---|---|---|
| `/station_vector` | `geometry_msgs/Vector3` | **Subscribe** | Error signal from perception node |
| `/cmd_vel` | `geometry_msgs/TwistStamped` | **Publish** | Velocity commands to robot |

### `/station_vector` Message Convention

```
msg.x  →  distance to station along forward axis (metres)
msg.y  →  lateral offset from station centre (metres)
msg.z  →  yaw angle error (radians)
```

> Docking is triggered externally by publishing `true` to `/enable_docking` (std_msgs/Bool).

---

## How It Works — 4-Phase Docking

The robot moves through four sequential phases based on its distance from the station (`msg.x`):

```
Robot                                          Station
  │                                               │
  │◄──── Phase 1 ────►│◄─Ph2─►│◄── Phase 3 ──►│Ph4│
  │    X only          │Yaw    │  Yaw + Y       │ X │
  │    (full speed)    │only   │  (creep)       │bld│
  │                    │       │                │   │
 >50cm              40–50cm  15–40cm          <15cm  0
```

| Phase | Distance | Active Axes | X Speed | Purpose |
|---|---|---|---|---|
| **1** | > 50 cm | X only | Full | Drive straight toward station |
| **2** | 40 – 50 cm | Yaw only | Slow creep | Fix heading before approaching |
| **3** | 15 – 40 cm | Yaw + Y | Slow creep | Full lateral alignment |
| **Gate** | < 15 cm | Y + Yaw (hold X) | 0 | Verify alignment before committing |
| **4** | < 15 cm | X only (blind) | Crawl | Commit — drive straight in |

### Gate Check (Phase 3 → Phase 4)

Before committing to the blind dock, the controller verifies alignment stability:

- Y error must be `< gate_y` (15 mm) for **3 consecutive cycles**
- Yaw error must be `< gate_yaw` (0.15 rad) for **3 consecutive cycles**
- Once the gate commits (`gate_committed = True`), it **never re-opens** — preventing noise from interrupting the final approach

### Bailout Recovery

If the robot is inside the Phase 4 zone (`< 15 cm`) but becomes badly misaligned (Y > 5 cm or Yaw > 0.20 rad), it automatically **backs up to 20 cm** and re-attempts alignment from Phase 3.

```
Trapped close + misaligned → reverse to 20cm → re-align → re-attempt gate
```

---

## PID Controller

Three independent PID controllers run in parallel, one per axis. Per-axis outputs are selectively zeroed based on the current phase.

```
output = Kp × error  +  Ki × ∫error dt  +  Kd × d(error)/dt
```

### Tuned Gains (current best — 7.4s)

| Axis | Kp | Ki | Kd |
|---|---|---|---|
| X (forward) | 0.8 | 0.01 | 0.05 |
| Y (lateral) | 1.2 | 0.01 | 0.05 |
| Yaw | 1.0 | 0.02 | 0.10 |

### Anti-windup

Integral terms are clamped to `±0.3` to prevent wind-up during phase transitions and gate hold.

### Deadband

Small errors below the deadband are zeroed to prevent motor jitter:

| Parameter | Value |
|---|---|
| `deadband_xy` | 8 mm |
| `deadband_yaw` | 0.01 rad |

### Minimum Velocity Injection (Phase 4)

At very small X errors, PID output may fall below the motor deadzone. In Phase 4, a minimum velocity of `min_vel_x = 0.08 m/s` is injected to ensure the robot always moves during the final approach.

---

## Speed Settings

| Parameter | Default | Notes |
|---|---|---|
| `max_linear` | 0.5 m/s | Global linear speed cap |
| `max_angular` | 0.6 rad/s | Global angular speed cap |
| `x_speed_phase1` | 0.50 m/s | Full speed approach |
| `x_speed_phase2` | 0.20 m/s | Creep during Yaw correction |
| `x_speed_phase3` | 0.20 m/s | Creep during Y + Yaw correction |
| `x_speed_phase4` | 0.10 m/s | Crawl during blind dock |
| `min_vel_x` | 0.08 m/s | Motor deadzone threshold |

---

## Key Parameters Reference

```python
# Phase thresholds (metres from station)
phase_1_threshold = 0.50   # > 50 cm: X only
phase_2_threshold = 0.40   # 40–50 cm: Yaw only
phase_3_threshold = 0.15   # 15–40 cm: Yaw + Y
goal_x            = 0.05   # < 5 cm: docking complete

# Gate check (Phase 3 → Phase 4)
gate_y            = 0.015  # Y tolerance to pass gate (m)
gate_yaw          = 0.15   # Yaw tolerance to pass gate (rad)
gate_pass_required = 3     # consecutive passing cycles required

# Bailout recovery
bailout_y         = 0.05   # Y error that triggers backup (m)
bailout_yaw       = 0.20   # Yaw error that triggers backup (rad)
backup_target     = 0.20   # Back up until X reaches this distance (m)

# Watchdog
watchdog_timeout  = 0.5    # Stop if no /station_vector for this long (s)
```

---

## Running the Node

```bash
# Run the docking controller
ros2 run <your_package> omni_docking_controller

# Trigger docking (from another terminal)
ros2 topic pub --once /enable_docking std_msgs/msg/Bool "{data: true}"

# Monitor live errors and phase
ros2 topic echo /station_vector

# Visualise with PlotJuggler
ros2 run plotjuggler plotjuggler
# → Subscribe to /station_vector → plot x, y, z
```

---

## Tuning Guide

### If docking is too slow
- Increase `max_linear` (try 0.5 → 0.6)
- Increase `x_speed_phase1` first — Phase 1 covers the most distance
- Reduce `gate_pass_required` from 3 → 2

### If gate never commits
- Relax `gate_y` (e.g. 0.015 → 0.025)
- Relax `gate_yaw` (e.g. 0.15 → 0.20)
- Check `deadband_xy` — if too large, Y error is zeroed before PID can correct it

### If robot oscillates
- Reduce `kp_x` or `kp_y`
- Increase `kd_x` or `kd_y` (adds damping)
- Increase `deadband_xy` to filter noise

### If motor stalls on final approach
- Increase `min_vel_x` (try 0.08 → 0.10)
- This is the motor deadzone threshold — set it just above the stall point

### If bailout triggers too often
- Increase `bailout_y` and `bailout_yaw` thresholds
- Or improve Phase 3 alignment by increasing `kp_y`

---

## Watchdog

A timer runs every 100 ms checking when the last `/station_vector` message was received. If no message arrives within `watchdog_timeout = 0.5s` (e.g. the perception node crashes), the robot is immediately stopped.

---

## File Structure

```
omni_docking_controller.py   — Main controller node
docking_tuning_log.xlsx      — Tuning log spreadsheet (Speed / Robustness / Consistency sheets)
README.md                    — This file
```

---

## Known Limitations

- The controller assumes the robot **starts facing roughly toward the station**. If the initial Yaw error is very large (> 90°), Phase 1 will approach while misaligned. Add a pre-dock rotation check if needed.
- `dt = 0.05s` is hardcoded. If the perception node publishes at a different rate, the derivative term will be inaccurate. Consider computing `dt` dynamically from message timestamps.
- The bailout only backs up along X. If Y offset is structural (e.g. robot physically cannot slide), the robot may loop. Check mechanical constraints before deploying.
