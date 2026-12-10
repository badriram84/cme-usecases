"""ffmpeg assembly: one encoded file per scene (1920x1080, 30 fps, h264), concat with -c copy, then add narration with -c:v copy."""
import subprocess
from pathlib import Path
import imageio_ffmpeg

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
ENC = ["-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", "30"]
VF = "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,fps=30"


def run(args):
    r = subprocess.run([FFMPEG, "-y", "-loglevel", "error", *map(str, args)], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr[-800:])


def cards_clip(images, seconds, out):
    """Still cards, equal share of `seconds`, short fade in on each."""
    out = Path(out)
    parts = []
    per = seconds / len(images)
    for i, im in enumerate(images):
        png = out.with_suffix(f".{i}.png")
        im.save(png)
        part = out.with_suffix(f".{i}.mp4")
        run(["-loop", 1, "-t", f"{per:.3f}", "-i", png, "-vf", f"fade=t=in:st=0:d=0.35,{VF}", *ENC, "-an", part])
        parts.append(part)
    if len(parts) == 1:
        parts[0].replace(out)
    else:
        lst = out.with_suffix(".txt")
        lst.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in parts))
        run(["-f", "concat", "-safe", 0, "-i", lst, "-c", "copy", out])
    return out


def browser_clip(raw, seconds, out, cuts=()):
    """Re-encode a Playwright recording; drop `cuts` (start, end) intervals; hold the last frame up to `seconds`."""
    keep, t = [], 0.0
    for a, b in sorted(cuts):
        if a > t:
            keep.append((t, a))
        t = max(t, b)
    keep.append((t, None))
    sel = "+".join(f"between(t,{a:.3f},{b:.3f})" if b else f"gte(t,{a:.3f})" for a, b in keep)
    vf = f"select='{sel}',setpts=N/FRAME_RATE/TB,{VF},tpad=stop_mode=clone:stop_duration=60"
    run(["-i", raw, "-vf", vf, "-t", f"{seconds:.3f}", *ENC, "-an", out])
    return out


def clip_len(path):
    r = subprocess.run([FFMPEG, "-i", str(path)], capture_output=True, text=True)
    import re
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])


def join(clips, out):
    lst = Path(out).with_suffix(".list.txt")
    lst.write_text("".join(f"file '{Path(c).resolve().as_posix()}'\n" for c in clips))
    run(["-f", "concat", "-safe", 0, "-i", lst, "-c", "copy", out])


def scene_audio(lines, starts, secs, out):
    """lines: [mp3]; starts: seconds each line begins in the scene; padded with silence to `secs`."""
    args, fl = [], []
    for i, (m, st) in enumerate(zip(lines, starts)):
        args += ["-i", m]
        fl.append(f"[{i}:a]adelay={int(st * 1000)}|{int(st * 1000)}[a{i}]")
    mix = "".join(f"[a{i}]" for i in range(len(lines)))
    fl.append(f"{mix}amix=inputs={len(lines)}:normalize=0,apad=whole_dur={secs:.3f}[o]" if len(lines) > 1 else f"[a0]apad=whole_dur={secs:.3f}[o]")
    run([*args, "-filter_complex", ";".join(fl), "-map", "[o]", "-t", f"{secs:.3f}", "-ar", 44100, "-ac", 1, "-c:a", "aac", "-b:a", "128k", out])


def narration_track(parts, out):
    lst = Path(out).with_suffix(".alist.txt")
    lst.write_text("".join(f"file '{Path(p).resolve().as_posix()}'\n" for p in parts))
    run(["-f", "concat", "-safe", 0, "-i", lst, "-c", "copy", out])


def mux(video, audio, out):
    tmp = Path(str(out) + ".part.mp4")
    run(["-i", video, "-i", audio, "-c:v", "copy", "-c:a", "copy", "-shortest", tmp])
    tmp.replace(out)


def contact_sheet(stills, out, cols=4):
    from PIL import Image
    tw, th = 480, 270
    rows = (len(stills) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tw, rows * th), (0, 0, 0))
    for i, p in enumerate(stills):
        sheet.paste(Image.open(p).resize((tw, th)), ((i % cols) * tw, (i // cols) * th))
    sheet.save(out)


def still(clip, at, out):
    run(["-ss", f"{at:.2f}", "-i", clip, "-frames:v", 1, out])
