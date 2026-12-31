# Independent opaque-billboard baseline, not a generic JSON service.
# Camera3D handles perspective. Rect2 subtraction removes the union of all
# foreground regions without resampling the viewport or counting overlaps twice.
extends SceneTree

var view := SubViewport.new()
var camera := Camera3D.new()


func _initialize() -> void:
    call_deferred("execute")


func execute() -> void:
    var args := OS.get_cmdline_user_args()
    var request = JSON.parse_string(FileAccess.get_file_as_string(args[0]))
    var repeats := int(args[1]) if args.size() > 1 else 0
    if not request is Dictionary or request.op != "batch":
        quit(2)
        return
    view.render_target_update_mode = SubViewport.UPDATE_DISABLED
    root.add_child(view)
    view.add_child(camera)
    camera.keep_aspect = Camera3D.KEEP_HEIGHT
    camera.make_current()
    var result := solve(request.jobs)
    if repeats:
        var durations := []
        for i in repeats:
            var start := Time.get_ticks_usec()
            result = solve(request.jobs)
            durations.append((Time.get_ticks_usec() - start) / 1000.0)
        result = {"result": result, "samples_ms": durations}
    print(JSON.stringify(result, "", false))
    view.free()
    quit(0)


func solve(jobs: Array) -> Dictionary:
    var results := []
    for job in jobs:
        results.append(project(job))
    return {"ok": true, "op": "batch", "results": results}


func vec(x: Array) -> Vector3:
    return Vector3(x[0], x[1], x[2])


func closer(a: Dictionary, b: Dictionary) -> bool:
    return a.depth < b.depth if a.depth != b.depth else a.idx > b.idx


# Keep up to four disjoint strips outside the intersection.
func subtract(box: Rect2, front: Rect2, dst: Array[Rect2]) -> bool:
    if not box.intersects(front):
        dst.append(box)
        return false
    var cut := box.intersection(front)
    var a := box.position
    var b := box.end
    var p := cut.position
    var q := cut.end
    if a.y < p.y:
        dst.append(Rect2(a.x, a.y, box.size.x, p.y - a.y))
    if q.y < b.y:
        dst.append(Rect2(a.x, q.y, box.size.x, b.y - q.y))
    if a.x < p.x:
        dst.append(Rect2(a.x, p.y, p.x - a.x, cut.size.y))
    if q.x < b.x:
        dst.append(Rect2(q.x, p.y, b.x - q.x, cut.size.y))
    return true


func project(job: Dictionary) -> Dictionary:
    var c: Dictionary = job.camera
    var resolution := Vector2i(job.viewport[0], job.viewport[1])
    if view.size != resolution:
        view.size = resolution
    camera.set_perspective(c.fov_y, c.near, c.far)
    camera.look_at_from_position(vec(c.eye), vec(c.target), vec(c.up))
    camera.force_update_transform()

    var frame := Rect2(Vector2.ZERO, Vector2(resolution))
    var right := camera.global_basis.x * 0.5
    var down := -camera.global_basis.y * 0.5
    var items := []
    var candidates := []
    for obj in job.objects:
        if obj.get("opacity", 1) != 1 or obj.has("mask"):
            push_error("Only unmasked opaque rectangles are in the comparison.")
            return {"ok": false}
        var center := vec(obj.center)
        var depth := -camera.to_local(center).z
        var item := {
            "id": obj.id, "opacity": 1.0, "rect": null, "area": 0.0,
            "in_frame_area": 0.0, "coverage_area": 0.0, "occluded_area": 0.0,
            "occluded_by": [], "visible_area": 0.0, "visible_fraction": 0.0,
            "visible": false, "depth": depth, "screen": null
        }
        items.append(item)
        if depth < c.near or depth > c.far:
            item.status = "behind" if depth <= 0.0 else ("near_clip" if depth < c.near else "far_clip")
            continue
        var screen := camera.unproject_position(center)
        var diagonal: Vector3 = right * obj.size[0] + down * obj.size[1]
        var lo := camera.unproject_position(center - diagonal)
        var hi := camera.unproject_position(center + diagonal)
        var box := Rect2(lo, hi - lo)
        item.screen = [screen.x, screen.y]
        item.rect = [lo.x, lo.y, box.size.x, box.size.y]
        item.area = box.get_area()
        if not frame.intersects(box):
            item.status = "offscreen"
            continue
        var full := frame.encloses(box)
        var footprint := box if full else frame.intersection(box)
        item.in_frame_area = footprint.get_area()
        item.coverage_area = item.in_frame_area
        candidates.append({"depth": depth, "idx": items.size() - 1, "item": item,
                           "box": footprint, "full": full})

    candidates.sort_custom(closer)
    var fronts := []
    var occupied := 0.0
    for cand in candidates:
        var item: Dictionary = cand.item
        var parts: Array[Rect2] = [cand.box]
        for front in fronts:
            if not cand.box.intersects(front.box):
                continue
            var next: Array[Rect2] = []
            var blocked := false
            for part in parts:
                if subtract(part, front.box, next):
                    blocked = true
            if blocked:
                item.occluded_by.append(front.item.id)
            parts = next
            if parts.is_empty():
                break
        var visible := 0.0
        for part in parts:
            visible += part.get_area()
        visible = minf(visible, item.coverage_area)
        item.visible = visible > 0.0
        item.visible_area = visible
        item.visible_fraction = visible / item.area
        item.occluded_area = item.coverage_area - visible
        if item.visible:
            item.status = "full" if cand.full and item.occluded_by.is_empty() else "partial"
            fronts.append(cand)
        else:
            item.status = "occluded"
        occupied += visible
    return {"ok": true, "op": "project", "viewport": job.viewport,
            "items": items, "occupied_area": occupied}
