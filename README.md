# Arm Teleop: Control a Robot Arm with Your Own Arm

A webcam tracks my arm and hand, and a Hiwonder miniArm copies the motion in real time. Every session can be recorded as a timestamped dataset and replayed on the robot with the camera off.

**Demo video:** https://youtube.com/shorts/yIga6fE6YiU

![Recorded demonstration]<img width="1000" height="800" alt="arm_teleop_plot" src="https://github.com/user-attachments/assets/b7583cd6-0831-40fa-bf38-fea7fc5cf80c" />


## What it does

| Your movement | Robot joint |
|---|---|
| Move your hand left / right | Base rotates |
| Raise / lower your upper arm | Shoulder |
| Bend / straighten your elbow | Elbow |
| Open hand / make a fist | Claw (follows your hand, then locks into a firm grip) |

- **Live teleoperation** at about 30 updates per second
- **Recording**: each session is saved as a CSV with timestamps, the human arm measurements, and the commanded servo angles
- **Replay**: the arm repeats a recorded demonstration on its own
- **Plotting**: graphs of the human motion against the robot's commands

## How it works

```
Webcam -> MediaPipe -> joint angles -> mapping -> smoothing -> serial (USB) -> Arduino -> servos
```

1. **Perception.** Two MediaPipe models run on each frame. The pose model finds my shoulder, elbow, and wrist. The hand model finds my thumb and index fingertips. Points with low visibility are ignored, so the arm holds still instead of following a bad guess.
2. **Geometry.** Landmarks become features with vector math:
   - *lift*: angle between the upper arm and straight down
   - *bend*: elbow angle between the upper arm and forearm
   - *base*: horizontal wrist position on screen
   - *open*: average distance of all five fingertips from the palm center, divided by hand size. Averaging five fingers means one badly placed landmark barely changes the result, and dividing by hand size means moving closer to or farther from the camera doesn't change it either. (A thumb-to-index *pinch* mode is also available.)
3. **Mapping.** Each feature is linearly mapped from my calibrated range onto the robot joint's safe range, then clamped so the robot can never be sent past its limits.
4. **Smoothing.** Exponential smoothing removes tracking jitter. A lower setting is smoother but adds lag.
5. **Gripper control.** The claw follows my hand proportionally. Closing my hand into a fist snaps it into a locked grip, and it only releases once my hand clearly opens. The gap between those two thresholds (hysteresis) stops tracking wobble from dropping objects.
6. **Serial protocol.** Python sends five comma-separated angles and a newline 30 times per second, like `40,30,140,110,90`. A value of `-1` leaves that servo where it is.
7. **Firmware.** The Arduino parses each command, enforces per-joint angle limits, and eases every servo toward its target. It starts the servos one at a time to avoid current spikes.

## Hardware

- Hiwonder miniArm (5 servos) on an Arduino Uno with the UNO 6CH knob shield, battery powered
- Laptop webcam

| Servo | Pin | Joint | Calibrated range |
|---|---|---|---|
| 0 | 7 | Claw | 0 (open) to 100 (closed) |
| 1 | 6 | Wrist | held at home |
| 2 | 5 | Elbow | 100 (straight) to 175 (bent) |
| 3 | 4 | Shoulder | 10 to 170 |
| 4 | 3 | Base | 5 to 175 |

## Engineering notes: problems I hit and fixed

- **Jitter, drooping, and random reboots.** I tested each link in the chain separately and traced the problem to the servos running on USB power with the battery off. I also staggered servo startup so all five don't draw current at the same moment.
- **Claw not responding.** Hiwonder's own code inverts the claw angle because the servo is mounted mirrored. My code didn't, so the claw was being driven outside its working range. After adding the inversion, I tested in small steps and found it closes at 100, not the 82 the documentation lists. That value is now a hard limit in the firmware.
- **Unknown wiring.** I wrote a small pin-tester sketch to confirm which pin drives which joint before trusting the documentation.
- **Commands not reaching the arm.** The Bluetooth module shares the Uno's serial pins with USB, so I removed it during development.
- **Objects slipping out of the claw.** I replaced pure proportional control with a proportional-then-locking grip that uses hysteresis.
- **Noisy grip signal.** A thumb-and-index pinch depends on just two landmarks, so one bad reading moved the claw. I switched to averaging all five fingertips, filtered the reading before the grip thresholds, and added a two-key calibration so the thresholds fit each person's hand instead of being hard-coded guesses.
- **Hand lost when making a fist.** A closed fist hides most fingers, so the hand tracker would drop it. Lowering the hand model's confidence thresholds keeps it tracked.

## Setup

```bash
# Python 3.9 to 3.12 (MediaPipe doesn't support newer versions yet)
python -m venv .venv
.venv\Scripts\activate          # Windows  (Mac/Linux: source .venv/bin/activate)
pip install mediapipe matplotlib pyserial

# Download the two MediaPipe models into this folder
curl -o hand_landmarker.task https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task
curl -o pose_landmarker_lite.task https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task
```

1. Upload `arm_serial/arm_serial.ino` to the Arduino. Turn the battery on.
2. Set `PORT` at the top of `arm_teleop.py` (for example `"COM4"`).
3. Run `python arm_teleop.py` and stand so your shoulder, elbow, and hand are in view.

**Keys:** `r` record, `s` stop and save, `h` send the arm home, `q` quit

**Claw calibration:** hold your hand wide open and press `o`, then make a tight fist and press `f`. The grip and release points are set from your own hand and saved for next time.

```bash
python replay_arm.py   # replay the newest recording on the arm
python plot_arm.py     # graph the newest recording
```

## What I'd add next

- **Depth sensing.** A webcam is 2D, so it can't tell reaching toward it from reaching away. A depth camera would fix that.
- **Inverse kinematics.** Control where the claw goes in space, instead of mapping each joint separately.
- **Wrist control** from the angle between my forearm and hand.
- **More sensors, synchronized by timestamp**, such as an IMU on my wrist.
- **Learning from demonstrations.** Replay repeats one recording exactly. Training a policy on many recordings would let the arm generalize to new situations.
