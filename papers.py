"""arXiv 로봇 논문 중 프로젝트 페이지에 영상이 있는 것만 후보로 모은다 (밤 루틴 1단계).

python papers.py    # 오늘 발표된 cs.RO 논문 → data/paper_cands.json, 후보 목록 출력

이미 쓴 논문은 data/used_papers.txt(arXiv 번호 한 줄씩)에서 뺀다.
"""
import html, io, json, os, re, sys, urllib.parse, urllib.request
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data", "paper_cands.json")
USED = os.path.join(HERE, "data", "used_papers.txt")
UA = {"User-Agent": "Mozilla/5.0 (robot-carousel)"}
NS = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
SKIP_HOST = ("arxiv.org", "doi.org", "github.com", "huggingface.co", "creativecommons.org", "x.com", "twitter.com")
VIDEO_EXT = (".mp4", ".webm", ".mov", ".m4v")


def get(url, timeout=30):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def links(text):
    return [u.rstrip(".,);]") for u in re.findall(r"https?://[^\s<>\"'}]+", text or "")]


def youtube(u):
    m = re.search(r"(?:youtube\.com/(?:watch\?v=|embed/|shorts/)|youtu\.be/)([\w-]{11})", u)
    return f"https://www.youtube.com/watch?v={m.group(1)}" if m else None


def page_candidates(abs_text, comment, html_url):
    """초록·코멘트에 적힌 링크를 먼저, 없으면 arXiv HTML 본문 앞부분의 링크를 본다."""
    urls = links(abs_text) + links(comment)
    if not any(not urllib.parse.urlparse(u).netloc.endswith(SKIP_HOST) for u in urls):
        try:
            head = get(html_url)[:80000]  # 논문 본문의 링크(ltx_href)만. 머리말의 typekit css 같은 것은 뺀다
            urls += [html.unescape(u) for u in re.findall(r'<a[^>]*class="[^"]*ltx_href[^"]*"[^>]*href="(https?://[^"]+)"', head)]
            urls += [html.unescape(u) for u in re.findall(r'<a[^>]*href="(https?://[^"]+)"[^>]*class="[^"]*ltx_href', head)]
        except Exception:
            pass
    pages, vids = [], []
    for u in urls:
        if youtube(u):
            vids.append(youtube(u))
        elif (not urllib.parse.urlparse(u).netloc.endswith(SKIP_HOST) and u not in pages
              and not urllib.parse.urlparse(u).path.lower().endswith((".css", ".js", ".png", ".jpg", ".pdf", ".svg"))):
            pages.append(u)
    return pages[:3], vids


def videos_on(page):
    """프로젝트 페이지 HTML에서 영상 주소를 찾는다: <video>/<source> src, .mp4 링크, 유튜브 embed."""
    body = get(page)
    found = []
    for u in re.findall(r'(?:src|href|data-src)\s*=\s*["\']([^"\']+)["\']', body):
        u = html.unescape(u.strip())
        full = urllib.parse.urljoin(page, u)
        if youtube(full):
            full = youtube(full)
        elif not urllib.parse.urlparse(full).path.lower().endswith(VIDEO_EXT):
            continue
        if full not in found:
            found.append(full)
    return found


def collect():
    """arXiv 일일 RSS(cs.RO)의 새 논문. API(export.arxiv.org)는 429로 자주 막혀서 RSS를 쓴다(2026-12-10).
    RSS에는 그날 발표분만 있으므로 밤 루틴이 매일 돈다. 교차 등록(cross)도 포함, 수정판(replace)은 뺀다."""
    root = ET.fromstring(get("https://rss.arxiv.org/rss/cs.RO", 60))
    used = set(io.open(USED, encoding="utf-8").read().split()) if os.path.exists(USED) else set()
    out = []
    for e in root.iter("item"):
        pid = e.find("link").text.rsplit("/", 1)[-1].split("v")[0]
        desc = e.find("description").text or ""
        kind = (e.find("x:announce_type", NS).text or "") if e.find("x:announce_type", NS) is not None else ""
        if pid in used or kind.startswith("replace"):
            continue
        title = " ".join(e.find("title").text.split())
        summary = " ".join(desc.split("Abstract:", 1)[-1].split())
        published = e.find("pubDate").text
        comment = ""
        pages, vids = page_candidates(summary, comment, f"https://arxiv.org/html/{pid}")
        for p in pages:
            try:
                vids += [v for v in videos_on(p) if v not in vids]
            except Exception:
                continue
        if not vids:
            continue
        creators = e.find("{http://purl.org/dc/elements/1.1/}creator")
        out.append({"id": pid, "title": title, "published": published, "pages": pages, "videos": vids[:12],
                    "authors": creators.text if creators is not None else "", "summary": summary})
    # 주말·휴일엔 RSS가 비거나 같은 날 것이 다시 온다. 하루 10편을 채우려고 지난 후보 중 안 쓴 것을 뒤에 이어 둔다(최근 60편).
    if os.path.exists(OUT):
        have = {c["id"] for c in out}
        old = json.load(io.open(OUT, encoding="utf-8"))
        out += [c for c in old if c["id"] not in have and c["id"] not in used][:max(0, 60 - len(out))]
    with io.open(OUT, "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    cands = collect()
    print(f"영상 있는 후보 {len(cands)}편 → data/paper_cands.json")
    for c in cands:
        print(f"- {c['id']} | {c['title'][:90]} | 영상 {len(c['videos'])} | {c['pages'][0] if c['pages'] else '(유튜브만)'}")
