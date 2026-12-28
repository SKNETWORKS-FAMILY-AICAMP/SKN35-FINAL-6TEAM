import json
from xml.etree import ElementTree as ET

from tests.common.report_excel import export_junit_excel


def write_report(folder, rows, summary):
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "results.json").write_text(
        json.dumps({"summary": summary, "cases": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    root = ET.Element("testsuites")
    for group, counts in summary.items():
        suite = ET.SubElement(
            root,
            "testsuite",
            name=group,
            tests=str(counts["total"]),
            failures=str(counts["Fail"]),
            skipped=str(counts["Blocked"] + counts["N/T"]),
            errors="0",
        )
        seconds = 0
        for row in rows:
            if group != row["domain"] + "/" + row["type"]:
                continue
            elapsed = (row["ms"] or 0) / 1000
            seconds += elapsed
            case = ET.SubElement(
                suite, "testcase", name=row["id"], classname=row["mode"], time=str(elapsed)
            )
            props = ET.SubElement(case, "properties")
            actual = " / ".join(row["top5"]) or "없음"
            rank = f"{row['rank']}위" if row["rank"] else row["reason"]
            details = {
                "target": row["question"],
                "criterion": row["expected_answer"],
                "expected": (" + " if row.get("kind") == "복합 근거" else " 또는 ").join(
                    row["gold"]
                )
                or row["expected_answer"],
                "actual": f"{row['status']} · {rank}\n{actual}",
                "inputs": row["domain"],
                "method": "상위 5건에서 기대 문단 확인"
                if row["gold"]
                else "예외 경로 및 불필요한 근거 반환 여부",
                "exclusions": "답변 생성",
                "location": f"datasets/{row['domain']}.jsonl",
            }
            if row["mode"] == "deployed":
                titles = " / ".join(s.get("title", "") for s in row.get("sources", []))
                details.update(
                    criterion="상담 응답 수신 여부",
                    expected="답변 본문 수신",
                    actual="\n".join(
                        filter(
                            None,
                            [
                                row["reason"],
                                f"오류까지 {row['ms']:.2f} ms"
                                if row["status"] == "Blocked" and row.get("ms") is not None
                                else "",
                                row.get("answer", ""),
                                titles,
                            ],
                        )
                    ),
                    method="배포 상담 API · 질문별 독립 세션",
                    exclusions="답변 정확성 및 검색 순위",
                )
            for name, value in details.items():
                ET.SubElement(
                    props,
                    "property",
                    name=name,
                    value="".join(c for c in value if c in "\n\r\t" or ord(c) >= 32),
                )
            if row["status"] != "Pass":
                tag = "failure" if row["status"] == "Fail" else "skipped"
                ET.SubElement(case, tag, type=row["status"], message=row["reason"])
        suite.set("time", str(seconds))
    path = folder / "results.xml"
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    export_junit_excel(path)
