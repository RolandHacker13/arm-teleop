"""
arm_teleop.py - move the Hiwonder miniArm with your arm, and record demonstrations.

  Your wrist left/right  -> base rotates
  Raise/lower upper arm  -> shoulder
  Bend/straighten elbow  -> elbow
  Open hand / make a fist -> claw

Keys:
  r = start recording   s = stop and save   h = send arm home   q = quit
  o = calibrate OPEN hand (hold your hand wide open, press o)
  f = calibrate FIST      (make a tight fist, press f)
  Calibration is saved to claw_calibration.json and loaded next time.

Recordings are saved as arm_demo_YYYYMMDD_HHMMSS.csv and can be replayed
with replay_arm.py.

Before running:
  1. Upload arm_serial.ino and close the Arduino Serial Monitor.
  2. Turn on the arm's battery (USB alone can't power the servos).
  3. Set the servo numbers in CONTROLS from your pin test.
  4. Stand back so your shoulder, elbow, and hand are all in view.
"""

import csv
import json
import os
import sys
import time

import cv2
import serial
from serial.tools import list_ports

from arm_tracker import ArmTracker

ARM = "right"        # which of YOUR arms to track; switch to "left" if the wrong one lights up
# Your Arduino's port. On Windows it was COM4; on a Mac, None = auto-detect
# (it looks like "/dev/cu.usbserial-1110"). Set it by hand if auto-detect fails.
PORT = "COM4" if sys.platform.startswith("win") else None
BAUD = 115200        # must match Serial.begin() in arm_serial.ino
SEND_HZ = 30         # commands sent per second
SMOOTHING = 0.15     # 0-1: how much of each new reading to use (lower = smoother, laggier)

NUM_SERVOS = 5
HOME = [40, 30, 140, 110, 90]  # claw, wrist, elbow, shoulder, base (must match arm_serial.ino)
FEATURES = ["base", "lift", "bend", "pinch", "open"]

# Each control links one arm feature to one servo.
#   servo: servo index 0-4 (0 = claw, 1 = wrist, 2 = elbow, 3 = shoulder, 4 = base)
#   inp:   your range for that feature (read live values on screen to tune)
#   out:   servo angles for the low and high ends of inp; swap them to flip direction
# Calibrated by testing each joint's safe range on this arm, with a few degrees of
# margin kept from the servo limits.
CONTROLS = [
    {"name": "base",     "servo": 4, "feature": "base",  "inp": (0.20, 0.80), "out": (175, 5)},
    {"name": "shoulder", "servo": 3, "feature": "lift",  "inp": (20, 160),    "out": (170, 10)},
    {"name": "elbow",    "servo": 2, "feature": "bend",  "inp": (35, 170),    "out": (100, 175)},
]

# Claw: follows your hand smoothly, then snaps to a firm grip and locks.
#   hand more closed than GRIP point     -> firm grip (fully closed) and LOCK
#   locked grip releases only past RELEASE point (hysteresis: wobble can't drop things)
#   otherwise the claw follows your hand proportionally (in-between positions)
#
# CLAW_FEATURE picks what drives the claw:
#   "open"  = whole hand: open hand vs fist (all 5 fingers averaged, steadier)
#   "pinch" = thumb + index only
#
# Thresholds come from YOUR hand: press o with your hand open and f with a fist.
# They're placed as fractions of the way from your fist value to your open value:
CLAW_FEATURE = "open"
CLAW = 0
CLAW_OPEN = 0             # servo angle, fully open
CLAW_CLOSED = 100         # servo angle, fingers touching (found by testing)
GRIP_AT = 0.30            # grip once the hand is less than 30% of the way open
RELEASE_AT = 0.55         # release once it's more than 55% open
FULL_OPEN_AT = 0.90       # claw fully open at 90% (so you don't have to strain)
HAND_FILTER = 0.5         # smooths the hand reading before the thresholds (lower = steadier)
CALIBRATION_FILE = "claw_calibration.json"
DEFAULT_CALIBRATION = {"open": {"fist": 0.6, "open": 1.6}, "pinch": {"fist": 0.15, "open": 1.0}}


def load_calibration():
    try:
        with open(CALIBRATION_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return json.loads(json.dumps(DEFAULT_CALIBRATION))  # a fresh copy of the defaults


def save_calibration(cal):
    with open(CALIBRATION_FILE, "w") as f:
        json.dump(cal, f, indent=2)


def claw_thresholds(cal):
    """Turn the calibrated fist/open values into grip, release, and full-open points."""
    fist = cal[CLAW_FEATURE]["fist"]
    opened = cal[CLAW_FEATURE]["open"]
    span = opened - fist
    return fist + GRIP_AT * span, fist + RELEASE_AT * span, fist + FULL_OPEN_AT * span


def find_port():
    """Find the Arduino's USB serial port (works on Mac and Windows)."""
    ports = list(list_ports.comports())
    keywords = ("arduino", "ch340", "usb serial", "usbserial", "usbmodem", "wch")
    matches = [p.device for p in ports
               if any(k in f"{p.description} {p.device}".lower() for k in keywords)]
    if matches:
        return matches[0]
    if ports:
        print("Couldn't tell which port is the Arduino. Found:",
              ", ".join(p.device for p in ports), "- set PORT at the top of this file.")
    sys.exit("No Arduino found. Plug it in, and close the Arduino Serial Monitor.")


def open_arduino():
    port = PORT or find_port()
    print(f"Connecting to {port}...")
    arduino = serial.Serial(port, BAUD, timeout=0)
    time.sleep(2)  # the Arduino resets when the port opens; give it time to boot
    return arduino


def send_angles(arduino, angles):
    line = ",".join(str(int(round(a))) for a in angles)
    arduino.write((line + "\n").encode())


def map_range(value, inp, out):
    """Map value from the inp range onto the out range, clamped to the ends."""
    lo, hi = inp
    t = (value - lo) / (hi - lo)
    t = max(0.0, min(1.0, t))
    return out[0] + t * (out[1] - out[0])


def fmt(v):
    return "--" if v is None else f"{v:.2f}"


def main():
    # Save recordings in the project folder, no matter where this was run from.
    os.chdir(os.path.dirname(os.path.abspath(__file__)))

    arduino = open_arduino()
    tracker = ArmTracker(ARM)
    cap = cv2.VideoCapture(0)

    angles = [float(a) for a in HOME]
    send_angles(arduino, angles)
    features = None
    last_send = 0.0
    gripping = False
    hand_filtered = None
    cal = load_calibration()
    grip_below, release_above, full_open = claw_thresholds(cal)

    recording = False
    csv_file = None
    writer = None
    filename = ""
    rows = 0
    rec_start = 0.0

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                print("Couldn't read from the camera.")
                break

            frame = cv2.flip(frame, 1)  # mirror so it feels natural
            features = tracker.process(frame)
            tracker.draw(frame)

            if features is not None:
                for c in CONTROLS:
                    value = features.get(c["feature"])
                    if value is None:
                        continue  # e.g. hand not visible: claw holds its position
                    goal = map_range(value, c["inp"], c["out"])
                    i = c["servo"]
                    angles[i] += SMOOTHING * (goal - angles[i])  # exponential smoothing

                # Claw: proportional until a tight grab, then a locked firm grip
                raw = features.get(CLAW_FEATURE)
                if raw is not None:  # hand not visible -> claw keeps doing what it was doing
                    # Filter the raw reading so one jumpy frame can't flip the grip
                    if hand_filtered is None:
                        hand_filtered = raw
                    hand_filtered += HAND_FILTER * (raw - hand_filtered)

                    if hand_filtered < grip_below:
                        gripping = True
                    elif hand_filtered > release_above:
                        gripping = False

                    if gripping:
                        angles[CLAW] = CLAW_CLOSED  # snap shut, no smoothing, for a firm hold
                    else:
                        goal = map_range(hand_filtered, (grip_below, full_open),
                                         (CLAW_CLOSED, CLAW_OPEN))
                        angles[CLAW] += SMOOTHING * (goal - angles[CLAW])

            now = time.time()
            if now - last_send >= 1.0 / SEND_HZ:
                send_angles(arduino, angles)
                last_send = now
                if recording and features is not None:
                    writer.writerow(
                        [f"{now - rec_start:.4f}"]
                        + [fmt(features.get(k)) for k in FEATURES]
                        + [int(round(a)) for a in angles]
                    )
                    rows += 1

            # On-screen readout
            if features is not None:
                info = "  ".join(f"{k}:{fmt(features.get(k))}" for k in FEATURES)
                cv2.putText(frame, info, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            else:
                cv2.putText(frame, "Arm not visible (arm holds position)", (10, 30),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
            servo_info = "  ".join(f"{c['name']}:{int(angles[c['servo']])}" for c in CONTROLS)
            servo_info += f"  claw:{int(angles[CLAW])}" + ("  GRIP" if gripping else "")
            cv2.putText(frame, servo_info, (10, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
            if recording:
                cv2.putText(frame, f"REC {now - rec_start:.1f}s  {rows} rows", (10, 90),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
            else:
                cv2.putText(frame, "r=record  s=stop  h=home  q=quit  o=open  f=fist", (10, 90),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            c = cal[CLAW_FEATURE]
            cv2.putText(frame,
                        f"hand:{fmt(hand_filtered)}  fist={c['fist']:.2f}  open={c['open']:.2f}  "
                        f"grip<{grip_below:.2f}  release>{release_above:.2f}",
                        (10, 120), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (200, 255, 200), 2)

            cv2.imshow("Arm Teleop", frame)
            key = cv2.waitKey(1) & 0xFF

            if key == ord("r") and not recording:
                filename = time.strftime("arm_demo_%Y%m%d_%H%M%S.csv")
                csv_file = open(filename, "w", newline="")
                writer = csv.writer(csv_file)
                writer.writerow(["time_s"] + FEATURES + [f"servo{i}" for i in range(NUM_SERVOS)])
                recording = True
                rec_start = now
                rows = 0
                print(f"Recording to {filename}...")
            elif key == ord("s") and recording:
                csv_file.close()
                recording = False
                print(f"Saved {rows} rows over {now - rec_start:.1f}s to {filename}")
            elif key == ord("h"):
                angles = [float(a) for a in HOME]
                send_angles(arduino, angles)
            elif key in (ord("o"), ord("f")):
                if hand_filtered is None:
                    print("Can't calibrate: no hand visible.")
                else:
                    which = "open" if key == ord("o") else "fist"
                    cal[CLAW_FEATURE][which] = hand_filtered
                    if cal[CLAW_FEATURE]["open"] - cal[CLAW_FEATURE]["fist"] < 0.1:
                        print("Open and fist values are too close. Redo both, with a wider open hand "
                              "and a tighter fist.")
                    else:
                        save_calibration(cal)
                        grip_below, release_above, full_open = claw_thresholds(cal)
                        print(f"Calibrated {which} = {hand_filtered:.2f}  ->  grip below {grip_below:.2f}, "
                              f"release above {release_above:.2f}")
            elif key == ord("q"):
                break
    finally:
        if recording:
            csv_file.close()
            print(f"Saved {rows} rows to {filename}")
        cap.release()
        cv2.destroyAllWindows()
        tracker.close()
        arduino.close()


if __name__ == "__main__":
    main()
