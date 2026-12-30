"""입고 서류를 읽는 봇 (2026-12-30 사용자 지시).

AI 가 아니라 규칙으로만 읽는다. 바깥 라이브러리를 쓰지 않는다 —
XLSX·DOCX 는 zip 안의 XML 이고, PDF 는 Flate 로 눌린 스트림이라
파이썬 표준 라이브러리만으로 연다.

읽은 값에는 늘 '어디서 읽었는지'(시트·셀, 표·몇째 줄)를 함께 남겨
화면에서 사람이 원본과 맞대어 볼 수 있게 한다.
"""

import hashlib
import re
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

# XLSX·DOCX 의 이름 공간
_X = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

# 서류 머리에서 찾는 항목. 왼쪽 칸 글자 → 우리가 쓰는 이름
HEAD_KEYS = {
    "문서 번호": "doc_no",
    "공통 거래 번호": "transaction_id",
    "발주 번호": "order_no",
    "작성일": "written_on",
    "공급처": "supplier",
    "발주·수령처": "buyer",
    "납품 장소": "place",
    "케이스": "case",
    "납기일": "due_on",
    "검수 담당": "inspector",
    "검수 결과": "inspection",
}

# 품목 표의 칸 이름 → 우리가 쓰는 이름. 머리줄을 보고 자리를 잡는다.
COLUMNS = {
    "품목 및 규격": "name",
    "품목": "name",
    "품목 키": "item_key",
    "발주(개)": "ordered",
    "발주": "ordered",
    "실수령(개)": "received",
    "실수령": "received",
    "정상(개)": "accepted",
    "정상": "accepted",
    "격리(개)": "rejected",
    "격리": "rejected",
    "미납(개)": "short",
    "미납": "short",
    "단가(원)": "unit",
    "단가": "unit",
    "청구(개)": "invoiced",
    "공급가액(원)": "amount",
}

# 서류 종류. 제목에 이 말이 들어 있으면 그 종류다.
KINDS = (
    ("PO", ("내부발주서", "발주서")),
    ("RECEIPT", ("납품확인서", "물품인수증", "입고증")),
    ("INVOICE", ("거래명세서", "거래 명세서")),
    ("PAYMENT", ("지출결의서",)),
)

KIND_LABEL = {
    "PO": "내부발주서",
    "RECEIPT": "납품·입고 증빙",
    "INVOICE": "거래명세서",
    "PAYMENT": "지출결의서",
    "UNKNOWN": "알 수 없음",
}


class PaperError(ValueError):
    """서류를 읽지 못했다. 사람이 손으로 넣는 길로 이어 준다."""


def digest(data: bytes) -> str:
    """같은 파일을 두 번 올렸는지 알아보는 데 쓴다."""
    return hashlib.sha256(data).hexdigest()


def _number(text: str) -> int:
    """'1,234 원' 같은 글에서 정수만 뽑는다. 금액은 늘 정수로 센다."""
    found = re.sub(r"[^0-9-]", "", str(text or ""))
    if found in ("", "-"):
        return 0
    try:
        return int(found)
    except ValueError:
        return 0


def _split_name(text: str) -> tuple[str, str]:
    """'Samsung 990 EVO Plus / NVMe SSD' → (이름, 규격)."""
    part = str(text or "").split(" / ")
    return part[0].strip(), (part[1].strip() if len(part) > 1 else "")


# ---------- XLSX ----------


def _xlsx_grid(data: bytes) -> list[list[tuple[str, str]]]:
    """줄마다 [(셀 주소, 글자)]. 주소를 남겨 '어디서 읽었는지' 를 보여 준다."""
    try:
        book = ZipFile(_as_file(data))
    except BadZipFile as error:
        raise PaperError("엑셀 파일로 열리지 않습니다.") from error
    names = book.namelist()
    shared: list[str] = []
    if "xl/sharedStrings.xml" in names:
        for item in ET.fromstring(book.read("xl/sharedStrings.xml")):
            shared.append("".join(node.text or "" for node in item.iter(_X + "t")))
    sheet = next((n for n in names if n.startswith("xl/worksheets/sheet")), "")
    if not sheet:
        raise PaperError("엑셀 안에 시트가 없습니다.")
    grid: list[list[tuple[str, str]]] = []
    for row in ET.fromstring(book.read(sheet)).iter(_X + "row"):
        cells: list[tuple[str, str]] = []
        for cell in row:
            value = cell.find(_X + "v")
            inline = cell.find(_X + "is")
            if value is not None:
                text = (
                    shared[int(value.text)]
                    if cell.get("t") == "s" and value.text and value.text.isdigit()
                    else (value.text or "")
                )
            elif inline is not None:
                text = "".join(node.text or "" for node in inline.iter(_X + "t"))
            else:
                continue
            cells.append((cell.get("r") or "", text))
        if cells:
            grid.append(cells)
    return grid


def read_xlsx(data: bytes) -> dict:
    """내부발주서·지출결의서처럼 엑셀로 온 서류."""
    grid = _xlsx_grid(data)
    head: dict[str, str] = {}
    where: dict[str, str] = {}
    title = grid[0][0][1] if grid and grid[0] else ""
    for row in grid:
        if len(row) < 2:
            continue
        key = HEAD_KEYS.get(row[0][1].strip())
        if key and key not in head:
            head[key] = row[1][1].strip()
            where[key] = row[1][0]
    plain = [[text for _, text in row] for row in grid]
    rows, table_at = _table(plain, [[ref for ref, _ in row] for row in grid])
    return {
        "title": title,
        "head": head,
        "rows": rows,
        "tail": tail_values(plain),
        "where": where | table_at,
        "result": "ok" if rows else "partial",
        "raw": "" if rows else "\n".join(" | ".join(t for _, t in r) for r in grid[:40]),
    }


# ---------- DOCX ----------


def read_docx(data: bytes) -> dict:
    """납품확인서·물품인수증·입고증처럼 워드로 온 서류."""
    try:
        book = ZipFile(_as_file(data))
        doc = ET.fromstring(book.read("word/document.xml"))
    except (BadZipFile, KeyError) as error:
        raise PaperError("워드 파일로 열리지 않습니다.") from error
    title = ""
    for para in doc.iter(_W + "p"):
        text = "".join(node.text or "" for node in para.iter(_W + "t")).strip()
        if text:
            title = text
            break
    grid: list[list[str]] = []
    refs: list[list[str]] = []
    for table_no, table in enumerate(doc.iter(_W + "tbl"), start=1):
        for row_no, row in enumerate(table.findall(_W + "tr"), start=1):
            cells = [
                "".join(node.text or "" for node in cell.iter(_W + "t"))
                for cell in row.findall(_W + "tc")
            ]
            if any(cells):
                grid.append([c.strip() for c in cells])
                refs.append([f"표{table_no} {row_no}줄" for _ in cells])
    head: dict[str, str] = {}
    where: dict[str, str] = {}
    for line, ref in zip(grid, refs, strict=False):
        if len(line) < 2:
            continue
        key = HEAD_KEYS.get(line[0].strip())
        if key and key not in head:
            head[key] = line[1].strip()
            where[key] = ref[1]
    rows, table_at = _table(grid, refs)
    return {
        "title": title,
        "head": head,
        "rows": rows,
        "tail": tail_values(grid),
        "where": where | table_at,
        "result": "ok" if rows else "partial",
        "raw": "" if rows else "\n".join(" | ".join(r) for r in grid[:40]),
    }


# ---------- PDF ----------


def read_pdf(data: bytes) -> dict:
    """거래명세서처럼 PDF 로 온 서류.

    글꼴이 CID 라 글자가 다 돌아오지 않을 수 있다. 그때는 result 를 'partial'
    로 두고 거친 글자를 raw 에 담아, 사람이 넣거나 에이전트가 표를 되살리게 한다.
    """
    chunks: list[bytes] = []
    for found in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        try:
            chunks.append(zlib.decompress(found.group(1)))
        except zlib.error:
            continue
    cmap: dict[int, str] = {}
    for chunk in chunks:
        text = chunk.decode("latin-1", "replace")
        for block in re.findall(r"beginbfchar(.*?)endbfchar", text, re.S):
            for src, dst in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
                cmap[int(src, 16)] = _utf16(dst)
        for block in re.findall(r"beginbfrange(.*?)endbfrange", text, re.S):
            for low, high, dst in re.findall(
                r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block
            ):
                start, end, first = int(low, 16), int(high, 16), int(dst, 16)
                for code in range(start, min(end, start + 4096) + 1):
                    cmap[code] = chr(first + code - start)
    pieces: list[str] = []
    for chunk in chunks:
        text = chunk.decode("latin-1", "replace")
        if " Tf" not in text:
            continue
        for hexes in re.findall(r"<([0-9A-Fa-f]+)>", text):
            word = "".join(
                cmap.get(int(hexes[at : at + 4], 16), "") for at in range(0, len(hexes), 4)
            )
            if word.strip():
                pieces.append(word)
    raw = " ".join(pieces)
    return {
        "title": "",
        "head": {},
        "rows": [],
        "tail": {},
        "where": {},
        # 글자가 거의 안 돌아오면 사람·에이전트에게 넘긴다
        "result": "partial",
        "raw": raw[:4000],
    }


def _utf16(hexes: str) -> str:
    return "".join(chr(int(hexes[at : at + 4], 16)) for at in range(0, len(hexes), 4))


# ---------- 공통 ----------


# 품목 표가 끝났음을 알리는 줄. 이 아래는 합계와 꼬리말이다.
TAIL_WORDS = ("공급가액", "부가세", "합계", "검수 확정", "검수분", "지급 승인액", "총액", "소계")


def _is_tail(text: str) -> bool:
    return any(word in text for word in TAIL_WORDS)


def tail_values(grid: list[list[str]]) -> dict[str, int]:
    """표 아래의 합계 줄. '지급 승인액(시연)' 처럼 서류가 스스로 밝힌 값을 쓴다."""
    found: dict[str, int] = {}
    for line in grid:
        label = (line[0] if line else "").strip()
        if not _is_tail(label):
            continue
        numbers = [_number(c) for c in line[1:] if re.search(r"\d", str(c))]
        if numbers:
            found[label] = numbers[-1]
    return found


def _table(grid: list[list[str]], refs: list[list[str]]) -> tuple[list[dict], dict[str, str]]:
    """품목 표를 찾아 줄 목록으로 바꾼다. 머리줄을 보고 칸 자리를 잡는다."""
    at = -1
    order: dict[int, str] = {}
    for index, line in enumerate(grid):
        picked = {i: COLUMNS[c.strip()] for i, c in enumerate(line) if c.strip() in COLUMNS}
        if "name" in picked.values() and len(picked) >= 3:
            at, order = index, picked
            break
    if at < 0:
        return [], {}
    rows: list[dict] = []
    for index in range(at + 1, len(grid)):
        line = grid[index]
        first = line[0].strip() if line else ""
        # 합계·꼬리말에서 멈춘다. 멈춘 자리의 값은 tail 로 따로 모은다.
        if not first or first.startswith("연결") or _is_tail(first):
            break
        row: dict = {"where": refs[index][0] if index < len(refs) and refs[index] else ""}
        for position, key in order.items():
            if position >= len(line):
                continue
            text = line[position].strip()
            if key == "name":
                row["name"], row["spec"] = _split_name(text)
            elif key == "item_key":
                row["item_key"] = text
            else:
                row[key] = _number(text)
        if row.get("name") or row.get("item_key"):
            rows.append(row)
    return rows, {"table": refs[at][0] if at < len(refs) and refs[at] else ""}


def kind_of(filename: str, head: dict, title: str = "") -> str:
    """어느 서류인지 가린다. 서류 안의 제목을 먼저 믿고, 파일 이름은 거든다."""
    for place in (title, filename):
        for kind, words in KINDS:
            if any(word in (place or "") for word in words):
                return kind
    if {"accepted", "rejected"} & set(head):
        return "RECEIPT"
    return "UNKNOWN"


def read(filename: str, data: bytes) -> dict:
    """파일 한 장을 읽는다. 확장자로 길을 고르고, 못 읽으면 failed 로 돌려준다."""
    suffix = Path(filename).suffix.lower()
    try:
        if suffix == ".xlsx":
            found = read_xlsx(data)
        elif suffix == ".docx":
            found = read_docx(data)
        elif suffix == ".pdf":
            found = read_pdf(data)
        else:
            return {
                "title": "",
                "head": {},
                "rows": [],
                "tail": {},
                "where": {},
                "result": "failed",
                "raw": "",
                "kind": "UNKNOWN",
                "note": f"{suffix or '이 형식'} 은 아직 읽지 못합니다. 값을 직접 넣어 주세요.",
            }
    except PaperError as error:
        return {
            "title": "",
            "head": {},
            "rows": [],
            "tail": {},
            "where": {},
            "result": "failed",
            "raw": "",
            "kind": "UNKNOWN",
            "note": str(error),
        }
    found["kind"] = kind_of(filename, found["head"], found.get("title", ""))
    found["note"] = ""
    return found


def _as_file(data: bytes):
    from io import BytesIO

    return BytesIO(data)


# ---------- 거래로 묶기 ----------


def group_key(found: dict, filename: str) -> str:
    """서류 한 장이 어느 거래 것인지. 공통 거래 번호 → 발주 번호 → 문서 번호 앞머리."""
    head = found.get("head") or {}
    for key in ("transaction_id", "order_no", "doc_no"):
        value = str(head.get(key) or "").strip()
        if value:
            # 'BW-...-01-02' 처럼 끝에 장 번호가 붙으면 떼어 거래 번호로 쓴다
            return re.sub(r"-\d{2}$", "", value) if key != "transaction_id" else value
    # 머리를 못 읽은 서류(거친 글자만 나온 PDF)는 글자 사이 공백을 지우고 번호를 찾는다.
    # PDF 는 글자 순서가 섞여 나오기도 해서, 못 찾으면 take() 가 같이 올라온 서류로 붙인다.
    bare = re.sub(r"\s+", "", str(found.get("raw") or ""))
    number = re.search(r"BW-[A-Z]+-[A-Z]+-\d{4}-\d{2}", bare)
    if number:
        return number.group(0)
    return ""


def pair_key(filename: str) -> str:
    """한 거래의 서류들이 나눠 쓰는 이름. '01_거래명세서_외관_불량' → '01_외관_불량'.

    머리를 못 읽은 서류를 같이 올라온 서류에 붙일 때 쓴다.
    """
    stem = Path(filename).stem
    part = stem.split("_")
    if len(part) >= 3 and part[0].isdigit():
        # 가운데 서류 이름(내부발주서·거래명세서…)을 빼고 번호와 케이스만 남긴다
        return f"{part[0]}_{'_'.join(part[2:])}"
    return stem


def storefront_of(found: dict, fallback: str = "pc") -> str:
    """서류가 PC 것인지 가구 것인지. 거래 번호에 적혀 있다."""
    text = " ".join(str(v) for v in (found.get("head") or {}).values())
    if "-INT-" in text or "인테리어" in text or "가구" in text:
        return "interior"
    if "-PC-" in text or "하드웨어" in text:
        return "pc"
    return fallback


# ---------- 세 장 맞대기 ----------


def merge(papers_by_kind: dict[str, dict]) -> list[dict]:
    """발주서·납품증빙·거래명세서를 품목 키로 맞대어 한 줄로 만든다.

    실수령 = 정상 + 격리, 미납 = 발주 − 실수령 (음수면 초과 납품).
    서류에 적힌 값이 이 셈과 다르면 적힌 값을 그대로 두고 차이로 알린다.
    """
    lines: dict[str, dict] = {}

    def slot(row: dict) -> dict:
        key = str(row.get("item_key") or row.get("name") or "").strip()
        if key not in lines:
            lines[key] = {
                "item_key": key,
                "name": row.get("name", ""),
                "spec": row.get("spec", ""),
                "ordered": 0,
                "received": 0,
                "accepted": 0,
                "rejected": 0,
                "unit": 0,
                "invoiced": 0,
                "invoice_unit": 0,
                "where": {},
            }
        return lines[key]

    for row in (papers_by_kind.get("PO") or {}).get("rows", []):
        line = slot(row)
        line["ordered"] = row.get("ordered", 0)
        line["unit"] = row.get("unit", 0)
        line["name"] = line["name"] or row.get("name", "")
        line["spec"] = line["spec"] or row.get("spec", "")
        line["where"]["PO"] = row.get("where", "")

    for row in (papers_by_kind.get("RECEIPT") or {}).get("rows", []):
        line = slot(row)
        line["ordered"] = line["ordered"] or row.get("ordered", 0)
        line["received"] = row.get("received", 0)
        line["accepted"] = row.get("accepted", 0)
        line["rejected"] = row.get("rejected", 0)
        line["name"] = line["name"] or row.get("name", "")
        line["spec"] = line["spec"] or row.get("spec", "")
        line["where"]["RECEIPT"] = row.get("where", "")

    for row in (papers_by_kind.get("INVOICE") or {}).get("rows", []):
        line = slot(row)
        line["invoiced"] = row.get("invoiced") or row.get("accepted") or row.get("ordered", 0)
        line["invoice_unit"] = row.get("unit", 0)
        line["where"]["INVOICE"] = row.get("where", "")

    return list(lines.values())


def shortfall(line: dict) -> int:
    """미납 수. 음수면 초과 납품이다."""
    return int(line.get("ordered", 0)) - int(line.get("received", 0))


def gaps(lines: list[dict], has_invoice: bool) -> list[dict]:
    """봇이 찾은 차이 목록. 에이전트는 이것을 사람말로 풀어 준다."""
    found: list[dict] = []
    for line in lines:
        name = line.get("name") or line.get("item_key") or "이름 없는 품목"
        ordered = int(line.get("ordered", 0))
        received = int(line.get("received", 0))
        accepted = int(line.get("accepted", 0))
        rejected = int(line.get("rejected", 0))
        if accepted + rejected != received:
            found.append(
                {
                    "kind": "count",
                    "item_key": line.get("item_key", ""),
                    "text": f"{name}: 실수령 {received}개인데 정상 {accepted} + 격리 {rejected}"
                    f" = {accepted + rejected}개로 적혀 있습니다.",
                }
            )
        if rejected:
            found.append(
                {
                    "kind": "rejected",
                    "item_key": line.get("item_key", ""),
                    "text": f"{name}: {rejected}개가 격리됐습니다. 판매 재고에 넣지 않습니다.",
                }
            )
        lack = shortfall(line)
        if lack > 0:
            found.append(
                {
                    "kind": "short",
                    "item_key": line.get("item_key", ""),
                    "text": f"{name}: 발주 {ordered}개 중 {lack}개가 아직 안 왔습니다(부분 입고).",
                }
            )
        elif lack < 0:
            found.append(
                {
                    "kind": "over",
                    "item_key": line.get("item_key", ""),
                    "text": f"{name}: 발주보다 {-lack}개 더 왔습니다. 별도 보관하고 재고에 넣지 않습니다.",
                }
            )
        if has_invoice:
            invoiced = int(line.get("invoiced", 0))
            unit = int(line.get("unit", 0))
            invoice_unit = int(line.get("invoice_unit", 0))
            if invoiced and invoiced != accepted:
                found.append(
                    {
                        "kind": "invoice_qty",
                        "item_key": line.get("item_key", ""),
                        "text": f"{name}: 명세서가 {invoiced}개를 청구했는데 정상 검수는"
                        f" {accepted}개입니다.",
                    }
                )
            if invoice_unit and unit and invoice_unit != unit:
                found.append(
                    {
                        "kind": "invoice_unit",
                        "item_key": line.get("item_key", ""),
                        "text": f"{name}: 발주 단가 {unit:,}원인데 명세서는"
                        f" {invoice_unit:,}원입니다.",
                    }
                )
    return found


def totals(lines: list[dict], troubles: list[dict], payment: dict | None = None) -> dict:
    """화면 맨 아래에 적는 숫자. 지급 승인액은 명세가 어긋나면 0원이다.

    payment 는 지출결의서에서 읽은 합계다. 거래명세서 PDF 를 다 읽지 못해도
    지출결의서가 '지급 승인액' 을 스스로 밝히므로 그 값을 함께 본다.
    """
    accepted = sum(int(line.get("accepted", 0)) for line in lines)
    accepted_total = sum(int(line.get("accepted", 0)) * int(line.get("unit", 0)) for line in lines)
    bad_invoice = any(g["kind"].startswith("invoice") for g in troubles)
    # 지출결의서가 '지급 승인액 0원' 이라고 적어 왔으면 명세가 어긋난 것이다
    said = None
    for label, value in (payment or {}).items():
        if "지급 승인액" in label:
            said = value
            break
    if said == 0 and accepted_total:
        bad_invoice = True
    return {
        "ordered": sum(int(line.get("ordered", 0)) for line in lines),
        "received": sum(int(line.get("received", 0)) for line in lines),
        "accepted": accepted,
        "rejected": sum(int(line.get("rejected", 0)) for line in lines),
        "short": sum(max(0, shortfall(line)) for line in lines),
        "over": sum(max(0, -shortfall(line)) for line in lines),
        "accepted_total": accepted_total,
        # 검수 승인과 지급 결재는 따로다. 명세가 어긋나면 지급은 0원으로 둔다.
        "payable": 0 if bad_invoice else (accepted_total if said is None else said),
        "invoice_mismatch": bad_invoice,
        # 지출결의서가 적어 온 값. 없으면 None
        "payment_said": said,
    }


def match_parts(db, lines: list[dict], storefront: str) -> None:
    """품목 키로 팀 parts 를 찾아 part_id 를 채운다. 도메인이 다른 후보는 섞지 않는다.

    팀 표는 읽기만 한다. 못 찾으면 None 으로 두고 화면에서 사람이 고르게 한다.
    """
    for line in lines:
        key = str(line.get("item_key") or "").strip()
        line["part_id"] = None
        line["matched_name"] = ""
        if not key:
            continue
        row = None
        if key.isdigit():
            row = db.execute(
                "SELECT part_id, name FROM parts WHERE part_id = ?", (int(key),)
            ).fetchone()
        if row is None:
            row = db.execute(
                "SELECT part_id, name FROM parts WHERE name = ? LIMIT 1",
                (line.get("name", ""),),
            ).fetchone()
        if row is None:
            # 서류에서 알게 된 품목(가구 SKU 등)도 본다
            row = db.execute(
                "SELECT part_id, name FROM admin_catalog WHERE sku = ?", (key,)
            ).fetchone()
        if row is not None:
            found = dict(row)
            line["part_id"] = found["part_id"]
            line["matched_name"] = found["name"]
    _ = storefront  # DB 자체가 도메인별로 갈려 있어 더 거를 것이 없다
