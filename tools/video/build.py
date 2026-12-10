"""python -m tools.video.build uc1|uc5 [--only id,id] [--cards-only]  ->  videos/<name>_draft.mp4 + contact sheet."""
import argparse, json, shutil
from pathlib import Path
from . import specs, cards, tts, assemble as A

ROOT = Path(__file__).resolve().parents[2]
PAD = 0.6
FLASH_EACH = 2.0


def card_seconds(s, line_secs):
    n = sum(line_secs) + PAD
    return max(n, FLASH_EACH * len(s["flashes"])) if s["type"] == "flash" else n


def shift(t, cuts):
    """Map a raw-recording time to the cut timeline."""
    return t - sum(min(b, t) - a for a, b in cuts if t > a)


def do_browser(s, nar, work, headless, hosts):
    from . import capture
    raws = work / "raw" / s["id"]
    shutil.rmtree(raws, ignore_errors=True)
    ls = [d for _, d in nar]
    s = dict(s, steps=[dict(st, url=st["url"].format(**hosts)) if "url" in st else st for st in s["steps"]])
    r = capture.run_scene(s, ROOT / "scratch" / "video_profile", raws, ls, headless=headless)
    if r["error"] or not r["raw"]:
        return None, r["error"] or "no video"
    starts = [max(0.0, shift(t, r["cuts"])) for t in r["says"]]
    while len(starts) < len(ls):                       # lines without a say step follow the previous line
        starts.append((starts[-1] + ls[len(starts) - 1] + 0.4) if starts else 0.5)
    kept = r["seconds"] - sum(b - a for a, b in r["cuts"])
    secs = max(kept + 0.5, starts[-1] + ls[-1] + PAD)
    clip = work / f"{s['id']}.mp4"
    A.browser_clip(r["raw"], secs, clip, r["cuts"])
    meta = {"secs": secs, "starts": starts}
    (work / f"{s['id']}.rec.json").write_text(json.dumps(meta))
    return meta, None


def build(name, only=None, cards_only=False, headless=False):
    spec = specs.load(name)
    work = ROOT / "scratch" / "video" / name
    work.mkdir(parents=True, exist_ok=True)
    out_dir = ROOT / "videos"
    out_dir.mkdir(exist_ok=True)
    narr = tts.narrate(spec, work)
    audio, clips, stills, report = [], [], [], []
    for s in spec["scenes"]:
        nar = narr[s["id"]]
        clip, rec = work / f"{s['id']}.mp4", work / f"{s['id']}.rec.json"
        if s["type"] == "browser":
            if cards_only:
                continue
            have = clip.exists() and rec.exists()
            if only and s["id"] not in only and not have:
                continue
            if (only and s["id"] in only) or not have:
                for _try in range(s.get("attempts", 1)):
                    meta, err = do_browser(s, nar, work, headless, spec.get("hosts", {}))
                    if not err:
                        break
                    print("attempt", _try + 1, "failed:", err[:120], flush=True)
                if err:
                    report.append((s["id"], "STOPPED: " + err))
                    print("STOPPED", s["id"], err, flush=True)
                    continue
            meta = json.loads(rec.read_text())
            starts, secs = meta["starts"], meta["secs"]
        else:
            secs = card_seconds(s, [d for _, d in nar])
            starts = [0.0]
            if not clip.exists() or (only and s["id"] in only) or not only:
                A.cards_clip(cards.render_scene(s), secs, clip)
        a = work / f"{s['id']}.a.m4a"
        A.scene_audio([m for m, _ in nar], starts, A.clip_len(clip), a)
        audio.append(a)
        clips.append(clip)
        st = work / f"{s['id']}.png"
        A.still(clip, A.clip_len(clip) * (0.8 if s["type"] == "browser" else 0.5), st)
        stills.append(st)
        report.append((s["id"], f"{A.clip_len(clip):.1f}s"))
    base = f"{spec['name']}_draft"
    A.join(clips, work / "joined.mp4")
    A.narration_track(audio, work / "narration.m4a")
    final = out_dir / f"{base}.mp4"
    A.mux(work / "joined.mp4", work / "narration.m4a", final)
    A.contact_sheet(stills, out_dir / f"{base}_contact.png")
    return final, report


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--only", default="")
    ap.add_argument("--cards-only", action="store_true")
    ap.add_argument("--headless", action="store_true")
    a = ap.parse_args()
    f, rep = build(a.name, set(filter(None, a.only.split(","))), a.cards_only, a.headless)
    print(f)
    for r in rep:
        print(*r)
