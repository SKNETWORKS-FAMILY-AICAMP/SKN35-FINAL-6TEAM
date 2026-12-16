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
            for name, value in {
                "target": row["question"],
                "criterion": row["expected_answer"],
                "expected": " 또는 ".join(row["gold"]) or "답변 검토",
                "actual": f"{row['status']} · {rank}\n{actual}",
                "inputs": row["domain"],
                "method": "상위 5건에서 기대 문단 확인" if row["gold"] else "검색 기록만 수집",
                "exclusions": "답변 생성",
                "location": f"datasets/{row['domain']}.jsonl",
            }.items():
                ET.SubElement(props, "property", name=name, value=value)
            if row["status"] != "Pass":
                tag = "failure" if row["status"] == "Fail" else "skipped"
                ET.SubElement(case, tag, type=row["status"], message=row["reason"])
        suite.set("time", str(seconds))
    path = folder / "results.xml"
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    export_junit_excel(path)
