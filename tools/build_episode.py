#!/usr/bin/env python3
"""Build one episode from a spec. Usage (from the repo root):
    python3 tools/build_episode.py episodes/day-NN/episode.json
Writes episodes/day-NN.mp4 and episodes/day-NN/qc.jpg (a contact sheet to look at).
See RUNBOOK.md for the spec format."""
import json, os, re, subprocess, sys, wave
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1920, 24
RECAP, LEAD, MIN_TOTAL = 5.0, 2.0, 60.4
BOLD = "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf"
ITAL = "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf"
ENC = ["-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-ar", "44100", "-ac", "1"]
SIL = ["-f", "lavfi", "-t", "60", "-i", "anullsrc=r=44100:cl=mono"]

def run(a): subprocess.check_call(["ffmpeg", "-y", "-loglevel", "error"] + a)
def dur(p): return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p]))
def has_audio(p): return bool(subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", p]).strip())
def fr(t): return max(1, int(round(t * FPS)))
norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())

def still(out, img, d, zoom, c0, c1, extra=""):
    n = fr(d); z0, z1 = zoom
    z = f"({z0}+({z1}-{z0})*on/{n})"; cx = f"({c0[0]}+({c1[0]}-{c0[0]})*on/{n})"; cy = f"({c0[1]}+({c1[1]}-{c0[1]})*on/{n})"
    vf = (f"scale=2160:3840:force_original_aspect_ratio=increase:flags=lanczos,crop=2160:3840,"
          f"zoompan=z='{z}':x='max(0,min(iw-iw/zoom,{cx}*iw-iw/zoom/2))':y='max(0,min(ih-ih/zoom,{cy}*ih-ih/zoom/2))':d={n}:s={W}x{H}:fps={FPS},setsar=1" + extra)
    run(["-i", img] + SIL + ["-map", "0:v", "-map", "1:a", "-vf", vf, "-frames:v", str(n)] + ENC + ["-t", f"{n/FPS:.4f}", out + ".tmp.mp4"]); os.rename(out + ".tmp.mp4", out)

def clip(out, src, ss, avail, d, crop, audio, extra=""):
    n = fr(d); d = n / FPS
    pf = min(1.35, max(0.85, d / avail)); used = min(avail, d / pf); hold = max(0.0, d - used * pf)
    vf = f"setpts=(PTS-STARTPTS)*{pf:.4f}," + (f"crop={crop}," if crop else "") + f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},setsar=1,fps={FPS}"
    if hold > 0.01: vf += f",tpad=stop_mode=clone:stop_duration={hold + 0.5:.3f}"
    a = ["-ss", f"{ss:.3f}", "-t", f"{used:.3f}", "-i", src]
    if audio and has_audio(src): a += ["-map", "0:v", "-map", "0:a", "-af", f"atempo={1/pf:.4f},aresample=44100,apad"]
    else: a += SIL + ["-map", "0:v", "-map", "1:a"]
    run(a + ["-vf", vf + extra, "-frames:v", str(n)] + ENC + ["-t", f"{d:.4f}", out + ".tmp.mp4"]); os.rename(out + ".tmp.mp4", out)

def textimg(path, specs):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    for txt, font, y, fill, stroke in specs:
        lines, c = [], ""
        for w in txt.split():
            s = (c + " " + w).strip()
            if d.textlength(s, font=font) <= W - 150: c = s
            else: lines.append(c); c = w
        lines.append(c)
        for ln in lines:
            tw = d.textlength(ln, font=font); d.text(((W - tw) / 2, y), ln, font=font, fill=fill, stroke_width=stroke, stroke_fill=(0, 0, 0, 235)); y += int(font.size * 1.28)
    im.save(path)

def main():
    spec_path = sys.argv[1]; spec = json.load(open(spec_path)); work = os.path.dirname(spec_path)
    tmp = os.path.join(work, "_build"); os.makedirs(tmp, exist_ok=True)
    day, series = spec["day"], spec["series"]
    voice = os.path.join(work, spec.get("voice", "voice.mp3")); vd = dur(voice)
    words = json.load(open(os.path.join(work, spec.get("words", "words.json"))))
    segs = spec["segments"]
    # align each segment's text to the word timings
    i = 0; starts = []
    for s in segs:
        target = norm(s["text"]); acc = ""; starts.append(words[i][1] if i < len(words) else vd)
        while acc != target:
            if i >= len(words) or not target.startswith(acc): sys.exit(f"ALIGNMENT FAILED at segment text: {s['text'][:60]!r}. Segment texts joined together must equal the narration exactly.")
            acc += norm(words[i][0]); i += 1
    if i != len(words): sys.exit("ALIGNMENT FAILED: narration has words after the last segment's text.")
    recap = spec.get("recap_from"); R = RECAP if recap else 0.0; V = R + LEAD
    cuts = [R] + [V + s - 0.2 for s in starts[1:]]
    total = max(V + vd + 1.6, MIN_TOTAL); cuts.append(total)
    files = []
    if recap:
        pd_ = dur(recap); out = os.path.join(tmp, "recap.mp4")
        clip(out, recap, max(0, pd_ - 6.6), 5.0, RECAP, None, True); files.append(out)
    for k, s in enumerate(segs):
        d = cuts[k + 1] - cuts[k]; out = os.path.join(tmp, f"seg{k:02d}.mp4"); extra = ""
        if k == len(segs) - 1: extra = f",fade=t=out:st={max(0, d - 1.1):.2f}:d=1.1"
        if s["type"] == "still":
            still(out, s["src"], d, s.get("zoom", [1.0, 1.12]), s.get("from", [0.5, 0.5]), s.get("to", [0.5, 0.45]), extra)
        else:
            ss = float(s.get("ss", 0)); avail = float(s.get("t", dur(s["src"]) - ss - 0.05))
            clip(out, s["src"], ss, avail, d, s.get("crop"), s.get("audio", True), extra)
        files.append(out); print(f"seg {k:02d} {s['type']:5s} {d:5.2f}s  {s['text'][:50]}")
    lst = os.path.join(tmp, "list.txt"); open(lst, "w").write("".join(f"file '{os.path.abspath(f)}'\n" for f in files))
    cut = os.path.join(tmp, "cut.mp4"); run(["-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", cut]); total = dur(cut)
    # captions, one per sentence
    caps, cur = [], []
    for t, a, b in words:
        cur.append((t, a, b))
        if t.rstrip('"”’\'').endswith((".", "?", "!")) or (t.endswith(":") and len(cur) > 4):
            caps.append([" ".join(x[0] for x in cur), cur[0][1] + V - 0.1, cur[-1][2] + V + 0.25]); cur = []
    if cur: caps.append([" ".join(x[0] for x in cur), cur[0][1] + V - 0.1, cur[-1][2] + V + 0.25])
    for j in range(len(caps) - 1):
        if caps[j][2] > caps[j + 1][1]: caps[j][2] = caps[j + 1][1] - 0.02
    f62 = ImageFont.truetype(BOLD, 62); big = ImageFont.truetype(BOLD, 124); it = ImageFont.truetype(ITAL, 64); tagf = ImageFont.truetype(ITAL, 40)
    cream, ember = (250, 242, 228, 255), (232, 156, 96, 255); ov = []
    for j, (t, a, b) in enumerate(caps):
        if t.count('"') == 2: t = t.replace('"', "“", 1).replace('"', "”", 1)
        p = os.path.join(tmp, f"cap{j}.png"); textimg(p, [(t, f62, 1400, cream, 6)]); ov.append((p, a, b))
    p = os.path.join(tmp, "title.png"); textimg(p, [(series.upper(), big, 640, (240, 226, 205, 255), 8), (f"Day {day}", it, 960, ember, 6)]); ov.append((p, R + 0.15, V - 0.1))
    p = os.path.join(tmp, "tag.png"); im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((48, 150), f"{series} · Day {day}", font=tagf, fill=(235, 220, 200, 210), stroke_width=4, stroke_fill=(0, 0, 0, 200)); im.save(p); ov.append((p, V, total - 1.2))
    if recap:
        p = os.path.join(tmp, "prev.png"); im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
        d.rectangle((0, 110, W, 250), fill=(0, 0, 0, 170)); s = f"Previously · Day {day - 1}"; tw = d.textlength(s, font=it)
        d.text(((W - tw) / 2, 142), s, font=it, fill=(240, 226, 205, 255)); im.save(p); ov.append((p, 0.0, R))
    sr = 44100; n = int(total * sr); t = np.arange(n) / sr
    a = 0.085 * np.sin(2*np.pi*55*t) * (0.7 + 0.3*np.sin(2*np.pi*0.07*t)) + 0.05 * np.sin(2*np.pi*82.4*t + 0.4*np.sin(2*np.pi*0.11*t))
    env = np.minimum(1, np.minimum(np.maximum(t - R, 0) / 1.0, (total - t) / 1.2)); a = np.clip(a * env, -1, 1)
    bed = os.path.join(tmp, "bed.wav"); w = wave.open(bed, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes((a * 32000).astype(np.int16).tobytes()); w.close()
    ins, fc = [], "[0:v]null[v0]"
    for j, (p, a_, b_) in enumerate(ov):
        ins += ["-i", p]; fc += f";[v{j}][{j+3}:v]overlay=enable='between(t,{a_:.2f},{b_:.2f})'[v{j+1}]"
    fc += f";[0:a]volume=0.5[c];[1:a]adelay={int(V*1000)},volume=1.5,apad[v];[2:a]volume=1.0[b];[c][v][b]amix=inputs=3:duration=first:normalize=0,alimiter=limit=0.95[m]"
    final = os.path.join(os.path.dirname(work), f"day-{day:02d}.mp4")
    run(["-i", cut, "-i", voice, "-i", bed] + ins + ["-filter_complex", fc, "-map", f"[v{len(ov)}]", "-map", "[m]", "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", final + ".tmp.mp4"]); os.rename(final + ".tmp.mp4", final)
    qc = os.path.join(work, "qc.jpg"); k = 16
    run(["-i", final, "-vf", f"fps={k}/{total:.3f},scale=180:-1,tile={k}x1", "-frames:v", "1", qc])
    for f in os.listdir(tmp): os.remove(os.path.join(tmp, f))
    os.rmdir(tmp)
    print(f"DONE {final}  duration={dur(final):.2f}s  size={os.path.getsize(final)/1e6:.1f}MB  qc={qc}")
main()
