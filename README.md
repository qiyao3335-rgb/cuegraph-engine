# CueGraph Engine

An offline timing core for agents editing picture and sound together. Python 3.12, standard library only. No model, account or server required. [中文说明](#中文说明)

Move the moment a tree reflection starts to fall by **12 frames**. Keep the axe strike, camera, caption and background sound in place. Preserve the ripple's 50 ms lead over the splash. This is the single worked example in this repository.

## Run it

From the repository root, run the following commands in order.

```sh
python -B timeline.py query example/scene.json rings
python -B timeline.py plan example/scene.json example/edit.json
python -B timeline.py check example/scene.json example/edit.json --evidence example/observed.json
python -B -m unittest -v test_core
```

The query traces `axe → fall → touch → rings`. The plan moves two timing anchors, four picture cues and four sound cues. At 24 fps and 48 kHz, `12f`, `1/2`, `0.5s` and `24000samples` describe the same delay. The planned picture interval is **[3131, 3353)** in absolute frames. The sound interval including the reserved mix tail is **[6264480, 6557760)** in samples per channel.

To write a separate scene file, run the command below. An existing destination is never overwritten.

```sh
python -B timeline.py commit example/scene.json example/edit.json --out next.json
```

## Agent contract

1. Use `inspect` or `query` to read a scene revision and event IDs. Each event has an absolute time or a single parent with a relative offset. Times use integers or exact strings. Fractional frame rates such as `"24000/1001"` are supported.
2. Send an edit with the current `base` revision and a `shift` map. The [example edit](example/edit.json) changes one value. The planner checks references, cycles, locks, time limits, overlapping edits along a dependency chain and representability on each affected sampling grid.
3. Use the plan to drive your renderer and mixer. Bind IDs to their local clocks and measure their actual output. Intervals are half-open, in absolute ticks. Include appropriate handles for temporal effects.
4. Give `check` the base and target revisions plus the measured integer offsets keyed by cue ID. The response is JSON. Success exits 0. A failed check exits 2 and reports the affected IDs. Try setting `wash` to 0 in a copy of [observed.json](example/observed.json). The check reports 0 observed versus 24000 expected.

The example contains measurements from one local shot with public labels and matching scene revisions. Replaying these measurements tests the checker. It cannot independently verify a video. Measurement quality and coverage depend on the adapter. The film, shot-specific adapters, rendering libraries and encoder are outside this repository.

## 中文说明

CueGraph 是给 AI 和脚本调用的时间计算核心。它在本机读写 JSON，用分数计算时间，按事件之间的关系找出改动范围。上面的命令只需 Python 3.12 标准库。

示例把水中倒影开始倒下的时间推迟半秒。斧声、岸上的树与镜头、字幕、环境底声保持原位，水纹仍比触水早 0.05 秒。修改一处，计划会列出两个时间锚点、四组画面和四组声音的变化。校验会逐项比对八组位移和四项保护记录。

接入自己的作品时，先给事件命名，写明各自跟谁走。绘图和混音程序需要按这些事件读取局部时间，并从实际输出中测量位移。仓库附带一次实测的记录，便于复查判定逻辑。直接运行示例不会生成影片，也不会自动识别视频里的物体。

## License

[MIT](LICENSE).
