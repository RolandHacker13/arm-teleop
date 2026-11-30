"""
replay_arm.py - replay a recorded demonstration on the miniArm, no camera needed.

Usage:
  python replay_arm.py                      (replays your newest recording)
  python replay_arm.py arm_demo_XXXX.csv    (replays a specific file)

The arm goes home, moves to the demo's starting pose, then repeats every
recorded command with the same timing as the original.
"""

import csv
import glob
import os
import sys
import time

from arm_teleop import HOME, NUM_SERVOS, open_arduino, send_angles


def latest_csv():
    files = glob.glob("arm_demo_*.csv")
    if not files:
        sys.exit("No arm_demo_*.csv files found. Record one with arm_teleop.py first.")
    return max(files, key=os.path.getmtime)


def main():
    # Look for recordings in the project folder, no matter where this was run from.
    os.chdir(os.path.dirname(os.path.abspath(__file__)))

    path = sys.argv[1] if len(sys.argv) > 1 else latest_csv()

    rows = []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            t = float(row["time_s"])
            angles = [int(row[f"servo{i}"]) for i in range(NUM_SERVOS)]
            rows.append((t, angles))

    if not rows:
        sys.exit(f"{path} has no data rows.")

    arduino = open_arduino()
    try:
        print("Moving home...")
        send_angles(arduino, HOME)
        time.sleep(1.5)

        print("Moving to start pose...")
        send_angles(arduino, rows[0][1])
        time.sleep(1.5)

        print(f"Replaying {path} ({len(rows)} rows, {rows[-1][0]:.1f}s)...")
        start = time.time()
        for t, angles in rows:
            wait = start + t - time.time()  # wait for this row's moment in the recording
            if wait > 0:
                time.sleep(wait)
            send_angles(arduino, angles)
    finally:
        arduino.close()

    print("Done.")


if __name__ == "__main__":
    main()
