"""어드민 RAG·검증 자료 수집기 (2026-11-23).

고객 쪽 수집 봇(dataset_crawler.py)과 같은 원칙을 따른다.
- 승인(approval)·라이선스 검토(license_review)가 approved 인 출처만 받는다.
- GitHub 파일은 40자리 커밋, 위키문헌은 판 번호(oldid)로 고정한다.
- HTML 페이지는 robots.txt 허용을 다시 확인하고, HTTPS·허용 호스트만 받는다.
- 원본은 data/admin/raw/, 정규화한 RAG 문단은 data/rag/admin/public_policy.json 에 쓴다.

실행 (저장소 루트):
    python scripts/collection/admin_collector.py            # 계획만 출력
    python scripts/collection/admin_collector.py --execute  # 실제 수집·정규화
"""

import argparse
import hashlib
import html
import json
import re
import socket
import sys
import urllib.parse
import urllib.request
import urllib.robotparser
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "data" / "admin" / "sources" / "approved_sources.json"
RAW = ROOT / "data" / "admin" / "raw"
LOG = ROOT / "data" / "admin" / "sources" / "collection_log.json"
OUT = ROOT / "data" / "rag" / "admin" / "public_policy.json"
UA = "buildwise-collector/0.1 (SKN35 final project; admin RAG)"
ALLOWED_HOSTS = {
    "ko.wikisource.org",
    "raw.githubusercontent.com",
    "semiconductor.samsung.com",
}
MAX_CHUNK = 650
socket.setdefaulttimeout(20)


def fetch(url: str, max_bytes: int = 2_000_000) -> bytes:
    host = urllib.parse.urlsplit(url).hostname
    if not url.startswith("https://") or host not in ALLOWED_HOSTS:
        raise ValueError(f"허용되지 않은 주소: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(request) as response:
        final = urllib.parse.urlsplit(response.geturl()).hostname
        if final not in ALLOWED_HOSTS:
            raise ValueError(f"허용되지 않은 리디렉션: {response.geturl()}")
        data = response.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"파일이 너무 큽니다: {url}")
    return data


def robots_allowed(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    parser = urllib.robotparser.RobotFileParser(
        f"{parts.scheme}://{parts.netloc}/robots.txt"
    )
    parser.read()
    return parser.can_fetch(UA, url)


# ---------- 위키문헌 법령 ----------


def wikitext(revision: int) -> str:
    query = urllib.parse.urlencode(
        {
            "action": "query",
            "prop": "revisions",
            "revids": revision,
            "rvprop": "ids|content",
            "rvslots": "main",
            "format": "json",
        }
    )
    data = json.loads(fetch(f"https://ko.wikisource.org/w/api.php?{query}"))
    page = next(iter(data["query"]["pages"].values()))
    found = page["revisions"][0]
    if found["revid"] != revision:
        raise ValueError(f"판 번호 불일치: {found['revid']} != {revision}")
    return found["slots"]["main"]["*"]


def clean_wiki(text: str) -> str:
    text = re.sub(r"<ref[^>]*>.*?</ref>|<ref[^/]*/>", "", text, flags=re.DOTALL)
    for _ in range(3):
        text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    text = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"'''?|<[^>]+>|^[:*#]+", "", text, flags=re.MULTILINE)
    text = html.unescape(text)
    return re.sub(r"[ \t]+", " ", text)


ARTICLE = re.compile(r"(제\d+조(?:의\d+)?\s*\(([^)]{1,30})\))")


def split_articles(text: str) -> list[tuple[str, str, str]]:
    """(조 번호+제목, 제목, 본문) 목록. 부칙의 같은 제목 조문은 앞의 본칙만 남긴다."""
    parts = ARTICLE.split(clean_wiki(text))
    found, seen = [], set()
    for i in range(1, len(parts) - 2, 3):
        heading, title, body = parts[i], parts[i + 1], parts[i + 2]
        body = re.sub(r"\n{2,}", "\n", body).strip()
        if title in seen or not body:
            continue
        seen.add(title)
        found.append((heading.strip(), title.strip(), body))
    return found


def chunk_text(text: str, limit: int = MAX_CHUNK) -> list[str]:
    pieces = re.split(r"(?=[①②③④⑤⑥⑦⑧⑨⑩⑪⑫])|\n", text)
    chunks, current = [], ""
    for piece in (p.strip() for p in pieces):
        if not piece:
            continue
        if current and len(current) + len(piece) + 1 > limit:
            chunks.append(current)
            current = piece
        else:
            current = f"{current} {piece}".strip()
    if current:
        chunks.append(current)
    return [c[: limit * 2] for c in chunks]


def law_rows(source: dict, text: str) -> list[dict]:
    keep = set(source["keep_articles"])
    rows = []
    for heading, title, body in split_articles(text):
        if title not in keep:
            continue
        for n, chunk in enumerate(chunk_text(body), 1):
            rows.append(
                {
                    "chunk_key": f"{source['id']}:{heading.split('(')[0].strip()}:{n}",
                    "title": f"{source['title']} {heading}",
                    "url": source["url"],
                    "text": f"{heading} {chunk}",
                    "publisher": source["publisher"],
                    "topic": title,
                    "source_id": source["id"],
                }
            )
    missing = keep - {r["topic"] for r in rows}
    if missing:
        print(f"  ! {source['id']}: 찾지 못한 조문 {sorted(missing)}")
    return rows


# ---------- HTML 지원 문서 ----------


class _Text(HTMLParser):
    BLOCK = frozenset(
        {"p", "li", "h1", "h2", "h3", "h4", "td", "th", "div", "section", "br"}
    )

    def __init__(self):
        super().__init__()
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "svg", "nav", "footer", "header"}:
            self.skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if (
            tag in {"script", "style", "noscript", "svg", "nav", "footer", "header"}
            and self.skip
        ):
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def page_rows(source: dict, raw: bytes) -> list[dict]:
    parser = _Text()
    parser.feed(raw.decode("utf-8", "ignore"))
    lines = [
        re.sub(r"\s+", " ", line).strip() for line in "".join(parser.parts).split("\n")
    ]
    words = [k.lower() for k in source["keywords"]]
    useful, seen = [], set()
    for line in lines:
        if len(line) < 40 or line in seen:
            continue
        if any(w in line.lower() for w in words):
            useful.append(line)
            seen.add(line)
    rows = []
    for n, chunk in enumerate(chunk_text("\n".join(useful)), 1):
        rows.append(
            {
                "chunk_key": f"{source['id']}:{n}",
                "title": source["title"],
                "url": source["url"],
                "text": chunk,
                "publisher": source["publisher"],
                "topic": "warranty",
                "source_id": source["id"],
            }
        )
    return rows


def main() -> int:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument("--execute", action="store_true", help="실제로 내려받고 정규화")
    options = args.parse_args()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    approved = [
        s
        for s in manifest["sources"]
        if s.get("approval") == "approved" and s.get("license_review") == "approved"
    ]
    for source in approved:
        print(f"- {source['id']:24} {source['kind']:20} {source['url']}")
    if not options.execute:
        print("계획만 출력했습니다. 실제 수집은 --execute 를 붙이세요.")
        return 0

    RAW.mkdir(parents=True, exist_ok=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    log, rag_rows = [], []
    for source in approved:
        kind = source["kind"]
        if kind == "wikisource_revision":
            text = wikitext(source["revision"])
            raw = text.encode("utf-8")
            target = RAW / f"{source['id']}.wikitext"
            rows = law_rows(source, text)
        elif kind == "html_page":
            if not robots_allowed(source["url"]):
                print(f"  ! {source['id']}: robots.txt 비허용으로 건너뜀")
                continue
            raw = fetch(source["url"])
            target = RAW / f"{source['id']}.html"
            rows = page_rows(source, raw)
        elif kind == "github_file":
            if not re.fullmatch(r"[0-9a-f]{40}", source["commit"]):
                raise ValueError("GitHub 파일은 40자리 커밋으로 고정해야 합니다.")
            url = (
                f"https://raw.githubusercontent.com/{source['repository']}/"
                f"{source['commit']}/{source['path']}"
            )
            raw = fetch(url, source.get("max_bytes", 2_000_000))
            target = RAW / f"{source['id']}{Path(source['path']).suffix}"
            rows = []
        else:
            raise ValueError(f"알 수 없는 수집 방식: {kind}")
        target.write_bytes(raw)
        rag_rows.extend(rows)
        log.append(
            {
                "id": source["id"],
                "purpose": source["purpose"],
                "file": target.relative_to(ROOT).as_posix(),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "bytes": len(raw),
                "rag_chunks": len(rows),
                "collected_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
        )
        print(f"  ✓ {source['id']}: {len(raw):,} bytes, RAG 문단 {len(rows)}개")
    OUT.write_text(json.dumps(rag_rows, ensure_ascii=False, indent=1), encoding="utf-8")
    LOG.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"RAG 문단 {len(rag_rows)}개 → {OUT.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
