"""Buffer GraphQL API로 인스타·스레드에 올리고 성과를 읽는다. Meta 개발자 앱 없이 쓰는 경로다.

python buffer.py --channels   # 연결된 채널 확인 (키가 맞는지 시험)

키는 환경변수 BUFFER_API_KEY에서만 읽는다. 무료 플랜: 키 1개, 하루 요청 250회.
"""
import json, os, sys, urllib.error, urllib.request

API = "https://api.buffer.com"
SERVICES = ("instagram", "threads")


def gql(query, **variables):
    key = os.environ["BUFFER_API_KEY"].strip("﻿ \r\n")  # 시크릿이 BOM 붙은 채 등록돼 헤더 인코딩에서 죽었다(10/24·25)
    req = urllib.request.Request(API, data=json.dumps({"query": query, "variables": variables}).encode(), headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            d = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Buffer {e.code}: {e.read().decode()[:300]}") from None
    if d.get("errors"):
        raise RuntimeError(f"Buffer: {d['errors'][0].get('message')}")
    return d["data"]


def channels():
    """{'instagram': 채널id, 'threads': 채널id}. config.json의 channels에 적힌 계정 이름만 쓴다 —
    같은 Buffer에 다른 용도의 계정(vibe_bizmaker 등)이 함께 연결돼 있어서다."""
    return find()[1]


def find():
    """(채널이 든 조직 id, {'instagram': 채널id, ...}). 영상 업로드에 조직 id가 필요하다."""
    want = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8"))["channels"]
    out, org_id = {}, None
    for org in gql("query { account { organizations { id } } }")["account"]["organizations"]:
        for c in gql("query($o: OrganizationId!) { channels(input: {organizationId: $o}) { id name service } }",
                     o=org["id"])["channels"]:
            if c["service"] in SERVICES and c["name"] == want.get(c["service"]):
                out.setdefault(c["service"], c["id"])
                org_id = org_id or org["id"]
    return org_id, out


def upload_url(url, name, org_id):
    """공개 주소의 영상을 Buffer 저장소로 가져오게 하고 asset id를 돌려준다 (키에 assets:write 범위가 필요하다).
    developers.buffer.com/guides/hosting-media.html «Upload from a URL»: 200 = 도착, 202 = 아직 받는 중."""
    key = os.environ["BUFFER_API_KEY"].strip("\ufeff \r\n")
    req = urllib.request.Request("https://uploads.buffer.com/uploads/url", method="POST",
                                 data=json.dumps({"url": url, "metadata": {"name": name, "organizationId": org_id}}).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Prefer": "wait=30"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.loads(r.read())["id"]
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Buffer 업로드 {e.code}: {e.read().decode()[:300]}") from None


def wait_asset(asset_id, org_id):
    """asset이 ready가 될 때까지 5초부터 두 배씩, 최대 60초 간격으로 묻는다 (문서의 권장 간격)."""
    import time
    delay = 5
    for _ in range(8):
        time.sleep(delay)
        edges = gql(f'query {{ assets(input: {{organizationId: "{org_id}", ids: ["{asset_id}"]}}) '
                    '{ edges { node { id status } } } }')["assets"]["edges"]
        st = edges[0]["node"]["status"] if edges else "missing"
        if st == "ready":
            return
        if st in ("failed", "missing"):
            raise RuntimeError(f"Buffer asset {asset_id}: {st}")
        delay = min(delay * 2, 60)
    raise RuntimeError(f"Buffer asset {asset_id}: 시간 안에 준비되지 않음")


def create(channel_id, service, text, urls=(), video_id=None):
    """이미지 여러 장 = 캐러셀(인스타는 type을 post로 두면 여러 장이 캐러셀이 된다 — carousel 값은 거부됨).
    video_id를 주면 영상 한 편(인스타는 릴스). 바로 발행(shareNow)한다 — 예약은 Actions의 cron이 맡는다."""
    assets = [{"video": {"id": video_id}}] if video_id else [{"image": {"url": u}} for u in urls]
    inp = {"channelId": channel_id, "text": text, "mode": "shareNow", "schedulingType": "automatic",
           "needsApproval": False, "assets": assets}
    if service == "instagram":  # AI가 쓴 글이라 인스타 «AI 정보» 표시를 켠다
        inp["metadata"] = {"instagram": {"type": "reel" if video_id else "post", "shouldShareToFeed": True, "isAiGenerated": True}}
    d = gql("""mutation($i: CreatePostInput!) { createPost(input: $i) {
              ... on PostActionSuccess { post { id } }
              ... on MutationError { message } } }""", i=inp)["createPost"]
    if "message" in d:
        raise RuntimeError(f"Buffer {service}: {d['message']}")
    return d["post"]["id"]


def metrics(post_id):
    """글 하나의 지표를 review.py가 쓰는 이름으로 바꿔 돌려준다."""
    p = gql("query($id: PostId!) { post(input: {id: $id}) { status externalLink metrics { type name value } } }",
            id=post_id)["post"]
    names = {"reach": "reach", "likes": "likes", "comments": "comments", "saves": "saved", "saved": "saved",
             "shares": "shares", "views": "views", "impressions": "views", "replies": "replies", "reposts": "reposts"}
    row = {"status": p.get("status"), "link": p.get("externalLink")}
    for m in p.get("metrics") or []:
        key = names.get(str(m.get("type") or m.get("name")).lower())
        if key:
            row[key] = m["value"]
    return row


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--channels" in sys.argv:
        print(channels() or "인스타·스레드 채널이 연결돼 있지 않다")
