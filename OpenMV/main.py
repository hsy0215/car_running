"""OpenMV H7 Plus camera application. Put these .py files on the boot volume."""

import time
import camera_config as cfg
from recognizer import Recognizer


TASK_MODE = {48: None, 52: "S", 53: "P", 54: "N", 55: "C"}  # ASCII 0,4..7
REQUEST_TIMEOUT_MS = 1500


def result_frame(mode, values):
    payload = ",".join((mode,) + tuple(values))
    checksum = 0
    for c in payload:
        checksum ^= ord(c)
    return ("!%s*%02X\n" % (payload, checksum)).encode()


class CameraLink:
    """Accept complete ?task LF heartbeats and send stable results for that task."""

    def __init__(self, uart, mode):
        if mode not in ("AUTO", "S", "P", "N", "C"):
            raise ValueError("MODE must be AUTO, S, P, N, C or CAPTURE")
        self.uart = uart
        self.automatic = mode == "AUTO"
        self.mode = None if self.automatic else mode
        self.generation = 0
        self.candidate = None
        self.last_request = None
        self.request = None

    def _select(self, mode):
        if self.mode != mode:
            self.mode = mode
            self.candidate = None
            self.generation += 1

    def poll(self, now):
        if not self.automatic:
            return
        if self.last_request is not None and time.ticks_diff(now, self.last_request) >= REQUEST_TIMEOUT_MS:
            self._select(None)
            self.last_request = None
            self.request = None
        waiting = self.uart.any()
        if not waiting:
            return
        for b in self.uart.read(waiting) or b"":
            if b == 63:  # '?' also resynchronizes an incomplete request.
                self.request = bytearray()
            elif self.request is not None:
                if b == 10:
                    req = self.request
                    if (len(req) == 1 or (len(req) == 2 and req[1] == 13)) and req[0] in TASK_MODE:
                        self._select(TASK_MODE[req[0]])
                        self.last_request = now
                    self.request = None
                elif len(self.request) == 2:
                    self.request = None
                else:
                    self.request.append(b)

    def submit(self, values):
        # Require agreement across distinct camera images. The STM32 separately
        # requires two matching packets before it commits to a maneuver.
        if values and self.mode and values == self.candidate:
            self.uart.write(result_frame(self.mode, values))
        self.candidate = values


def start_camera():
    import csi
    cam = csi.CSI()
    cam.reset()
    cam.pixformat(csi.RGB565)
    cam.framesize(csi.QVGA)
    cam.hmirror(cfg.HMIRROR)
    cam.vflip(cfg.VFLIP)
    if cfg.EXPOSURE_US is not None:
        cam.auto_exposure(False, exposure_us=cfg.EXPOSURE_US)
    cam.snapshot(time=cfg.WARMUP_MS)
    # On the stock OV5640 keep the exposure/gains reached under track lighting.
    cam.auto_gain(False)
    cam.auto_whitebal(False)
    cam.auto_exposure(False)
    return cam


def overlay(img, boxes, status):
    if cfg.SHOW_OVERLAY:
        img.draw_rectangle(cfg.ROI, color=(255, 192, 0))
        for x, y, w, h, ink in boxes:
            img.draw_rectangle((x, y, w, h), color=(0, 255, 255))
            img.draw_string((x, max(0, y - 11)), ink, color=(0, 255, 255))
        img.draw_string((1, 1), status, color=(255, 128, 0))


def capture_one(cam, engine):
    label = cfg.CAPTURE_LABEL
    if len(label) != 1 or label not in "0123456789ABCDE":
        raise ValueError("Set CAPTURE_LABEL to the single visible glyph first")
    print("Center only %s in the ROI. One sample will be written to %s." %
          (label, cfg.SAMPLE_PATH))
    started = time.ticks_ms()
    saved = False
    while True:
        img = cam.snapshot()
        status = "POSITION " + label
        if not saved and time.ticks_diff(time.ticks_ms(), started) >= cfg.CAPTURE_DELAY_MS:
            saved = engine.capture(img, label, cfg.ROI, cfg.THRESHOLDS)
            status = "NEED ONE GLYPH " + label
            if saved:
                print("Saved", label, "to", cfg.SAMPLE_PATH, "- stop before changing card")
        if saved:
            status = "SAVED " + label
        overlay(img, engine.boxes, status)


def run():
    from machine import UART
    x, y, w, h = cfg.ROI
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > 320 or y + h > 240:
        raise ValueError("ROI must fit the 320 x 240 image")
    engine = Recognizer(cfg.SAMPLE_PATH)
    cam = start_camera()
    if cfg.MODE == "CAPTURE":
        capture_one(cam, engine)
        return
    uart = UART(3, baudrate=115200, bits=8, parity=None, stop=1)
    link = CameraLink(uart, cfg.MODE)
    while True:
        link.poll(time.ticks_ms())
        generation = link.generation
        mode = link.mode
        img = cam.snapshot()
        if mode is None:
            overlay(img, (), "WAIT STM32")
            continue
        values = engine.recognize(img, mode, cfg.ROI, cfg.THRESHOLDS)
        # A new task or an idle request could arrive during exposure/recognition.
        link.poll(time.ticks_ms())
        if generation == link.generation:
            link.submit(values)
            status = mode + " " + (",".join(values) if values else "--")
            overlay(img, engine.boxes, status)


if __name__ == "__main__":
    run()
