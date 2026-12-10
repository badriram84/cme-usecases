"""Voice-over with edge-tts, one mp3 per narration line, cached by text."""
import asyncio, hashlib, re, subprocess, time
from pathlib import Path
import edge_tts
import imageio_ffmpeg

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


def synth(text, out, voice, rate):
    out = Path(out)
    if out.exists() and out.stat().st_size > 1000:
        return out
    async def go():
        await edge_tts.Communicate(text, voice, rate=rate).save(str(out))
    for attempt in range(6):                 # the service drops connections now and then
        try:
            asyncio.run(go())
            return out
        except Exception:
            if attempt == 5:
                raise
            time.sleep(3 * (attempt + 1))
    return out


def duration(path):
    r = subprocess.run([FFMPEG, "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])


def narrate(spec, scratch):
    """Return {scene_id: [(mp3 path, seconds), ...]} one entry per narration line."""
    v = spec.get("voice", {})
    res = {}
    for s in spec["scenes"]:
        res[s["id"]] = []
        for text in s["lines"]:
            h = hashlib.md5(text.encode()).hexdigest()[:10]
            p = synth(text, Path(scratch) / f"{s['id']}_{h}.mp3", v.get("name", "en-IN-PrabhatNeural"), v.get("rate", "-8%"))
            res[s["id"]].append((p, duration(p)))
    return res
