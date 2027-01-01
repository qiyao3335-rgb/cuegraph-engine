# One camera position for a complete shot

A ball starts in frame and lands in frame. It can still leave the picture on
the way up. The [example](../example/frame.json) has a 1.25 s shot, a ball
moving under constant acceleration and a rail moving away. Keep the lens and
orientation fixed and find the smallest backward translation that contains both.

~~~shell
python -B build.py
python -I -B bin/cuegraph.pyz run example/frame.json
~~~

The ball reaches the top constraint at 5/7 s. The camera must retreat 11/7 m.
The rail reaches the far-clip constraint at the end of the shot, so the camera
may retreat at most 10.75 m. The two endpoints of the ball's path alone would
incorrectly suggest that the camera can stay put.

For an existing scene, use the [Blender background command or console](../integrations/blender/README.md)
or the [read-only UE 5.8 preview](../integrations/unreal/README.md).

## Contract

**frame** takes a positive integer viewport [width, height], a perspective
camera and 1–4096 uniquely named records in **points**. **eye**, **target** and the
optional **up** define the original camera. Up defaults to [0,1,0].
Positive up on screen goes toward smaller pixel rows. The basis is right
handed with right = forward × up. Use vertical field of view **fov_y** in
degrees, positive **near**, and **far** strictly greater than **near**.
Coordinates share one world unit. Pixels are square and the lens is unshifted.

- The optional safe **insets** are [left, top, right, bottom] in pixels. The
  safe rectangle includes its four edges and may exclude the optical axis.
- Give each point **id** and **xyz**. Optional **v** and **a** mean velocity
  and constant acceleration per second. Motion requires a positive **duration**.
  An omitted vector is zero. The solver checks the entire continuous interval.
- In the Python API, optional **half** gives three nonnegative half extents
  in world X, Y, Z. Then **xyz** is the box centre. A box occupies one record
  and can share a query with ordinary points. Motion translates the entire box.
- **ok** indicates a valid query. Check **distance** before applying the answer.
  A null distance means no backward move can work. **FIXED_EDGE** identifies
  a required side which retreat cannot improve. **BOUNDS_DISJOINT** means
  the minimum retreat exceeds the maximum allowed retreat.
- **eye** is the proposed world position. **distance** and **max_distance**
  are the complete feasible interval. **limiting** and **blocking** identify
  the point ID, edge and time setting each bound. A null lower witness means
  no retreat was required.
- Add **explain** true to the Python request for the basis, initial point
  projections and, for moving shots, end projections. Each **uv** is a pair
  of continuous pixel coordinates from the top left. Depth is axial. The
  projection of a box carries **kind** equal to **center** at both endpoints.
- The result certifies the supplied world points under this motion model. It
  does not infer a silhouette, self-occlusion, mesh deformation, lens distortion
  or a moving camera path. Eight corners cover a rigid, translating box with
  fixed orientation because the viewing volume is convex. For changing
  orientation, a larger conservative bound or a separate solver is needed.

## Fit one box without listing eight corners

Pass this JSON to `python -I -B bin/cuegraph.pyz run -` after building the
Python archive. The origin looks along negative Z.

~~~json
{
  "op": "frame", "viewport": [1000, 1000],
  "camera": {"eye": [0, 0, 0], "target": [0, 0, -1], "fov_y": 90,
             "near": 0.25, "far": 20},
  "points": [{"id": "crate", "xyz": [4, 2, -2], "half": [1, 1, 0.5]}],
  "explain": true
}
~~~

The feasible interval is **3.5 to 17.5** world units. At minimum retreat,
the centre projects to approximately (863.64, 318.18). The crate already
touches the right edge at pixel 1000. The limiting **corner** is `+-+`,
the point (5, 1, −1.5). Read each sign in world X, Y, Z order. A plus selects
the high coordinate and a minus selects the low one. If both coordinates
give the same plane margin, the Python box solver picks the low coordinate.
Ordinary point witnesses retain their original fields.

The compact input uses the Python implementation. For the native worker or
C99 / C++ header, expand each box to its eight corner points with the same
velocity and acceleration. The [Unreal Editor bridge](../integrations/unreal/README.md)
uses a single box per actor for ordinary previews and explicit corners for
detailed projection reports.

## Geometry

At a fixed orientation, retreat d increases every axial depth from z to z+d
without changing lateral coordinates x and y. For example, with focal length f
pixels, width W and a left inset L, the constraint is

~~~text
f x + (W/2 - L) (z + d) >= 0
~~~

With L larger than W/2 the same edge puts an upper bound on retreat. With
L equal to W/2 it can rule out a point at every distance. Each of the six
view planes has a residual of the form A + B t + C t²/2 + D d. The minimum
in time occurs at an endpoint or, for a convex parabola, at -B/C inside the
shot. Intersect the resulting bounds once per point. Cost scales with the
number of records, independently of frame rate or image resolution.

For a plane with inward normal n and box half extents h, the smallest
dot product over the box at time t is

~~~text
n · centre(t) − |nx| hx − |ny| hy − |nz| hz
~~~

The subtracted support distance in plane units is constant throughout a
translation. It changes the offset of the quadratic and leaves its derivative
unchanged. [Box tests](../qa/test_frame_boxes.py) compare both distance bounds
and the named contact corners with the original point operation.

The Python implementation uses rational arithmetic after computing the lens
and orientation. The native version uses binary64. Floating-point camera
setups can differ near degeneracy. Check actual reprojection in the target
host, particularly for large coordinates or nearly parallel camera vectors.

## Direct host API and checks

~~~powershell
python -B build_native.py PATH_TO_TCC.EXE --unit space
bin\cuegraph-space.exe example\frame.json
python -B qa/reproject.py --blender PATH_TO_BLENDER.EXE
python -B qa/reproject.py --blender PATH_TO_BLENDER.EXE --portable
~~~

The optional Windows command accepts JSON numbers, a project-relative file
or stdin. The C99 / C++ [single header](../native/cg_frame.h) needs a standard
math library. Fill **CgfCamera**, call **cgf_prepare**, then **cgf_validate**
on an initialized point array and duration. On success call **cgf_fit**.
Read the returned camera position only if the status is **CGF_FITS**.
The caller owns the data. A [standalone caller](../qa/frame_host.c) illustrates
the complete API. Compile it in either language and run an independent probe.

~~~shell
gcc -std=c99 -O3 -Wall -Wextra -Werror -Wpedantic qa/frame_host.c -o frame-host.exe
python -B qa/probe_frame.py frame-host.exe --count 1000
g++ -x c++ -std=c++17 -O3 -Wall -Wextra -Werror -Wpedantic qa/frame_host.c -o frame-cpp.exe
python -B qa/probe_frame.py frame-cpp.exe --count 1000
~~~

The twenty fixed jobs plus 1,000 extra jobs gave 571 fitting shots, 400
disjoint bounds and 49 impossible fixed edges. The probe reconstructs the
clearance polynomials from independent projections. TinyCC 0.9.27, GCC 16.2
and G++ 16.2 each passed the same inputs. Extra shots receive no score.

## 用在创作里

先把必须留在画面内的点列出来，例如舞者的指尖、鞋尖和头顶。字幕占底部 302 像素，就把 insets 最后一项设为 302。结果会告诉你哪一点最先切到字幕区。若只允许物体留在右侧窄栏，后退过多会让它滑出窄栏的左边，所以还要核对 max_distance。distance 为空时，先看冲突的物体和边界，再决定调整镜头方向、安全区或裁剪面。

示例的球只看首尾会误以为拍得下。把速度、加速度和时长一起交给引擎，能查出球在第 5/7 秒触及画面上沿。这个时刻不需要刚好落在某一帧上。

Python 版可以用 `xyz` 表示物体中心，`half` 填世界坐标轴上的半尺寸。宽 2、高 2、深 1 的箱子，按示例坐标填 `[1,1,0.5]`。解释里投影的是中心，判断哪一角碰边要看 `limiting.corner`。原生接口仍需传八个角点。
