"""검문·업로드를 마친 논문 릴스 1편을 인스타(릴스)·스레드(영상)에 올린다. GitHub Actions가 하루 10번 부른다.

python publish_reel.py             # 1편 발행 (하루 10편 한도)
python publish_reel.py --dry       # 무엇을 올릴지만 출력
python publish_reel.py --probe     # 가장 최근 영상을 Buffer에 업로드만 해 본다 (게시 안 함, 키 범위 시험)
python publish_reel.py --insights  # 어제 올린 릴스의 성과를 data/reel_stats.jsonl에 한 번 적는다

Buffer 무료 한도가 채널당 30일 1,000요청이라, 1편에 요청 6~7번만 쓰고 성과는 어제 것만 한 번 잰다.
"""
import datetime, glob, io, json, os, sys, urllib.request
import buffer
from reel import digest

HERE = os.path.dirname(os.path.abspath(__file__))
KST = datetime.timezone(datetime.timedelta(hours=9))
PER_DAY = 10


def today():
    return datetime.datetime.now(KST).date()


def posted(on_day):
    n = 0
    for p in glob.glob(os.path.join(HERE, "reels", "*", "*", "posted.json")):
        if json.load(io.open(p, encoding="utf-8"))["posted_at"].startswith(on_day.isoformat()):
            n += 1
    return n


def ready():
    """안 올린 것 중 가장 오래된 것부터. 사흘 넘은 것은 버린다. 업로드 뒤 reel.json이 바뀌었으면 건너뛴다."""
    cut = (today() - datetime.timedelta(days=3)).isoformat()
    out = []
    for R in sorted(glob.glob(os.path.join(HERE, "reels", "*", "r*")), key=lambda p: (os.path.basename(os.path.dirname(p)), int(os.path.basename(p)[1:]))):
        day = os.path.basename(os.path.dirname(R))
        up = os.path.join(R, "uploaded.json")
        if day < cut or not os.path.exists(up) or os.path.exists(os.path.join(R, "posted.json")) or os.path.exists(os.path.join(R, "SKIP.txt")):
            continue
        if json.load(io.open(up, encoding="utf-8"))["digest"] != digest(R):
            print(f"{day}/{os.path.basename(R)}: 업로드 뒤 reel.json이 바뀜 — 건너뜀")
            continue
        out.append(R)
    return out


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def direct(url):
    """GitHub Release 주소는 302로 서명된 직링크로 넘어간다. Buffer에는 그 직링크(몇 분 유효)를 바로 넘긴다."""
    try:
        urllib.request.build_opener(_NoRedirect).open(urllib.request.Request(url, method="HEAD"), timeout=30)
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            return e.headers["Location"]
        raise
    return url


def send(R, probe=False):
    r = json.load(io.open(os.path.join(R, "reel.json"), encoding="utf-8"))
    url = json.load(io.open(os.path.join(R, "uploaded.json"), encoding="utf-8"))["url"]
    org, chans = buffer.find()
    if not chans:
        sys.exit("Buffer에 인스타·스레드 채널이 없다")
    aid = buffer.upload_url(direct(url), os.path.basename(url), org)
    buffer.wait_asset(aid, org)
    print(f"Buffer 영상 준비됨: {aid}")
    if probe:
        return
    result, errors = {}, []
    caps = {"instagram": r["caption_ig"], "threads": r["caption_threads"]}
    for service, cid in chans.items():
        try:
            result[f"buffer_{service}"] = buffer.create(cid, service, caps[service], video_id=aid)
            print(f"{service} 발행(Buffer): {result[f'buffer_{service}']}")
        except Exception as e:
            errors.append(f"{service}: {e}")
    if result:
        with io.open(os.path.join(R, "posted.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"posted_at": datetime.datetime.now(KST).isoformat(timespec="seconds"), **result}, f, indent=1)
    if errors:
        sys.exit("\n".join(errors))


def insights():
    yday = (today() - datetime.timedelta(days=1)).isoformat()
    now = datetime.datetime.now(KST).isoformat(timespec="seconds")
    rows = []
    for p in glob.glob(os.path.join(HERE, "reels", "*", "*", "posted.json")):
        meta = json.load(io.open(p, encoding="utf-8"))
        if not meta["posted_at"].startswith(yday):
            continue
        R = os.path.dirname(p)
        tag = f"{os.path.basename(os.path.dirname(R))}/{os.path.basename(R)}"
        for k, pid in meta.items():
            if k.startswith("buffer_"):
                try:
                    rows.append({"at": now, "reel": tag, "on": k[7:], **buffer.metrics(pid)})
                except Exception as e:
                    print(f"{tag} 성과 조회 실패: {e}")
    with io.open(os.path.join(HERE, "data", "reel_stats.jsonl"), "a", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"릴스 성과 {len(rows)}줄 기록")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--insights" in sys.argv:
        insights()
    elif "--probe" in sys.argv:
        ups = sorted(glob.glob(os.path.join(HERE, "reels", "*", "r*", "uploaded.json")))
        ups or sys.exit("올린 영상이 없다")
        send(os.path.dirname(ups[-1]), probe=True)
    else:
        if posted(today()) >= PER_DAY:
            sys.exit(print(f"오늘은 이미 {PER_DAY}편을 올렸다") or 0)
        q = ready()
        if not q:
            sys.exit(print("올릴 릴스가 없다") or 0)
        if "--dry" in sys.argv:
            print(f"[dry] 다음 차례 {len(q)}편 중 첫째: {q[0]}")
        else:
            send(q[0])
