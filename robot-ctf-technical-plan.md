# Robot Capture the Flag: Technical Plan

Bachelor weekend robot hackathon, Fort Lauderdale. Working doc for prework and validation.

**Event shape:** arrive Thu night (unbox, draft teams), Fri build, Sat afternoon boat, Sun finals. Miami night TBD. Candidate dates: **Mar 11–14 2027** (lower conflict) or Mar 18–21 2027. About 12 guests, teams of 3.

**Design target:** every team has a robot driving itself to a point **by lunch Friday**, and the game is still **unsolved by Sunday**. Every technical choice below serves that goal.

---

## 1. System architecture

```
 ceiling / PVC camera ──USB──▶ arena server (laptop)
                                 │  fiducial detection + homography
                                 │  object detection
                                 ▼
                     UDP pose broadcast @ 30 Hz  ─────────────▶ team laptops
                                                                  │ strategy, control
                                                                  ▼
 ESP32 robot ◀────────────── UDP commands (wheel vel, servos) ────┘
     │ encoder PID, servo drive, 300 ms watchdog
     ▲
 referee laptop ── broadcast E-STOP
```

**Principles**
- **The robots are dumb.** All the intelligence runs on the laptops. The firmware is identical on every robot, gets flashed once, and stays put.
- **Global position comes for free.** The overhead camera and the fiducials replace odometry and SLAM.
- **One protocol everywhere.** The real arena, the practice fields and the simulator all speak the same UDP protocol, so team code can't tell them apart.
- **Fail safe.** If commands stop arriving, the robot stops. A broadcast e-stop overrides everything.

---

## 2. Robot hardware

### Per-robot kit (about $70–80)

| Part | Spec / pick | Notes |
|---|---|---|
| Controller | **Waveshare General Driver for Robots** (ESP32-WROOM-32, TB6612FNG, ~$28) | 7–13 V input, encoder motor ports (PH2.0), PWM servo header, USB-C flashing via CP2102 |
| Drive motors | 2× **Waveshare DCGM-N20-12V-EN-200RPM** | Encoder cable plugs straight into the board. 12 V matches the input range, so no PWM capping |
| Wheels | 2× ~43 mm rubber, 3 mm D-shaft | |
| Motor mounts | 2× N20 brackets | |
| Caster | 1× ball caster | Low profile. Must not lift the drive wheels |
| Servos | 2× **MG90S** (metal gear) | Optional for teams; always include them. SG90s strip the first time a gripper jams |
| Power | **Option A:** USB-C PD trigger at 12 V + 65 W power bank. **Option B:** 2S 18650 holder with protection board | A is safer for a fleet and buyable anywhere, but has to pass the idle-cutoff test (§3) |
| Chassis | Reference plate in coroplast or 1/8" ply, pre-drilled | Teams may throw it away. Must work for drive-when-flipped (§3, V5) |
| Fiducial hat | 36h11 tag, ~8 cm, laminated, matte | Mandated mount height and position. Possibly one on each face (§3, V7) |
| Misc | M2/M3 hardware, Velcro strap, zip ties | |

### Fleet sizing (open decision)
- **Baseline:** 1 bot per team + 2 spares, about 6 bots for 4 teams.
- **Coordination tier:** 2 bots per team enables the "two bots that talk" rung, about 10 bots.
- Decide once the prototype cost per bot and build time are known. The board and motors are the long-lead items, so order fleet quantity early if stock looks thin.

### Spares (fleet)
2 boards, 4 motors, 4 servos, 3 power sources, wheels, a caster, and a USB stick with the full software stack.

---

## 3. Validation plan (prototype bot + one camera)

Each test has a pass criterion. The first prototype should either pass these or change the design.

| # | Risk | Test | Pass criterion |
|---|---|---|---|
| V1 | **Brownout** (most likely failure) | Shove the bot into a wall at full command with both servos loaded and the gripper clamped. Repeat 20× | No ESP32 reset, no WiFi drop. If it fails: bulk cap on input, servo supply isolation, or a current-limited servo rail |
| V2 | **Thermal under ramming** | Run a 3-min match of continuous pushing against another bot or a weighted box. Measure board and motor temperature | TB6612 stays within spec (~1.2 A continuous/channel), no thermal shutdown, motors are warm but not hot |
| V3 | **Low-speed control** | Encoder PID at 5–10% speed; line up on an object to ±1 cm | Smooth creep, no stiction stutter. Tune PID gains and lock them into the firmware |
| V4 | **End-to-end latency** | Camera frame → detect → laptop → UDP → wheel motion. Measure with an LED toggle in frame or a high-speed phone video | < 100 ms typical, < 150 ms p95 on the travel router |
| V5 | **Flip survivability** | Flip the bot by hand and by ramming | Survives. Ideally drives inverted (wheels protrude past both faces). Decide the reference chassis geometry from this |
| V6 | **Power bank idle cutoff** (Option A only) | Idle 10 min with only the ESP32 drawing, then drive | Bank doesn't shut off. If it does, use a bank with an always-on mode or go to Option B |
| V7 | **Fiducial detection** | 8 cm tag at 2–2.5 m camera height, robot moving at the speed cap, garage/indoor lighting | > 95% frame detection rate at the speed cap. Check whether a flipped bot needs a second tag |
| V8 | **Object detection** | See §5. Rolling and tipping objects can't carry a tag reliably | Pick an approach that tracks every object class at > 90% |
| V9 | **WiFi capacity** | 6–10 ESP32s + 12 laptops on one router, all streaming | No packet loss spikes > 5%. Note: ESP32 is 2.4 GHz only, so put laptops on 5 GHz |
| V10 | **Battery life** | Continuous match-style driving | ≥ 45 min per charge, with swaps under 1 min |

---

## 4. Firmware (ESP32)

Written once, flashed to every board, never touched at the event unless a team opts in to forking it.

**Must have**
- Join the event SSID. Credentials provisioned over serial, not hardcoded.
- Static DHCP lease per bot. Bot ID = fiducial ID = last octet of IP.
- UDP command listener (§6), with encoder velocity PID on each wheel.
- Servo PWM on 2 channels.
- **Watchdog:** motors stop if there's no valid command for 300 ms.
- **E-stop:** a broadcast packet latches a stop until cleared.
- Telemetry at 10 Hz: battery voltage, encoder counts, command seq, uptime, reset reason.
- Speed cap set in firmware (protects tag detection and the furniture).

**Nice to have**
- OTA update, so you can reflash the fleet without USB.
- LED status: WiFi joined / receiving commands / e-stopped / low battery.
- An "embedded track" fork for teams who want onboard reflexes (bump detection, stall detection).

**Stack:** Arduino via PlatformIO, source shipped to teams.

---

## 5. Arena server

**Responsibilities**
1. Capture from a USB webcam (1080p, wide-FOV, 30 fps).
2. Detect fiducials (`pupil-apriltags` or the `apriltag` Python bindings, tag family 36h11).
3. Self-calibrate: 4 fixed corner tags give a floor homography every N frames. Bumping a stand is a non-event.
4. Publish robot poses `{id, x, y, θ, conf}` in arena metres.
5. Publish object detections (see below).
6. Score: per-zone object tally at the buzzer, match clock, team assignment.
7. Optionally publish raw frames (MJPEG/UDP) for teams who want to do their own vision.

**Object detection: open technical question (V8).** Fiducials work for robots and any flat object that can't roll. They fail on a tennis ball, a tipped can or a plush toy. Options:
- **(a) Color classes.** Each object type gets a distinct, saturated color (paint, tape, a dyed cover). HSV thresholding plus blob size gives class and position. Cheap and robust under controlled lighting. *Current favorite.*
- **(b) Tag only non-rolling objects.** Choose the object set to suit the tracker. That limits the fun.
- **(c) No object tracking from the server.** Teams do their own vision from the raw frames. That's an advanced tier, not a baseline: it breaks "playable by lunch."
- Likely answer: (a) as baseline, (c) available on top.

**Practice fields:** the same binary runs on any laptop with `--camera N`. Each practice field is a PVC stand plus a webcam plus 4 corner tags.

---

## 6. Protocol (draft)

All UDP, JSON for v1 (switch to msgpack only if V4 shows the encoding matters).

**Pose stream** (arena server → broadcast, 30 Hz)
```json
{"t": 12.533, "frame": 376, "match": {"state": "running", "clock": 142.1},
 "bots":    [{"id": 3, "x": 1.204, "y": 0.882, "theta": 1.571, "conf": 0.98}],
 "objects": [{"cls": "tennis", "x": 2.10, "y": 1.45, "pts": 1},
             {"cls": "golden", "x": 1.50, "y": 1.50, "pts": 5}],
 "zones":   [{"team": "A", "score": 4}]}
```

**Command** (team laptop → robot, ≥ 10 Hz, ideally 30)
```json
{"seq": 1042, "l": 0.25, "r": 0.18, "s1": 90, "s2": 45}
```
Wheel speeds are in m/s (the firmware converts them through the encoder PID). Servos are in degrees.

**Telemetry** (robot → sender, 10 Hz)
```json
{"id": 3, "seq": 1042, "vbat": 11.7, "encL": 5521, "encR": 5498, "estop": false}
```

**E-stop** (referee → broadcast)
```json
{"estop": true}    /    {"estop": false}
```

**Client SDK (Python):** `Arena.poses()`, `Bot(id).drive(l, r)`, `Bot(id).servo(i, deg)`, `Bot(id).go_to(x, y)` (reference P-controller), keyboard teleop script. Packaged with `uv`, tested on macOS and Linux.

---

## 7. Simulator (MuJoCo)

**Purpose:** practice fields on every laptop, plus testing the rules before the event. Physics accuracy is secondary. **Matching the real protocol exactly is the requirement.**

**Scope v1** (about a weekend)
- MJCF arena 3×3 m with zones and walls.
- Bot model: two hinge-joint wheels with velocity actuators, frictionless caster sphere, box chassis, fiducial site on top.
- Objects as free bodies: sphere (tennis), box (foam cube), cylinder (can, tips and rolls), damped box (plush), golden object.
- Three standard attachments as MJCF variants: **plow**, **two-finger servo gripper**, **scoop**.
- Python server: `mj_step` at 500 Hz, publishing the §6 pose stream at 30 Hz and accepting §6 commands. Same ports, same JSON.
- Viewer: MuJoCo passive viewer, top-down camera.

**Domain randomization** (so sim-tuned code survives reality)
- Floor friction ±30%, motor gain ±20%, latency 50–150 ms, pose noise ~1 cm / 2°, frame drops of 3–5%.
- Calibrate the centers of these ranges against V3/V4 measurements from the prototype.

**What it deliberately doesn't do:** custom gripper geometry. Building stays physical. The sim is for strategy and control.

**Rules tuning:** scripted bots (greedy nearest-object, zone guard, raider) play 100s of matches to set match length, object counts, point values and arena size before anyone shows up.

**Distribution:** hand it out **Thursday night at the house**, not weeks ahead. That keeps the "playable by lunch / unsolved by Sunday" balance and avoids it turning into homework or widening the experience gap.

---

## 8. Game rules (v0, to be tuned in sim)

- **Arena:** 3×3 m taped floor, a home zone in each corner, 3-min matches, 2–4 bots.
- **Scoring:** an object counts if it's fully inside your zone at the buzzer. Stealing from zones is legal.
- **Contact:** pushing, blocking, ramming and flipping are all legal. Shoebox size limit. Anything that leaves the arena is out for the match.
- **Objects (example lineup, subject to change):** tennis ball 1, foam cube 1, empty can 2, plush toy 3, golden object 5 (one per match, revealed at the whistle).
- **Capability ladder:** keyboard teleop → `go_to(x, y)` → autonomous fetch → avoid other bots → raid/defend → 2-bot coordination.

---

## 9. Venue and physical setup

- **Main arena:** 3×3 m, ceiling or PVC-gantry camera at about 2–2.5 m, even lighting with no hard sun patches (check the rental's windows).
- **Practice fields:** about 1.5×1.5 m per team, each with a PVC stand (1" PVC, sandbag or water-jug base, cantilever arm) and a webcam. Buy PVC locally if needed.
- **Floor:** needs a large, flat, hard floor. Tile is ideal. Confirm on the rental listing and get photos of the floor.
- **Network:** a dedicated GL.iNet travel router, 2.4 GHz SSID for the robots, 5 GHz for the laptops. Never use the house WiFi.
- **Build materials (per team kit):** coroplast sheet, hot glue gun, zip ties, rubber bands, duct tape, VHB, Velcro, M3 assortment, utility knife. Group hardware-store run for anything more.
- **Charging station:** labeled, on a hard surface, power strip.

---

## 10. Prework timeline (back-scheduled from Mar 11)

| When | Milestone | Gate |
|---|---|---|
| **Now – mid Dec** | Order prototype parts (1 bot + spares, 1 webcam, travel router). Order a second board and motor set to test variance | Parts in hand |
| **Dec** | Build prototype, firmware v0 (UDP drive + watchdog), arena server v0 (tag → pose) | **V1–V7** pass, or the design changes |
| **Late Dec – Jan** | Object detection approach (V8), protocol frozen, client SDK + baseline bots, latency/WiFi tests (V4, V9) | Protocol v1 frozen |
| **Jan** | MuJoCo sim v1 on the frozen protocol, randomization calibrated to prototype measurements, rules tuning via scripted matches | Same client code drives sim and real bot unchanged |
| **Early Feb** | **Order fleet**, decide fleet size, build reference chassis jig | Fleet parts in hand by mid-Feb |
| **Feb** | Build fleet, flash, provision, 1-hr burn-in per bot (V10), practice-field stands dry-fit | All bots pass burn-in |
| **Late Feb** | **Full dry run:** 2+ bots, arena + practice field, sim, 1–2 friends playing from the SDK docs alone | A newcomer reaches `go_to` in < 2 hrs from the docs |
| **Early Mar** | Pack checked luggage / ship to the rental, onboarding doc, invite email with flyer | Shipped |

The **dry run** is the real gate. The LeRobot lesson was that setup friction kills the first day, and the only way to catch that is watching someone who didn't build it try to use it.

---

## 11. Budget (rough)

| Item | Est. |
|---|---|
| Robots, 6–10 @ ~$75 | $450–750 |
| Spares | $150 |
| Webcams ×5 + tags/lamination | $175 |
| Travel router | $80 |
| PVC stands + arena tape | $100 |
| Build materials (per-team kits) | $200 |
| Shipping | $150 |
| **Total hardware** | **~$1.3–1.6k** |

House share is separate, ballpark ~$300/person.

---

## 12. Open decisions

1. **Fleet size:** 1 or 2 bots per team (§2).
2. **Power:** PD power bank vs 18650 (V6).
3. **Object tracking:** color classes vs tags vs team vision (V8).
4. **Fiducial on both faces** vs flipped = out (V5, V7).
5. **Contractor help:** pay someone for the arena server + SDK + sim if prework time gets tight.
6. **Dates:** Mar 11–14 vs Mar 18–21.
7. **Embedded track:** whether teams may reflash firmware (more creative, more ways to break a bot mid-event).

---

## Reference links
- Waveshare General Driver for Robots: https://www.waveshare.com/wiki/General_Driver_for_Robots
- Waveshare N20 12V 200RPM encoder motor: https://www.waveshare.com/wiki/DCGM-N20-12V-EN-200RPM
- MuJoCo docs: https://mujoco.readthedocs.io/
