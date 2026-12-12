"""OpenMV Cam H7 Plus (OV5640), OpenMV firmware 5.0.1. Edit on the camera."""

# AUTO listens to the STM32 on P5. For camera-only bench tests use S, P, N or C.
# CAPTURE adds one labeled training sample per run. Keep motors off when sampling.
MODE = "AUTO"
CAPTURE_LABEL = ""                 # One character from 0123456789ABCDE
SAMPLE_PATH = "samples.txt"        # On the boot volume alongside main.py
CAPTURE_DELAY_MS = 3500            # Time to position the single glyph in the ROI

# x, y, width, height in a 320 x 240 image. Include complete target glyph(s).
ROI = (16, 20, 288, 200)
HMIRROR = False
VFLIP = False
WARMUP_MS = 2000
# None locks the exposure reached during warm-up. To combat motion blur, set
# an exposure in microseconds and adjust lighting, then recalibrate thresholds.
EXPOSURE_US = None

# None uses recognizer.DEFAULT_THRESHOLDS. For site calibration replace None
# with four (Lmin,Lmax,Amin,Amax,Bmin,Bmax) tuples, in BLACK, RED, GREEN, BLUE order.
THRESHOLDS = None
SHOW_OVERLAY = True                # IDE preview: ROI, ink boxes, current reading
