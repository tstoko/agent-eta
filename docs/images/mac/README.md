# Pictures of the Mac pill

Each picture shows one state, closed and open, on a light and a dark background. They are drawn by the app itself from
made-up boards, so they carry the label "demo". To draw them again:

```bash
swift run --package-path apps/mac --scratch-path "$HOME/Library/Caches/agent-eta/swift-pill" EtaPill --pictures docs/images/mac
```

| File | State |
|---|---|
| `busy.png` | five pieces of work: a range, no upper end, hours, longer than usual |
| `many.png` | more than six rows scroll; rows of the same name have their start time |
| `learning.png` | no comparable history yet |
| `asking.png` | something waits for an answer |
| `quiet.png` | no sign for 30 minutes or more, not counted |
| `finished.png`, `failed.png` | for four seconds after something ends |
| `idle.png` | nothing is running |
| `starting.png`, `unreachable.png` | no answer from the server yet, or not any more |

## Measured

Release build, macOS 26, Apple silicon, 8 GB, 2026-12-25; processor time over 30 s from `ps`, memory from `footprint`.

| State | CPU | Memory |
|---|---|---|
| connected to a real server, nothing running, closed | 0.00 % | 17 MB |
| demo with 5 rows, closed | 0.00 % | 11 MB |
| demo with 5 rows, open | 0.33 % | 15 MB |
