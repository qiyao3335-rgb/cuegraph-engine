# godot --headless --path EMPTY_DIR --script ABS_SCRIPT -- TASK_JSON [--warm]
extends SceneTree


class Target:
    var bounds: AABB
    var endpoint: Vector3
    var label: String
    var axis: int
    var seconds_per_unit: float


var origin: Vector3
var targets: Array[Target] = []


func _vec(a: Array) -> Vector3:
    return Vector3(a[0], a[1], a[2])


func _prepare(task: Dictionary) -> void:
    origin = _vec(task.p)
    var velocity := _vec(task.v)
    var duration: float = task.duration
    for box in task.boxes:
        var target := Target.new()
        target.label = box.id
        var low := _vec(box.min)
        target.bounds = AABB(low, _vec(box.max) - low)
        # Translate the segment into the box's frame. Use the fastest
        # component to recover time from Godot's intersection point.
        var relative := velocity - _vec(box.v)
        target.endpoint = origin + relative * duration
        target.axis = relative.abs().max_axis_index()
        var speed := relative[target.axis]
        target.seconds_per_unit = 1.0 / speed if speed != 0.0 else 0.0
        targets.append(target)


func _solve() -> Dictionary:
    var first := INF
    var label: Variant = null
    for target in targets:
        var point: Variant = target.bounds.intersects_segment(origin, target.endpoint)
        if point == null:
            continue
        var contact: Vector3 = point
        var axis := target.axis
        var seconds := (contact[axis] - origin[axis]) * target.seconds_per_unit
        if seconds < first:
            first = seconds
            label = target.label
            if first == 0.0:
                break
    return {"collider": label, "time": first if label != null else null}


func _block(loops: int) -> Dictionary:
    var answer: Dictionary
    var total := 0.0
    var start := Time.get_ticks_usec()
    for i in loops:
        answer = _solve()
        var t: Variant = answer.time
        total += float(t) if t != null else -1.0
    var elapsed := Time.get_ticks_usec() - start
    return {"us": elapsed, "answer": answer, "total": total}


func _warm() -> Dictionary:
    var loops := 256
    var block := _block(loops)
    # Leave margin for normal speed variation after calibration.
    while block.us < 12000 and loops < 4194304:
        var growth := clampf(15000.0 / maxi(block.us, 1), 1.25, 16.0)
        loops = mini(4194304, ceili(loops * growth))
        block = _block(loops)
    var samples: Array[float] = []
    for i in 9:
        block = _block(loops)
        var time: Variant = block.answer.time
        var expected := (float(time) if time != null else -1.0) * loops
        if not is_equal_approx(block.total, expected):
            return {}
        samples.append(block.us * 1000.0 / loops)
    var result: Dictionary = block.answer
    result["warm_ns"] = samples
    result["loops"] = loops
    return result


func _initialize() -> void:
    var args := OS.get_cmdline_user_args()
    if args.size() != 1 and not (args.size() == 2 and args[1] == "--warm"):
        printerr("Expected an input JSON path and optional --warm")
        quit(2)
        return
    var task: Variant = JSON.parse_string(FileAccess.get_file_as_string(args[0]))
    if not task is Dictionary or task.get("op") != "sweep":
        printerr("Expected a sweep task")
        quit(2)
        return
    _prepare(task)
    var result := _warm() if args.size() == 2 else _solve()
    if result.is_empty():
        printerr("Inconsistent sweep results")
        quit(2)
        return
    print("CG_RESULT ", JSON.stringify(result, "", false, true))
    quit(0)
