# Optional independent camera reference. Run via reference_spatial.godot_projection.
extends SceneTree


func vec3(numbers: Array) -> Vector3:
    return Vector3(numbers[0], numbers[1], numbers[2])


func _initialize() -> void:
    call_deferred("check_jobs")


func check_jobs() -> void:
    var jobs = JSON.parse_string(OS.get_cmdline_user_args()[0])
    if not jobs is Array:
        quit(2)
        return
    var results := []
    for job in jobs:
        var rect := SubViewport.new()
        rect.size = Vector2i(job.viewport[0], job.viewport[1])
        rect.render_target_update_mode = SubViewport.UPDATE_DISABLED
        root.add_child(rect)
        var c = job.camera
        var camera := Camera3D.new()
        rect.add_child(camera)
        camera.keep_aspect = Camera3D.KEEP_HEIGHT
        camera.set_perspective(c.fov_y, c.near, c.far)
        camera.look_at_from_position(vec3(c.eye), vec3(c.target), vec3(c.up))
        camera.make_current()
        camera.force_update_transform()
        var rows := []
        for item in job.objects:
            var center := vec3(item.center)
            var z := -camera.to_local(center).z
            var row := {"id": item.id, "depth": z, "screen": null, "rect": null}
            if z >= c.near and z <= c.far:
                var p := camera.unproject_position(center)
                var half_diagonal: Vector3 = (camera.global_basis.x * item.size[0] - camera.global_basis.y * item.size[1]) / 2
                var lo := camera.unproject_position(center - half_diagonal)
                var hi := camera.unproject_position(center + half_diagonal)
                row.screen = [p.x, p.y]
                row.rect = [lo.x, lo.y, hi.x - lo.x, hi.y - lo.y]
            rows.append(row)
        results.append(rows)
        rect.free()
    print("PROJECTIONS ", JSON.stringify({"version": Engine.get_version_info().string, "rows": results}))
    quit(0)
