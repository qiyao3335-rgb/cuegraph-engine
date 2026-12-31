"""Twenty fixed perspective shots for CueGraph and external camera adapters.

Each task asks for {"distance": d} in metres, or null for d if no shot fits.
Move eye by -d * normalize(target - eye) with d >= 0, holding rotation and
vertical FOV (degrees) fixed. Camera right is normalize(forward cross up).
Project every named point, including points initially behind the camera.
Use square pixels and continuous coordinates measured from the top left.
The safe rectangle [left, width-right] x [top, height-bottom] and the axial
depth interval [near, far] include their boundaries. Minimize d over both.
Only the supplied samples count. No occlusion or motion interpolation applies.
"""


def _shot(code, name, points, *, eye=(0, 0, 0), target=(0, 0, -1),
          up=(0, 1, 0), fov_y=50, near=0.1, far=100,
          viewport=(1920, 1080), insets=(96, 54, 96, 54)):
    camera = dict(eye=list(eye), target=list(target), up=list(up),
                  fov_y=fov_y, near=near, far=far)
    task = dict(op="frame", camera=camera, viewport=list(viewport),
                insets=list(insets),
                points=[dict(id=k, xyz=list(v)) for k, v in points.items()])
    return dict(id=code, name=name, task=task)


def _corners(label, x, y, z):
    """All eight corners of an axis-aligned object in world coordinates."""
    return {f"{label}_{i}{j}{k}": (a, b, c)
            for i, a in enumerate(x)
            for j, b in enumerate(y)
            for k, c in enumerate(z)}


def cases():
    """Return fresh JSON-compatible inputs without answer keys or cached data."""
    return [
        _shot("C01", "Keep the seated interview framing", {
            "hair": (0, 1.76, 0), "shoulder_l": (-0.34, 1.42, 0.06),
            "shoulder_r": (0.31, 1.39, -0.07), "hands": (0.1, 0.99, 0.31),
        }, eye=(0, 1.36, 2.5), target=(0, 1.36, 0), fov_y=36),

        _shot("C02", "Fit a watch movement in a macro shot",
              _corners("movement", (-0.009, 0.009), (-0.008, 0.008),
                       (-0.004, 0)),
              eye=(0, 0, 0.024), target=(0, 0, 0), fov_y=26,
              near=0.001, far=0.2, viewport=(1200, 1200),
              insets=(60, 60, 60, 60)),

        _shot("C03", "Include the rail on an ultra-wide deck shot", {
            "rail_l": (-1.93, -0.8, -0.35), "rail_r": (1.7, -0.8, -0.41),
            "mast": (0.2, 7.2, -6.8), "bow": (0, -1, -11),
        }, fov_y=126, viewport=(2048, 858), insets=(72, 42, 72, 42)),

        _shot("C04", "Clear the near plane at the probe tip", {
            "tip": (0, 0, -0.024), "ring_l": (-0.02, 0, -0.19),
            "ring_r": (0.02, 0, -0.19), "base": (0, 0.03, -0.31),
        }, near=0.16, far=1, fov_y=42),

        _shot("C05", "Hold the soloist and the distant chorus", {
            "solo_hand": (-1.2, 0.2, -0.7), "solo_head": (-0.5, 0.55, -1.5),
            "chorus_l": (-5.5, 0.8, -12), "chorus_r": (6, 0.8, -12),
            "risers": (0, -1.1, -8),
        }, fov_y=46),

        _shot("C06", "Leave room for portrait video controls", {
            "head": (0, 0.91, -2), "foot": (-0.2, -0.88, -2.1),
            "elbow": (-0.4, 0.12, -1.8), "product": (0.64, 0.3, -1.54),
        }, fov_y=58, viewport=(1080, 1920), insets=(48, 136, 240, 264)),

        _shot("C07", "Keep the dancer's shoes above subtitles", {
            "crown": (0, 0.84, -2), "finger": (0.32, 1.21, -1.9),
            "heel": (-0.14, -0.92, -2), "toe": (0.61, -0.94, -1.62),
        }, fov_y=48, insets=(96, 54, 96, 302)),

        _shot("C08", "Track the ball across its sampled arc", {
            f"ball_{i:02d}": ((i - 6) / 4, (40 - (i - 6)**2) / 20,
                             -2 - i / 12)
            for i in range(13)
        }, fov_y=56),

        _shot("C09", "Preserve both rooflines from street level", {
            "eave_l": (-6, 6, -3), "eave_r": (5, 7.5, -5),
            "spire": (-1, 14, -9), "door": (0, 0, -3),
            "balcony": (4, 4, -2),
        }, eye=(1.8, 1.5, 5.5), target=(0, 4, -5), fov_y=43),

        _shot("C10", "Frame a recipe from directly overhead", {
            "pan": (-0.19, 0.09, -0.17), "handle": (0.43, 0.11, 0),
            "bowl": (-0.29, 0.14, 0.22), "spoon": (0.01, 0.04, -0.32),
        }, eye=(0, 0.55, 0), target=(0, 0, 0), up=(0, 0, -1),
              fov_y=52, viewport=(1440, 1440), insets=(100, 216, 100, 72)),

        _shot("C11", "Keep the full board in a banked shot", {
            "nose": (1.36, -0.38, -1.67), "tail": (-1.22, -0.25, -2.41),
            "helmet": (-0.15, 1.23, -2.16), "glove": (0.75, 0.76, -1.63),
        }, up=(3, 4, 1), fov_y=47, insets=(100, 120, 220, 52)),

        _shot("C12", "Reserve a left title on the reverse angle", {
            "host": (2, 1.9, 0.4), "guest": (3.3, 1.7, 0.1),
            "mic": (2.6, 1.32, 0), "desk": (1.2, 1, 0.3),
        }, eye=(2, 1.5, -2), target=(2, 1.5, 1), fov_y=40,
              insets=(630, 72, 96, 72)),

        _shot("C13", "Follow two runners through a long lens", {
            "leader": (-4, 1.1, -25), "chaser": (5.5, 0.85, -29),
            "lane_l": (-5.2, -1, -23), "lane_r": (6, -1, -31),
        }, fov_y=7.5, far=160, viewport=(3840, 2160),
              insets=(240, 108, 240, 108)),

        _shot("C14", "Recover a dolly shot inside the doorway", {
            "jamb": (0.93, 0.01, 0), "hinge": (-0.79, 0.17, 0.3),
            "lintel": (0, 0.86, 0.12), "actor": (0.2, -0.61, -3),
        }, fov_y=70),

        _shot("C15", "Confine a logo to the right half", {
            "letter_l": (-0.05, 0.11, -2), "letter_r": (0.8, 0.11, -2),
            "baseline": (0.4, -0.12, -2),
        }, viewport=(1280, 720), insets=(640, 36, 48, 36)),

        _shot("C16", "Place a sign inside a right sidebar", {
            "sign_l": (2.5, 0.5, -2), "sign_r": (4.5, 0.5, -2),
            "post": (3.5, -1.1, -2),
        }, fov_y=90, viewport=(1200, 800), insets=(800, 100, 100, 100)),

        _shot("C17", "Fit both pennants in an upper banner", {
            "pennant_low": (-0.7, 1, -2), "pennant_high": (0.6, 3, -2),
        }, fov_y=90, viewport=(1600, 1000), insets=(60, 100, 60, 700)),

        _shot("C18", "Hold the foreground arch and the far wall", {
            "arch_l": (-3.4, 0.8, -1), "arch_r": (3.4, 0.8, -1),
            "mural": (0, 0.4, -19.5),
        }, fov_y=60, far=20),

        _shot("C19", "Align a gate with the far clip boundary", {
            "gate_l": (-4, 0, -2), "gate_r": (4, 0, -2),
            "beacon": (0, 1, -17),
        }, fov_y=90, far=20, viewport=(1000, 1000),
              insets=(100, 100, 100, 100)),

        _shot("C20", "Protect a subpixel antenna tip", {
            "tip": (8.001, 0.06, -5), "hub": (0, 0, -5),
            "counterweight": (-7.89, -0.04, -5.02),
        }, fov_y=90),
    ]
