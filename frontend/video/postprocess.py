"""Edit the raw demo recording: speed up only the logged computation waits 4× (labelled on
screen), keep everything else at real speed, and encode H.264 MP4.

    ../backend/.venv/bin/python video/postprocess.py      # needs imageio-ffmpeg (dev only)
"""
import json
import pathlib
import subprocess

import imageio_ffmpeg

DEMO = pathlib.Path(__file__).resolve().parents[2] / "docs" / "demo"
RAW, OUT = DEMO / "forge-demo.webm", DEMO / "forge-demo.mp4"
SPEED = 4.0
FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"

ff = imageio_ffmpeg.get_ffmpeg_exe()
probe = subprocess.run([ff, "-i", str(RAW)], capture_output=True, text=True).stderr
h, m, s = probe.split("Duration: ")[1].split(",")[0].split(":")
dur = int(h) * 3600 + int(m) * 60 + float(s)

waits = [w for w in json.loads((DEMO / "waits.json").read_text()) if w["end"] - w["start"] > 3]
segs, t = [], 0.0
for w in waits:  # keep ~1 s of each wait at real speed on both sides
    a, b = w["start"] + 1.0, w["end"] - 0.5
    if a > t:
        segs.append((t, a, 1.0))
    segs.append((a, b, SPEED))
    t = b
segs.append((t, dur, 1.0))

parts, labels = [], []
for i, (a, b, sp) in enumerate(segs):
    f = f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=(PTS-STARTPTS)/{sp}"
    if sp != 1.0:
        f += (f",drawtext=fontfile={FONT}:text='▶▶ {sp:g}× speed — real computation':x=w-tw-28:y=h-th-26:"
              "fontsize=26:fontcolor=white:box=1:boxcolor=0xff6b2c@0.85:boxborderw=12")
    parts.append(f + f"[v{i}]")
    labels.append(f"[v{i}]")
graph = ";".join(parts) + ";" + "".join(labels) + f"concat=n={len(segs)}:v=1:a=0[out]"
subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-i", str(RAW), "-filter_complex", graph,
                "-map", "[out]", "-c:v", "libx264", "-preset", "slow", "-crf", "22", "-pix_fmt", "yuv420p",
                "-movflags", "+faststart", str(OUT)], check=True)
saved = sum((b - a) * (1 - 1 / sp) for a, b, sp in segs)
print(f"{OUT.name}: {dur - saved:.0f} s (from {dur:.0f} s; {len(waits)} waits sped up {SPEED:g}×)")
