"""Join only matching snapshots. A cited source is not a ranked retrieval hit."""

import json
from datetime import datetime
from html import escape


def render(folder, rows, summary):
    root = folder.parent.parent

    def find(pattern):
        for p in sorted(root.glob(pattern), reverse=True):
            data = json.loads(p.read_text(encoding="utf8"))
            index = {c["id"]: c for c in data["cases"]}
            wanted = [
                r
                for r in rows
                if r["type"] == "response" and (r["gold"] or not pattern.startswith("vector"))
            ]
            if not all(
                r["id"] in index
                and all(
                    index[r["id"]].get(k) == r.get(k)
                    for k in ("domain", "question", "gold", "kind", "route", "expected_answer")
                )
                for r in wanted
            ):
                continue
            if pattern.startswith("20") and any(r["mode"] == "keyword" for r in index.values()):
                continue
            return data["summary"], index, p.parent.name
        return {}, {}, ""

    local, search, directory = find("20*/results.json")
    vectors, vector, vdir = find("vector-*/results.json")
    replay, baseline, _ = find("replay-*/results.json")

    def h(s):
        return escape(str(s if s is not None else "—"))

    def pct(v):
        return "—" if v is None else f"{v:.2%}"

    def ms(v):
        return "—" if v is None else f"{v / 1000:.2f}초"

    def rank(r):
        return str(r["rank"]) + "위" if r.get("rank") else r.get("status", "—")

    def table(head, body):
        return (
            "<table><thead><tr>"
            + "".join("<th>" + h(s) + "</th>" for s in head)
            + "</tr></thead><tbody>"
            + "".join(
                "<tr>" + "".join("<td>" + h(s) + "</td>" for s in line) + "</tr>" for line in body
            )
            + "</tbody></table>"
        )

    labels = {"pc": "PC", "interior": "인테리어"}
    attempts = {}
    log = folder.parent / "consultations.jsonl"
    for line in log.read_text(encoding="utf8").splitlines() if log.exists() else []:
        r = json.loads(line)
        label = r["outcome"]
        if r.get("ms") is not None:
            label += " (" + ms(r["ms"]) + ")"
        attempts.setdefault(r["id"], []).append(label)
    date = next((r["at"][:10] for r in rows if r.get("at")), datetime.now().date().isoformat())
    title = "BUILDWISE · RAG 검증 보고서"
    html = [
        """<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <style>body{font:16px/1.65 'Malgun Gothic',sans-serif;color:#182e43;background:#f4f7fb;margin:0}main{max-width:1130px;margin:auto;padding:3vw}h1{letter-spacing:-1px}h2{margin:32px 0 10px}section{overflow:auto}table{border-collapse:collapse;background:white;width:100%;margin:10px 0 16px}th,td{padding:9px 12px;text-align:left;border-bottom:1px solid #d7e0ef;white-space:nowrap}th{background:#173857;color:white}details{margin:7px 0;background:white;border-left:4px solid #288478;padding:10px 16px;overflow-wrap:anywhere}.issue{border-color:#c54b23}summary{cursor:pointer}p{white-space:pre-wrap}small{color:#41627b}button,input{padding:9px;margin:3px;border:1px solid #acc1d8;border-radius:6px;background:white}button{cursor:pointer}button.on{background:#173857;color:white}a{color:#075695}</style><main>""",
        "<title>"
        + title
        + "</title><small>"
        + date
        + " · skn35buildwise.duckdns.org</small><h1>"
        + title
        + "</h1>",
        "<h2>배포 상담 응답</h2><p>질문마다 새 상담을 시작했습니다. 응답 시간은 질문 전송부터 답변 수신까지이며 로그인과 상담방 생성은 제외했습니다. 답변 수신만으로 내용이 정확하다고 판단할 수 없습니다.</p><section>",
    ]
    received = []
    for dom, label in labels.items():
        s = summary.get(dom + "/response")
        if s:
            received.append(
                [
                    label,
                    s["total"],
                    s["Pass"],
                    s["Blocked"],
                    s["N/T"],
                    ms(s["avg_ms"]),
                    ms(s["p95_ms"]),
                ]
            )
    html.append(
        table(["도메인", "대상", "답변 수신", "차단", "미실행", "평균", "95% 응답 시간"], received)
    )
    html.append(
        "</section><p>배포 응답의 출처는 답변에 인용된 자료입니다. 검색 문단 ID와 순위가 공개되지 않아 배포 Hit@5는 산출하지 않았습니다.</p>"
    )
    errors = {}
    for record in rows:
        if record["status"] == "Blocked":
            code = record.get("outcome", record["reason"])
            errors[code] = errors.get(code, 0) + 1
    if errors:
        html.append(
            "<p>차단 사유 · " + " / ".join(f"{h(k)} {v}건" for k, v in errors.items()) + "</p>"
        )
    details = {}
    for r in rows:
        if r["status"] == "Blocked":
            reason = r.get("detail") or "사유 미기록"
            details[reason] = details.get(reason, 0) + 1
    if errors:
        html.append(
            "<section>"
            + table(["서버 안내 또는 확인 내용", "건수"], details.items())
            + "</section>"
        )
        timing = []
        for dom, label in labels.items():
            stats = summary.get(dom + "/response", {})
            if stats.get("blocked_timed"):
                timing.append(
                    [
                        label,
                        stats["blocked_timed"],
                        ms(stats["blocked_avg_ms"]),
                        ms(stats["blocked_p95_ms"]),
                    ]
                )
        if timing:
            html.append(
                "<section>"
                + table(["도메인", "차단 시간 측정 건수", "평균", "P95"], timing)
                + "</section>"
            )
            html.append(
                "<p>차단 시간은 실패한 요청을 시작해 오류를 받기까지의 시간입니다. 답변 수신 평균과 별개입니다.</p>"
            )
    if local:
        html.append(
            "<h2>로컬 검색 정확도</h2><p>정상 질문은 상위 5개 문단에서 필요한 근거를 확인합니다. 복합 근거는 모두, 대체 근거는 하나 이상 필요합니다. 검색 대상에서 제외된 근거와 예외 질문은 적중률에서 제외합니다.</p><section>"
        )
        stats = []
        for dom, label in labels.items():
            for source, name in [
                (replay, "12/21 재채점"),
                (local, "이번 혼합 검색"),
                (vectors, "MiniLM 단독"),
            ]:
                s = source.get(dom + "/normal")
                if s:
                    stats.append(
                        [
                            label,
                            name,
                            s["scored"],
                            s["Pass"],
                            s["Fail"],
                            s["Blocked"],
                            pct(s["Hit@1"]),
                            pct(s["Hit@3"]),
                            pct(s["Hit@5"]),
                            round(s["MRR@5"], 4) if s["MRR@5"] is not None else "—",
                            ms(s["avg_ms"]),
                        ]
                    )
        html.append(
            table(
                [
                    "도메인",
                    "검색 방식",
                    "채점 대상",
                    "통과",
                    "실패",
                    "차단",
                    "Hit@1",
                    "Hit@3",
                    "Hit@5",
                    "MRR@5",
                    "평균",
                ],
                stats,
            )
        )
        html.append("</section>")
        exc = local.get("pc/exception")
        if exc:
            html.append(
                f"<b>PC 예외 대응 {exc['Pass']}/{exc['total']}건 통과</b> · 판매점 문의와 정책 미등록 시 부품 검색 호출 여부, 없는 품번에 대한 유사 자료 반환 여부를 확인했습니다."
            )
    html.append(
        '<h2>질문별 결과</h2><input placeholder="ID 또는 질문 검색" oninput="showRows()"><button class="on" onclick="pick(this,0)">전체</button><button onclick="pick(this,1)">차단·미실행</button><button onclick="pick(this,2)">검색 실패·차단</button><button onclick="pick(this,3)">예외 대응</button><span id="count"></span>'
    )
    for row in rows:
        key = row["id"]
        a = search.get(key, {})
        flags = [
            True,
            row["status"] != "Pass",
            a.get("status") in ("Blocked", "Fail"),
            row["kind"] == "예외 대응",
        ]
        cls = "issue" if any(flags[1:3]) else ""
        html.append(
            f'<details class="{cls}" data-show="{"".join(str(int(f)) for f in flags)}"><summary><b>{h(key)}</b> · {h(row["reason"])} · 검색 {rank(a)} · {ms(row["ms"])}<br>{h(row["question"])}</summary>'
        )
        for name, v in [
            ("기대 내용", row["expected_answer"]),
            ("배포 답변", row.get("answer", "—")),
            ("노출 출처", " / ".join(s.get("title", "") for s in row.get("sources", [])) or "—"),
            ("시도 기록", " → ".join(attempts.get(key, [])) or "미실행"),
            ("근거 기준", row["kind"] + " · " + ", ".join(row["gold"])),
            ("로컬 검색 순서", " → ".join(a.get("top5", [])) or "—"),
            ("로컬 판정", a.get("reason") or rank(a)),
            ("12/21 검색", rank(baseline.get(key, {}))),
            ("벡터 단독", rank(vector.get(key, {}))),
        ]:
            html.append("<p><b>" + h(name) + "</b><br>" + h(v) + "</p>")
        html.append("</details>")
    html.append(
        """</main><script>let mode=0;function pick(b,n){mode=n;document.querySelectorAll('button').forEach(x=>x.classList.toggle('on',x===b));showRows()}function showRows(){const q=document.querySelector('input').value.toLowerCase();let n=0;for(const d of document.querySelectorAll('details')){d.hidden=d.dataset.show[mode]!=='1'||!d.querySelector('summary').textContent.toLowerCase().includes(q);if(!d.hidden)n++}document.querySelector('#count').textContent=' '+n+'건'}showRows()</script></html>"""
    )
    (folder / "index.html").write_text("".join(html), encoding="utf8")
    (folder / "summary.json").write_text(
        json.dumps(
            {
                "date": date,
                "deployed": summary,
                "blocked_by_reason": errors,
                "blocked_details": details,
                "local": local,
                "vector": vectors,
                "local_run": directory,
                "vector_run": vdir,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf8",
    )
