"""Printed glyph recognition for white cards on OpenMV Cam H7 Plus."""
from reference_templates import REFERENCES

LABELS = "0123456789ABCDE"
BAYS = "12345"
INKS = "KRGB"
# OpenMV RGB565 thresholds in L*, a*, b*. Tune in the IDE under course lighting.
DEFAULT_THRESHOLDS = (
    (0, 55, -16, 16, -16, 16),    # neutral dark ink
    (12, 94, 22, 127, 0, 127),    # red
    (12, 95, -128, -17, 0, 127),  # green
    (8, 90, -25, 127, -128, -18), # blue
)
GRID_W, GRID_H = 16, 20
MIN_HEIGHT = 14
MAX_LOSS = 310       # 0 is a perfect match, 1000 is disjoint ink
MIN_MARGIN = 35      # required lead over the best *different* character
MAX_SAMPLES = 8      # field examples per character
BIT_COUNTS = bytearray(256)
for _i in range(1, 256):
    BIT_COUNTS[_i] = BIT_COUNTS[_i >> 1] + (_i & 1)


def _bits(value):
    return BIT_COUNTS[value >> 8] + BIT_COUNTS[value & 255]


def _feature(ratio, rows):
    ink = sum(_bits(v) for v in rows)
    return ratio, rows, ink


def _unpack(ratio, digits):
    if len(digits) != GRID_H * 4 or not 1 <= ratio <= 200:
        raise ValueError("bad glyph dimensions")
    if any(c not in "0123456789abcdefABCDEF" for c in digits):
        raise ValueError("bad glyph bits")
    rows = tuple(int(digits[i:i + 4], 16) for i in range(0, len(digits), 4))
    return _feature(ratio, rows)


def _descriptor(img, box, threshold):
    x, y, w, h, _ = box
    mask = img.to_rgb565(roi=(x, y, w, h), copy=True)
    mask.binary([threshold], to_bitmap=True)
    # Sample cell centers. Keep aspect ratio separately from the normalised mask.
    xs = [(2 * i + 1) * w // (2 * GRID_W) for i in range(GRID_W)]
    rows = []
    for j in range(GRID_H):
        offset = ((2 * j + 1) * h // (2 * GRID_H)) * w
        bits = 0
        for xx in xs:
            bits = (bits << 1) | int(mask[offset + xx] != 0)
        rows.append(bits)
    return _feature((100 * w + h // 2) // h, tuple(rows))


def _distance(feature, reference):
    ratio, rows, ink = feature
    other_ratio, other_rows, other_ink = reference
    # Dice distance makes mismatched foreground strokes count more
    # than agreement on abundant white background. Penalise extreme stretching.
    diff = 0
    for i in range(GRID_H):
        value = rows[i] ^ other_rows[i]
        diff += BIT_COUNTS[value >> 8] + BIT_COUNTS[value & 255]
    return (1000 * diff // max(1, ink + other_ink)
            + 180 * abs(ratio - other_ratio) // max(1, ratio, other_ratio))


def _value(field):
    # OpenMV v5 exposes properties; older image bindings use methods.
    return field() if callable(field) else field


class Recognizer:
    def __init__(self, sample_path="samples.txt"):
        self.sample_path = sample_path
        self.boxes = []
        self.references = {label: [] for label in LABELS}
        self.field_count = {label: 0 for label in LABELS}
        for label, ratio, digits in REFERENCES:
            self.references[label].append(_unpack(ratio, digits))
        if sample_path is None:
            return
        try:
            stream = open(sample_path, "r")
        except OSError as exc:
            if exc.args and exc.args[0] == 2:   # ENOENT on a fresh camera
                return
            raise
        with stream:
            for line in stream:
                # An incomplete final append (e.g. power loss) is ignored.
                try:
                    label, ratio, digits = line.strip().split(",")
                    if label not in self.references or self.field_count[label] >= MAX_SAMPLES:
                        continue
                    feature = _unpack(int(ratio), digits)
                except ValueError:
                    continue
                self.references[label].append(feature)
                self.field_count[label] += 1

    def _find(self, img, roi, thresholds, mode):
        rx, ry, rw, rh = roi
        self.boxes = []
        blobs = img.find_blobs(list(thresholds), roi=roi, x_stride=1, y_stride=1,
                               area_threshold=28, pixels_threshold=16, merge=False)
        clipped = False
        for blob in blobs:
            x, y, w, h = _value(blob.rect)
            code = _value(blob.code)
            if code not in (1, 2, 4, 8):
                continue
            color = INKS[(1, 2, 4, 8).index(code)]
            if mode == "C" and color not in "GB":
                continue
            if h < MIN_HEIGHT or w < 2 or w > 2 * h:
                continue
            pixels = _value(blob.pixels)
            if pixels * 100 < w * h * 12:
                continue
            if x <= rx or y <= ry or x + w >= rx + rw or y + h >= ry + rh:
                clipped = True
                continue
            self.boxes.append((x, y, w, h, color))
        return not clipped

    def _classify(self, img, box, thresholds):
        feature = _descriptor(img, box, thresholds[INKS.index(box[4])])
        best, runner_up, label = 2000, 2000, None
        for ch in LABELS:
            loss = min(_distance(feature, ref) for ref in self.references[ch])
            if loss < best:
                runner_up, best, label = best, loss, ch
            elif loss < runner_up:
                runner_up = loss
        if best > MAX_LOSS or runner_up - best < MIN_MARGIN:
            return None
        return label

    def recognize(self, img, mode, roi, thresholds=None):
        """Return a complete result in protocol order, or None for this image."""
        if mode not in ("S", "P", "N", "C"):
            raise ValueError("unknown read mode")
        thresholds = thresholds or DEFAULT_THRESHOLDS
        complete = self._find(img, roi, thresholds, mode)
        count = 2 if mode in ("P", "C") else 1
        if not complete or len(self.boxes) != count:
            return None
        symbols = []
        for box in self.boxes:
            label = self._classify(img, box, thresholds)
            if label is None:
                return None
            symbols.append(label)
        if mode == "S":
            return (symbols[0],)
        if mode == "N":
            return (symbols[0],) if symbols[0] in BAYS else None
        if mode == "P":
            digits = [s for s in symbols if s in BAYS]
            letters = [s for s in symbols if s in "ABC"]
            if len(digits) == 1 and len(letters) == 1:
                return digits[0], letters[0]
            return None
        by_color = {box[4]: symbol for box, symbol in zip(self.boxes, symbols)}
        if by_color.get("G", "-") in BAYS and by_color.get("B", "-") in BAYS:
            return by_color["G"], by_color["B"]
        return None

    def capture(self, img, label, roi, thresholds=None):
        """Append one labeled example from a single-glyph card in the ROI."""
        if label not in self.references or self.sample_path is None:
            raise ValueError("capture requires a sample path and a valid label")
        thresholds = thresholds or DEFAULT_THRESHOLDS
        if not self._find(img, roi, thresholds, "S") or len(self.boxes) != 1:
            return False
        if self.field_count[label] >= MAX_SAMPLES:
            return False
        box = self.boxes[0]
        feature = _descriptor(img, box, thresholds[INKS.index(box[4])])
        ratio, rows, _ = feature
        digits = "".join("%04x" % value for value in rows)
        with open(self.sample_path, "a") as stream:
            stream.write("\n%s,%d,%s\n" % (label, ratio, digits))
        self.references[label].append(feature)
        self.field_count[label] += 1
        return True
