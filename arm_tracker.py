"""
arm_tracker.py - track your arm (shoulder, elbow, wrist) and your pinch from the webcam.

Two MediaPipe models run on every frame:
  - Pose landmarker: 33 body points; we use shoulder, elbow, wrist of one arm
  - Hand landmarker: 21 hand points; we use thumb tip and index tip for the pinch

ArmTracker.process(frame) returns a dict of features (or None if no arm is visible):
  base   - wrist left/right position on screen, 0 (left edge) to 1 (right edge)
  lift   - how high your upper arm is raised: 0 = hanging down, 90 = straight out, 180 = straight up
  bend   - elbow angle: 180 = arm straight, smaller = more bent
  pinch  - thumb-index distance divided by hand size (None if your hand isn't visible)
  open   - average distance of all 5 fingertips from the palm center, divided by hand size
           (big = open hand, small = fist; None if your hand isn't visible)
"""

import math
import os
import time

import cv2
import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision

# Find the model files next to this script, no matter which folder you run it from.
HERE = os.path.dirname(os.path.abspath(__file__))
POSE_MODEL = os.path.join(HERE, "pose_landmarker_lite.task")
HAND_MODEL = os.path.join(HERE, "hand_landmarker.task")

# MediaPipe pose landmark numbers for (shoulder, elbow, wrist)
ARM_POINTS = {"right": (12, 14, 16), "left": (11, 13, 15)}

# Hand landmark numbers
H_WRIST, THUMB_TIP, INDEX_TIP, MIDDLE_KNUCKLE = 0, 4, 8, 9
FINGERTIPS = (4, 8, 12, 16, 20)      # thumb, index, middle, ring, pinky tips
PALM_POINTS = (0, 5, 9, 13, 17)      # wrist + the four knuckles; their average = palm center

MIN_VISIBILITY = 0.5  # ignore arm points MediaPipe isn't confident about


def dist(a, b):
    return math.hypot(a.x - b.x, a.y - b.y)


def angle_at(a, b, c):
    """Angle ABC in degrees (the angle at point b)."""
    v1 = (a.x - b.x, a.y - b.y)
    v2 = (c.x - b.x, c.y - b.y)
    n1 = math.hypot(*v1)
    n2 = math.hypot(*v2)
    if n1 == 0 or n2 == 0:
        return None
    cos = (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)
    return math.degrees(math.acos(max(-1.0, min(1.0, cos))))


def lift_angle(shoulder, elbow):
    """Angle between the upper arm and straight down. Image y grows downward."""
    vx = elbow.x - shoulder.x
    vy = elbow.y - shoulder.y
    n = math.hypot(vx, vy)
    if n == 0:
        return None
    cos = vy / n  # dot product with the "down" direction (0, 1)
    return math.degrees(math.acos(max(-1.0, min(1.0, cos))))


class ArmTracker:
    def __init__(self, arm="right"):
        self.arm = arm
        self.pose = vision.PoseLandmarker.create_from_options(vision.PoseLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=POSE_MODEL),
            running_mode=vision.RunningMode.VIDEO,
            num_poses=1,
        ))
        self.hands = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=HAND_MODEL),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=2,
            # Lower than the 0.5 defaults so a closed fist (fewer visible fingers)
            # doesn't make the hand drop out of tracking.
            min_hand_detection_confidence=0.3,
            min_hand_presence_confidence=0.3,
            min_tracking_confidence=0.3,
        ))
        self.start = time.time()
        self.last_ts = -1
        self.arm_pts = None   # last arm points, for drawing
        self.hand_pts = None  # last matched hand, for drawing

    def _timestamp(self):
        # VIDEO mode needs a timestamp in milliseconds that always goes up
        ts = int((time.time() - self.start) * 1000)
        if ts <= self.last_ts:
            ts = self.last_ts + 1
        self.last_ts = ts
        return ts

    def process(self, frame):
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)  # MediaPipe wants RGB, OpenCV gives BGR
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        ts = self._timestamp()

        pose_result = self.pose.detect_for_video(image, ts)
        hand_result = self.hands.detect_for_video(image, ts)

        self.arm_pts = None
        self.hand_pts = None
        if not pose_result.pose_landmarks:
            return None

        body = pose_result.pose_landmarks[0]
        s, e, w = (body[i] for i in ARM_POINTS[self.arm])
        if min(p.visibility for p in (s, e, w)) < MIN_VISIBILITY:
            return None
        self.arm_pts = (s, e, w)

        features = {
            "base": w.x,
            "lift": lift_angle(s, e),
            "bend": angle_at(s, e, w),
            "pinch": None,
            "open": None,
        }

        # Use whichever detected hand is closest to this arm's wrist
        if hand_result.hand_landmarks:
            hand = min(hand_result.hand_landmarks, key=lambda h: dist(h[H_WRIST], w))
            if dist(hand[H_WRIST], w) < 0.15:
                size = dist(hand[H_WRIST], hand[MIDDLE_KNUCKLE])
                if size > 0:
                    # pinch: thumb tip to index tip, divided by hand size
                    features["pinch"] = dist(hand[THUMB_TIP], hand[INDEX_TIP]) / size

                    # open: average distance of all 5 fingertips from the palm center,
                    # divided by hand size. Averaging 5 fingers means one bad landmark
                    # barely moves the result. Big = open hand, small = fist.
                    cx = sum(hand[i].x for i in PALM_POINTS) / len(PALM_POINTS)
                    cy = sum(hand[i].y for i in PALM_POINTS) / len(PALM_POINTS)
                    tips = [math.hypot(hand[i].x - cx, hand[i].y - cy) for i in FINGERTIPS]
                    features["open"] = (sum(tips) / len(tips)) / size

                    self.hand_pts = hand

        return features

    def draw(self, frame):
        h, w = frame.shape[:2]

        def px(p):
            return int(p.x * w), int(p.y * h)

        if self.arm_pts:
            s, e, wr = (px(p) for p in self.arm_pts)
            cv2.line(frame, s, e, (0, 255, 255), 4)   # upper arm
            cv2.line(frame, e, wr, (0, 200, 255), 4)  # forearm
            for p in (s, e, wr):
                cv2.circle(frame, p, 8, (0, 0, 255), -1)

        if self.hand_pts:
            cv2.line(frame, px(self.hand_pts[THUMB_TIP]), px(self.hand_pts[INDEX_TIP]), (255, 0, 0), 3)
            for i in FINGERTIPS:
                cv2.circle(frame, px(self.hand_pts[i]), 6, (255, 0, 0), -1)

    def close(self):
        self.pose.close()
        self.hands.close()
