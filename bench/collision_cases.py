"""Fixed point-versus-box sweeps for the CueGraph and Godot comparison.

At time t the point is p + v*t. Each closed box translates by its own v*t
from the given min and max corners. Coordinates are in world units, times
in seconds. Score the first contact on [0, duration], including a touch
at a single instant. Equal times select the first box in input order.

The scored fields are collider (exact ID) and time (absolute error at most
1e-5 seconds). A miss requires both fields to be null. The tasks contain
only inputs, so either runner can consume the same serialized records.
"""


def _box(label, low, high, velocity=(0, 0, 0)):
    return {"id": label, "min": list(low), "max": list(high), "v": list(velocity)}


def _case(number, name, p, v, duration, *boxes):
    return {
        "id": f"D{number:02d}",
        "name": name,
        "task": {
            "op": "sweep",
            "p": list(p),
            "v": list(v),
            "duration": duration,
            "boxes": list(boxes),
        },
    }


def cases() -> list[dict]:
    """Return a fresh set of independent scenes in stable order."""
    return [
        _case(1, "Spark through thin glass", (-12, 1, 3), (1200, 0, 0), 0.0625,
              _box("pane", (13, 0, 2), (13.03125, 2, 5))),
        _case(2, "Cable along a ledge", (-3, 5, 1), (4, 0, 1), 2,
              _box("ledge", (1, 3, 0), (5, 5, 4))),
        _case(3, "Camera inside a curtain", (-4, 2, 6), (1, 0, -7), 2,
              _box("curtain", (-5, 0, 4), (-3, 4, 7))),
        _case(4, "Drone at a roof corner", (0, 0, 0), (8, 8, 0.5), 2,
              _box("roof", (4, 2, -1), (6, 4.00390625, 1))),
        _case(5, "Marker near a rail corner", (-4, 5, 2), (6, -6, -1), 2,
              _box("rail", (2, -0.99609375, -1), (5, 3, 1))),
        _case(6, "Lens at the final cut", (3, 4, 11), (-2, 0, -6), 1.25,
              _box("backdrop", (0, 3, 2), (2, 5, 3.5))),
        _case(7, "Star leaving a launch plate", (1, -2, 4), (1, -4, 2), 1,
              _box("plate", (-1, -2, 3), (3, -1, 5))),
        _case(8, "Beam at a cube vertex", (-1, 5, 0), (2, -2, 2), 2,
              _box("cube", (1, 3, 2), (4, 4, 5))),
        _case(9, "Ribbon behind the screen", (0, 3, -2), (8, 0, 0), 1,
              _box("screen", (1, 2, -1.9375), (5, 4, 1))),
        _case(10, "Dolly among three arches", (2, 4, 9), (0, -1, -8), 2,
              _box("oak", (1, 1, -5), (4, 5, -4)),
              _box("elm", (1, 3, 10), (3, 5, 12)),
              _box("ash", (1, 2, -1), (3, 4, 2))),
        _case(11, "Lift under a fixed marker", (0, 6, 1), (0, 0, 0), 3,
              _box("lift", (-2, -1, -2), (2, 0, 2), (0, 4, 0))),
        _case(12, "Camera chasing a banner", (-5, 0, 0), (4, 0, 0), 3,
              _box("banner", (0, -1, -1), (2, 1, 1), (5, 0, 0))),
        _case(13, "Tracking alongside a tram", (1, 5, 3), (3, -2, 1), 4,
              _box("tram", (3, 4, 1), (6, 6, 4), (3, -2, 1))),
        _case(14, "Lantern riding in a carriage", (2, 2, 3), (-2, 0, 5), 1.5,
              _box("carriage", (1, 0, 2), (4, 3, 5), (-2, 0, 5))),
        _case(15, "Stage wings closing", (0, 1, -3), (0, 0, 6), 2,
              _box("right", (4.5, 0, 1), (7, 3, 4), (-4, 0, 0)),
              _box("left", (-5, 0, 1), (-3, 3, 4), (4, 0, 0))),
        _case(16, "Retracting curtain", (1, 0, 0), (0, 0, 4), 2,
              _box("drape", (0, -3, 5), (2, 3, 6), (1, 0, 0))),
        _case(17, "Two flats meeting on cue", (1, 2, -6), (1, 0, 3), 4,
              _box("wing", (3, 0, 0), (5, 4, 2)),
              _box("arch", (5, 0, -1), (6, 4, 1), (-1, 0, 0))),
        _case(18, "Shutter just beyond the cut", (0, 0, 0), (7, 3, -2), 1.5,
              _box("shutter", (10.5625, 3, -4), (14, 6, -2))),
        _case(19, "Rising prop under a drone", (-12, 5, 8), (6, 2, -3), 3,
              _box("prop", (-4, -2, -1), (0, -1, 2), (1, 5, 1))),
        _case(20, "Windborne seed at the pier", (-10, 2, 5), (7, -1, -2), 3.5,
              _box("rail", (-7, 0, 5), (-5, 5, 6)),
              _box("sail", (0, -1, 1), (1, 3, 3), (-2, 1, 1)),
              _box("mast", (4, -3, -2), (8, 3, 3))),
    ]
