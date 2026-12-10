"""논문 릴스 한 편을 만든다 (밤 루틴이 부른다). R = reels/<날짜>/r<번호>.

python reel.py fetch <arXiv번호> R [--videos 0,2]   # 본문(source.txt)·영상(raw/)·영상별 장면표(raw/sheet_v*.jpg)
python reel.py render R                             # reel.json → reel.mp4 (1080x1920, 무음 AAC) + preview.jpg
python reel.py check R                              # 검문. 통과하면 checked.txt, 아니면 이유 출력 후 exit 1
python reel.py upload R                             # 검문 통과본만 GitHub Release에 올리고 uploaded.json을 쓴다

reel.json:
{
 "id": "2612.12289", "title": "<영문 제목>", "page": "<프로젝트 페이지>",
 "hook": ["화면 제목 1줄", "2줄"],                     # 2줄 이내, 줄마다 16자 이내
 "clips": [{"video": "v0.mp4", "start": 3.0, "end": 14.0, "speed": 2, "label": "실제 로봇"}],
 "caption_ig": "...", "caption_threads": "...",
 "facts": [{"ko": "15억", "quote": "1.5B tokens"}]   # 캡션 숫자를 원문과 단위가 달라졌을 때만
}
영상은 git에 넣지 않는다(저장소가 이미 400MB). GitHub Release 자산으로 올리고 그 주소를 Actions가 Buffer에 넘긴다.
"""
import hashlib, html, io, json, os, re, shutil, subprocess, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = "uirim9-star/robot-carousel"
UA = {"User-Agent": "Mozilla/5.0 (robot-carousel)"}
FONT = "C\\:/Windows/Fonts/malgunbd.ttf"   # ffmpeg 필터 안에서는 콜론을 이스케이프한다
YTDLP = shutil.which("yt-dlp") or os.path.expanduser("~/.agent-reach-venv/Scripts/yt-dlp.exe")
W, H = 1080, 1920
BOX_Y, BOX_H = 470, 1000          # 영상 자리. 위 470px은 제목, 아래 450px은 인스타 UI가 덮는 곳이라 비운다
ACCENT = "0xF5C451"
LABELS = ("실제 로봇", "시뮬레이션", "그림")


def run(cmd, cwd=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        sys.exit(f"실패: {' '.join(map(str, cmd))[:300]}\n{r.stderr[-1500:]}")
    return r.stdout


def probe(path):
    out = json.loads(run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:format=duration", "-of", "json", path]))
    s = out["streams"][0]
    return s["width"], s["height"], float(out["format"]["duration"])


def text_of(page_html):
    t = re.sub(r"(?is)<(script|style|annotation|annotation-xml)[^>]*>.*?</\1>", " ", page_html)
    t = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</h\d>|</li>|</tr>", "\n", t)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", t)).strip()


def get(url, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def sheet(video, out):
    """영상에서 8장면을 뽑아 시각(초)을 적은 대조표를 만든다. 루틴이 이걸 보고 구간·실물/시뮬을 고른다."""
    from PIL import Image, ImageDraw, ImageFont
    _, _, dur = probe(video)
    tmp = out + "_f"
    os.makedirs(tmp, exist_ok=True)
    tiles = []
    for i in range(8):
        t = dur * (i + 0.5) / 8
        f = os.path.join(tmp, f"{i}.jpg")
        run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1", "-vf", "scale=480:-2", f])
        tiles.append((t, Image.open(f).convert("RGB")))
    th = max(im.height for _, im in tiles)
    board = Image.new("RGB", (480 * 4, (th + 40) * 2), "white")
    font = ImageFont.truetype("C:/Windows/Fonts/malgunbd.ttf", 26)
    d = ImageDraw.Draw(board)
    for i, (t, im) in enumerate(tiles):
        x, y = (i % 4) * 480, (i // 4) * (th + 40)
        board.paste(im, (x, y + 40))
        d.text((x + 8, y + 4), f"{t:.1f}s / {dur:.1f}s", fill="black", font=font)
    board.save(out, quality=85)
    shutil.rmtree(tmp, ignore_errors=True)


def fetch(pid, R, pick=None):
    cands = {c["id"]: c for c in json.load(io.open(os.path.join(HERE, "data", "paper_cands.json"), encoding="utf-8"))}
    c = cands.get(pid) or sys.exit(f"{pid}: data/paper_cands.json에 없다 — papers.py를 먼저 돌린다")
    os.makedirs(os.path.join(R, "raw"), exist_ok=True)
    try:
        src = text_of(get(f"https://arxiv.org/html/{pid}").decode("utf-8", "replace"))
    except Exception:
        src = ""
    if len(src) < 5000:  # HTML 판이 없는 논문은 초록 페이지만
        src = text_of(get(f"https://arxiv.org/abs/{pid}").decode("utf-8", "replace"))
    io.open(os.path.join(R, "source.txt"), "w", encoding="utf-8").write(src)
    json.dump(c, io.open(os.path.join(R, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    idx = [int(i) for i in pick.split(",")] if pick else range(min(4, len(c["videos"])))
    for i in idx:
        url, out = c["videos"][i], os.path.join(R, "raw", f"v{i}.mp4")
        try:
            if "youtube.com" in url:
                run([YTDLP, "-q", "--no-playlist", "--max-filesize", "300M", "-f",
                     "bv*[height<=1080][ext=mp4]/bv*[height<=1080]/b[height<=1080]", "--recode-video", "mp4",
                     "-o", out, url])
            else:
                io.open(out, "wb").write(get(url, 180))
            sheet(out, os.path.join(R, "raw", f"sheet_v{i}.jpg"))
            w, h, dur = probe(out)
            print(f"v{i}.mp4  {w}x{h}  {dur:.1f}s  ← {url}")
        except SystemExit as e:
            print(f"v{i} 실패: {url}\n{str(e)[:300]}")
        except Exception as e:
            print(f"v{i} 실패: {url} ({e})")
    print(f"본문 {len(src):,}자 → {R}/source.txt · 장면표 {R}/raw/sheet_v*.jpg")


def esc_text(R, name, s):
    io.open(os.path.join(R, name), "w", encoding="utf-8").write(s)
    return name


def label_of(c):
    sp = c.get("speed", 1)
    return c["label"] + (f", {sp:g}배속" if sp != 1 else "")


def render(R):
    r = json.load(io.open(os.path.join(R, "reel.json"), encoding="utf-8"))
    host = re.sub(r"^https?://(www\.)?", "", r["page"]).rstrip("/")
    seg_dir = os.path.join(R, "seg")
    shutil.rmtree(seg_dir, ignore_errors=True)
    os.makedirs(seg_dir)
    base = [f"drawtext=expansion=none:fontfile='{FONT}':textfile={esc_text(R, 'brand.txt', '오늘의 로봇 논문')}:fontsize=36:fontcolor={ACCENT}:x=(w-text_w)/2:y=250"]
    for i, line in enumerate(r["hook"]):
        base.append(f"drawtext=expansion=none:fontfile='{FONT}':textfile={esc_text(R, f'hook{i}.txt', line)}:fontsize=60:fontcolor=white:x=(w-text_w)/2:y={310 + i * 78}")
    credit = esc_text(R, 'credit.txt', '영상: ' + host[:40])
    parts = []
    for k, c in enumerate(r["clips"]):
        sp = float(c.get("speed", 1))
        lab = esc_text(R, f"label{k}.txt", label_of(c))
        w0, h0, _ = probe(os.path.join(R, "raw", c["video"]))
        vh = min(BOX_H, W * h0 // w0) // 2 * 2       # 화면에 깔릴 영상 높이
        y0 = BOX_Y + (BOX_H - vh) // 4               # 가로 영상은 제목 쪽으로 붙인다
        under = [f"drawtext=expansion=none:fontfile='{FONT}':textfile={lab}:fontsize=34:fontcolor=black:box=1:boxcolor={ACCENT}:boxborderw=14:x=(w-text_w)/2:y={y0 + vh + 40}",
                 f"drawtext=expansion=none:fontfile='{FONT}':textfile={credit}:fontsize=30:fontcolor=0xBBBBBB:x=(w-text_w)/2:y={y0 + vh + 110}"]
        vf = (f"[0:v]trim={c['start']}:{c['end']},setpts=(PTS-STARTPTS)/{sp},fps=30,"
              f"scale={W}:{BOX_H}:force_original_aspect_ratio=decrease,setsar=1[v];"
              f"color=c=black:s={W}x{H}:r=30[bg];[bg][v]overlay=(W-w)/2:{y0}:shortest=1,"
              + ",".join(base + under) + "[out]")
        out = os.path.join("seg", f"{k}.mp4")
        run(["ffmpeg", "-y", "-v", "error", "-i", os.path.join("raw", c["video"]), "-filter_complex", vf, "-map", "[out]",
             "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p", "-r", "30", out], cwd=R)
        parts.append(f"file '{k}.mp4'")
    io.open(os.path.join(seg_dir, "list.txt"), "w", encoding="utf-8").write("\n".join(parts) + "\n")
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", os.path.join("seg", "list.txt"),
         "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-shortest", "-c:v", "copy", "-c:a", "aac", "-b:a", "64k",
         "-movflags", "+faststart", "reel.mp4"], cwd=R)
    w, h, dur = probe(os.path.join(R, "reel.mp4"))
    frames = []
    for t in (0.5, dur / 2, max(dur - 1, 0)):
        f = os.path.join(seg_dir, f"p{len(frames)}.jpg")
        run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", os.path.join(R, "reel.mp4"), "-frames:v", "1", "-vf", "scale=432:768", f])
        frames.append(f)
    run(["ffmpeg", "-y", "-v", "error", "-i", frames[0], "-i", frames[1], "-i", frames[2], "-filter_complex", "hstack=3",
         os.path.join(R, "preview.jpg")])
    print(f"reel.mp4 {w}x{h} {dur:.1f}s · 미리보기 {R}/preview.jpg")


def digest(R):
    # 줄바꿈을 맞춘 뒤 잰다: Windows 작업본(CRLF)과 Actions 체크아웃(LF)의 지문이 같아야 한다
    return hashlib.sha256(io.open(os.path.join(R, "reel.json"), "rb").read().replace(b"\r\n", b"\n")).hexdigest()[:16]


def check(R):
    sys.path.insert(0, HERE)
    from check import BANNED, CALQUES, numbers, norm
    errs = []
    r = json.load(io.open(os.path.join(R, "reel.json"), encoding="utf-8"))
    src = io.open(os.path.join(R, "source.txt"), encoding="utf-8").read()
    mp4 = os.path.join(R, "reel.mp4")
    if not os.path.exists(mp4):
        errs.append("reel.mp4 없음 — render 먼저")
    else:
        w, h, dur = probe(mp4)
        if (w, h) != (W, H):
            errs.append(f"해상도 {w}x{h}")
        if not 5 <= dur <= 90:
            errs.append(f"길이 {dur:.1f}s (5~90초)")
    if not 1 <= len(r["hook"]) <= 2 or any(len(x) > 16 for x in r["hook"]):
        errs.append("hook은 2줄 이내, 줄마다 16자 이내")
    for c in r["clips"]:
        if not c["label"].startswith(LABELS):
            errs.append(f"라벨 «{c['label']}»은 {LABELS} 중 하나로 시작해야 한다")
    ig, th = r["caption_ig"], r["caption_threads"]
    if len(ig) > 2200:
        errs.append(f"인스타 캡션 {len(ig)}자 (2200 이하)")
    if len(th) > 500:
        errs.append(f"스레드 글 {len(th)}자 (500 이하)")
    if len(re.findall(r"#\S+", ig)) > 5:
        errs.append("해시태그는 5개까지")
    for need in ("한계", "논문:", "영상 출처:", f"arxiv.org/abs/{r['id']}"):
        if need not in ig:
            errs.append(f"인스타 캡션에 «{need}» 없음")
    for t, name in ((ig, "인스타"), (th, "스레드"), (" ".join(r["hook"]), "화면 제목")):
        for bad in ["—", "·"] + BANNED + CALQUES:
            if bad in t:
                errs.append(f"{name}: «{bad}» 금지")
    ok_nums = numbers(src) | {n for f in r.get("facts", []) if norm(f["quote"]) in norm(src) for n in numbers(f["ko"])}
    body = " ".join(r["hook"]) + " " + ig.split("논문:")[0] + " " + th
    body = re.sub(r"https?://\S+|#\S+|\d+/\d+\]|\d+(?:\.\d+)?배속", " ", body)
    miss = sorted(numbers(body) - ok_nums - {"1", "2", "3", "4", "5", "10", "100"})
    if miss:
        errs.append(f"원문에 없는 숫자: {', '.join(miss)} (단위를 바꿨으면 facts에 원문 문장을)")
    path = os.path.join(R, "checked.txt")
    if errs:
        if os.path.exists(path):
            os.remove(path)
        sys.exit("검문 실패\n- " + "\n- ".join(errs))
    io.open(path, "w", encoding="utf-8").write(digest(R))
    print("검문 통과")


def upload(R):
    ok = os.path.join(R, "checked.txt")
    if not (os.path.exists(ok) and io.open(ok, encoding="utf-8").read().strip() == digest(R)):
        sys.exit("검문 통과 기록이 없거나 그 뒤 reel.json이 바뀌었다 — check 먼저")
    day, name = os.path.basename(os.path.dirname(os.path.abspath(R))), os.path.basename(os.path.abspath(R))
    tag, asset = f"reels-{day}", f"{day}-{name}.mp4"
    shutil.copyfile(os.path.join(R, "reel.mp4"), os.path.join(R, asset))
    if subprocess.run(["gh", "release", "view", tag, "-R", REPO], capture_output=True).returncode:
        run(["gh", "release", "create", tag, "-R", REPO, "--title", tag, "--notes", "오늘의 로봇 논문 릴스 영상 (자동 생성)"])
    run(["gh", "release", "upload", tag, os.path.join(R, asset), "-R", REPO, "--clobber"])
    os.remove(os.path.join(R, asset))
    sha = hashlib.sha256(io.open(os.path.join(R, "reel.mp4"), "rb").read()).hexdigest()
    url = f"https://github.com/{REPO}/releases/download/{tag}/{asset}"
    json.dump({"url": url, "sha256": sha, "digest": digest(R)}, io.open(os.path.join(R, "uploaded.json"), "w", encoding="utf-8"), indent=1)
    pid = json.load(io.open(os.path.join(R, "reel.json"), encoding="utf-8"))["id"]
    io.open(os.path.join(HERE, "data", "used_papers.txt"), "a", encoding="utf-8").write(pid + "\n")
    print(f"올림: {url}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    if a[0] == "fetch":
        fetch(a[1], a[2], a[a.index("--videos") + 1] if "--videos" in a else None)
    else:
        {"render": render, "check": check, "upload": upload}[a[0]](a[1])
