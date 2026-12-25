# Live view and camera

The Measure tab shows what the bench measures now. **Tools > Camera** shows video from a USB camera, if the
workbench has one.

## Live view

| State | What it shows |
| --- | --- |
| Sweep | I-V and P-V curve, point by point. |
| Algorithm run | Operating point and trail on the reference curve, power against time, algorithm, time, duty. |
| Nothing runs | The last result, with the label "Idle". |
| Server does not answer | The last picture, with the label "No data". |

- An automatic session also shows the step now, its number and the next step.
- The reference curve is the one the run was started with. Its peak gives the Pmax and 95 % lines.
- A run without a reference shows the last full sweep in grey, without the Pmax lines. The light can be
  different, so that peak is not a target.
- With no curve at all, the run is drawn alone.
- The page stops all requests while the browser tab is hidden.

## Camera

The server looks for a USB camera with `/sys/class/video4linux`. It ignores the codec and image processor
nodes of the Pi. It needs `ffmpeg`, and the server user must be in the `video` group.
Without a camera **Tools > Camera** says so. It looks for a camera every 30 s.
In `--demo` mode there is no camera.

| Path | Result |
| --- | --- |
| `GET /api/video/status` | `available`, `device`, `streaming`, `clients`, settings, `error`. |
| `GET /api/video/stream` | Multipart MJPEG. `fps` 1 to 10 (4), `width` 160 to 640 (480), `quality` 5 to 31 (24). |
| `GET /api/video/snapshot` | One JPEG. `width` (480), `quality` (12). |

- `plain=1` on the stream gives the same bytes as `application/octet-stream`. The page uses it, because
  Safari gives a script no data for the multipart type.
- `quality` is the ffmpeg scale: a small number is a better picture and more data.
- All viewers share one capture, with the settings of the first viewer. The limit is 4 viewers.
- The capture stops about 2 s after the last viewer leaves.
- After a failure the capture starts again, with a longer wait each time. After 4 failed starts it stops.

## Data use and pause

The default stream is about 180 kbit/s, or 80 MB per hour. A scene with more detail or movement uses more.

- **Pause video** closes the stream. No video data is used. **Take one picture** gets one frame.
- The video starts paused on a cellular or slow link, and when the browser asks to save data.
- Safari and Firefox do not report the link type. There the video starts paused until you press Play once.
  After that it starts by itself, also on a phone network: press Pause before you leave Wi-Fi.
- The video stops in a hidden tab, when you leave **Tools > Camera**, and after 10 minutes ("Still watching?").
- The page keeps your last choice and shows the data received since it opened.
- The live charts also use data while the page is visible: about 100 kbit/s during a run, less when idle.

## Limits

- The capture uses about 25 % of one core of a Pi 400. It runs at low priority (`nice 15`).
  Pause the video during runs when the timing matters.
- The server has no login. Everyone who can open the workbench can see the camera.
