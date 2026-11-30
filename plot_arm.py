"""
plot_arm.py - graph a recorded arm demonstration.

Usage:
  python plot_arm.py                      (plots your newest recording)
  python plot_arm.py arm_demo_XXXX.csv    (plots a specific file)

Top: your arm angles. Middle: wrist position and pinch. Bottom: servo angles sent to the arm.
Also prints each feature's min and max, useful for tuning CONTROLS.
"""

import csv
import glob
import os
import sys

import matplotlib.pyplot as plt

FEATURES = ["base", "lift", "bend", "pinch", "open"]
NUM_SERVOS = 5


def latest_csv():
    files = glob.glob("arm_demo_*.csv")
    if not files:
        sys.exit("No arm_demo_*.csv files found. Record one with arm_teleop.py first.")
    return max(files, key=os.path.getmtime)


def main():
    # Look for recordings in the project folder, no matter where this was run from.
    os.chdir(os.path.dirname(os.path.abspath(__file__)))

    path = sys.argv[1] if len(sys.argv) > 1 else latest_csv()

    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        sys.exit(f"{path} has no data rows.")

    t = [float(r["time_s"]) for r in rows]

    print(f"File: {path}   Rows: {len(rows)}   Duration: {t[-1]:.1f}s")
    def num(v):
        return float("nan") if v == "--" else float(v)  # "--" = not visible in that frame

    features = [k for k in FEATURES if k in rows[0]]  # older recordings may not have "open"
    for k in features:
        vals = [num(r[k]) for r in rows if r[k] != "--"]
        if vals:
            print(f"  {k:<6} min {min(vals):.3f}   max {max(vals):.3f}")

    fig, (top, mid, bottom) = plt.subplots(3, 1, figsize=(10, 8), sharex=True)
    for k in ("lift", "bend"):
        top.plot(t, [num(r[k]) for r in rows], label=k)
    top.set_ylabel("Arm angle (deg)")
    top.legend(loc="upper right")
    top.grid(True, alpha=0.3)

    for k in ("base", "pinch", "open"):
        if k in features:
            mid.plot(t, [num(r[k]) for r in rows], label=k)
    mid.set_ylabel("Wrist position / hand")
    mid.legend(loc="upper right")
    mid.grid(True, alpha=0.3)

    for i in range(NUM_SERVOS):
        bottom.plot(t, [int(r[f"servo{i}"]) for r in rows], label=f"servo{i}")
    bottom.set_ylabel("Servo angle (deg)")
    bottom.set_xlabel("Time (s)")
    bottom.legend(loc="upper right")
    bottom.grid(True, alpha=0.3)

    fig.suptitle(f"Arm demonstration: {path}")
    fig.tight_layout()

    out = path.replace(".csv", ".png")
    fig.savefig(out)
    print(f"Saved plot to {out}")
    plt.show()


if __name__ == "__main__":
    main()
