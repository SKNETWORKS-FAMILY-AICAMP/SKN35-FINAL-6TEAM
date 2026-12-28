"""새 합성 평가의 문구와 상품 조건을 실행 전 고정한다. 학습/시험 원문은 외부로 보내지 않는다."""

import json
import os
import random
from collections import Counter
from itertools import product

import overlap
from app.domains.hardware.pc_consultation import advisor
from app.domains.interior.consultation import retrieval
from full_inputs import encode, read, sha
from prepare_exam import matches
from site_exam import EXAM, FRESH, ROOT, TOTAL, catalog, validate
from site_expanded import expanded

MANIFEST = ROOT / "fresh-audit.json"


def prior():
    yield from overlap.history()
    for r in read(overlap.OUT / "questions.jsonl"):
        yield "comparison/48000", r["turns"][::2]
    for part in ("site", "site-1200", "site-four"):
        for r in read(overlap.OUT / part / "cases.jsonl"):
            yield f"comparison/{part}", r["turns"]
    for p in (overlap.ROOT / "data/voice_eval").glob("*.jsonl"):
        for r in overlap.lines(p):
            yield "voice/" + p.name, [r["said"], r["reference"], *r.get("stt", [])]
    for r in read(overlap.ROOT / "docs/김경민/파인튜닝데이터/상담평가/cases.jsonl"):
        yield "consultation/cases", r["turns"]
    for path in (overlap.ROOT / "data/rag").rglob("*.jsonl"):
        for r in overlap.lines(path):
            for key in ("query", "utterance", "scenario", "prompt"):
                if isinstance(r.get(key), str):
                    yield "rag/extra", [r[key]]
            if not r.get("question") and isinstance(r.get("turns"), list):
                yield (
                    "rag/dialogue",
                    [
                        x if isinstance(x, str) else x.get("content", "")
                        for x in r["turns"]
                        if isinstance(x, (str, dict))
                    ],
                )


def accept(index, turns):
    # 사이트 데이터의 두 발화는 모두 고객 발화다. 첫 질문과 대화 전체에도 유사도 검사를 적용한다.
    parts = [overlap.masked(t) for t in turns]
    if len(parts) > 1:
        parts.append("".join(parts))
    if len(set(parts)) != len(parts) or not all(parts):
        return False
    for s in parts:
        why = (
            "prior_equal"
            if s in index.prior
            else "new_equal"
            if s in index.new
            else index.near(s)
        )
        if why:
            index.rejected[why] += 1
            return False
    for s in parts:
        index.new.add(s)
        index.index(s)
    return True


# 각 행은 검색할 문단, 질문 맥락, 요청과 판정 표현이다. 문단은 발화에 붙이지 않는다.
PC_INFO = """
LLM-001|llama.cpp 정수 양자화|가장 작은 비트 수가 얼마인가요=1[.]5비트|최대 몇 비트까지 가능한가요=8비트|공식 지원 범위의 양 끝 숫자를 알려주실래요=1[.]5&8비트
HF-001|Transformers에서 8B 모델을 저비트로 읽는 예제|영문 설정 클래스 이름이 뭔가요=BitsAndBytesConfig|4비트로 켜는 옵션 이름을 적어주세요=loadin4bit|레이어를 알아서 배치하는 인자의 영문명은요=devicemap
HF-002|Transformers로 GGUF를 불러오는 방식|파일 이름을 넘기는 매개변수 표기가 궁금해요=gguffile|여러 조각으로 나뉘는지 파일 개수를 알려주세요=단일파일|가중치와 설정 말고 어떤 텍스트 처리 정보도 들어가나요=토크나이저
INT-002|OpenVINO에서 인텔 NPU를 쓰는 조건|윈도우에서 인식 여부를 어디서 보죠=장치관리자|리눅스에서 OS 외에 무엇의 버전을 살펴요=커널|장치를 쓰려면 필수로 설치할 소프트웨어가 뭔가요=드라이버
MS-002|WSL에서 NVIDIA CUDA를 돌리는 환경|최신 버전으로 유지할 GPU 소프트웨어 이름은요=드라이버|호스트 OS와 하위 시스템을 영문으로 각각 적어주세요=windows&wsl|드라이버 갱신 수준을 구체적으로 알려주세요=최신
PT-001|PyTorch 설치 명령을 만드는 화면|그래픽 가속을 안 쓸 때 선택할 계산 플랫폼 이름은요=cpu|AMD 가속 쪽을 위한 플랫폼의 영문 표기는요=rocm|계산 플랫폼 세 가지 이름을 적어 주세요=cpu&rocm&cuda
FW-002|Framework Laptop 13 AMD Ryzen 7040의 리눅스 화면 이상 관련 안내|커널 버전의 경계가 몇인가요=6[.]5|램 용량 조건이 몇 GB부터예요=64GB|어느 운영체제 배포판에서 보고된 증상인가요=linux/리눅스
MSI-001|MSI 노트북에 서로 다른 SSD로 RAID를 묶는 경우|공식 안내에서 보장하기 어렵다는 두 특성이 뭔가요=안정성&호환성|용량이 다른 조합을 일컫는 RAID의 종류는요=비대칭|M.2 PCIe를 설치하기 전 세대 말고 모델별로 무엇을 살펴야 하나요=슬롯위치/슬롯의위치
MSI-QVL-002|MSI 메인보드에서 프로세서 지원을 검토하는 상황|검증한 CPU를 모아 놓은 영문 목록 이름은요=CPUSupport|특정 버전이 요구되는 펌웨어가 뭔가요=BIOS|검증 목록과 업데이트 대상의 영문명을 하나씩 알려주세요=CPUSupport&BIOS
GIGA-QVL-001|GIGABYTE B650EM DS3H WIFI6E 공식 지원 페이지|램 호환 모듈 표의 영문 제목은요=MemorySupport|호환성 목록을 볼 때 기판 쪽에서 따질 버전 구분은 뭔가요=리비전|CPU와 메모리를 검증한 목록 이름 두 개를 알려주세요=CPUSupport&MemorySupport
RAZER-003|Razer Blade 14 2024 RZ09-0508x의 확장 사양|슬롯형 램의 최대 용량은 몇 기가인가요=96GB|양면 드라이브의 저장 한도가 몇 TB죠=4TB|공식 메모리의 세대와 속도를 한 번에 적어주세요=DDR5.*5600
FW16-004|Framework Laptop 16의 저장장치 구성|보조 NVMe의 M.2 길이 규격은요=2230|기본 소켓과 두 번째 소켓의 폼팩터 숫자가 각각 뭔가요=2280&2230|두 소켓 중 어디서 부팅할 수 있나요=두소켓모두/둘다
GPU-PSU-001|RTX 5090 Founders Edition의 전원 사양|공식 시스템 전력이 몇 와트인가요=1000W|8핀 PCIe 단자로 연결할 때 필요한 개수는요=8핀.*4개|단일 Gen 5 케이블의 정격이 궁금합니다=600W
GPU-PSU-002|Radeon RX 9070 XT의 레퍼런스 사양|최소 파워 출력은 얼마인가요=750W|보조전원 핀 수와 케이블 개수는요=8핀.*2개|그래픽 버스의 세대와 레인 수를 알려주세요=PCIe5[.]0x16
MAC-005|M4 MacBook Air에 외장 모니터를 더하는 조건|내장 화면을 켜고 외부 화면은 최대 몇 대죠=2대|연결 대수에 따라 달라지는 화면 조건 두 가지는요=해상도&주사율|안내문에 M4와 같이 언급된 Air 칩 이름이 뭔가요=M5
LNV-001|Lenovo 노트북의 RAM 확장 공식 안내|현재 슬롯 상태를 보는 영문 도구는요=TaskManager|호환 부품 검색 서비스의 영어 명칭은요=PartsLookup|슬롯 조회 도구와 호환 부품을 찾는 서비스를 구분해 주세요=TaskManager&PartsLookup
ASUS-001|ASUS 노트북의 메모리 사양 안내|분리 교체할 수 없는 쪽을 어떤 방식이라고 하나요=온보드|추가로 끼울 수 있는 쪽의 규격은요=SODIMM|모델별 사양을 확인하는 영문 페이지가 궁금해요=TechSpecs
LLM-002|llama.cpp에서 모델이 그래픽 메모리 한도를 넘는 상황|메모리가 부족할 때 두 장치에 나누는 모델 단위는 뭔가요=계층|그래픽카드와 함께 추론을 맡는 연산 장치는요=CPU|공식 자료에서 이 구동 방식을 뭐라고 부르죠=혼합추론
SAM-001|Galaxy Book4 360 NT750QGK-K51AG 사양표|램이 어떤 세대이고 어떤 방식으로 붙어 있나요=LPDDR5&온보드|디스크 연결 방식의 영문 표기를 알려주세요=NVMe|사용 중인 곳을 포함한 디스크 자리의 총개수는요=2개
MS-001|Microsoft DirectML의 실행 요건|GPU 호환 판단의 기준이 되는 API 이름과 버전은요=DirectX12|명시된 추상화 계층의 기술 분야는 뭔가요=머신러닝|시스템에서 가속을 담당하는 하드웨어의 영문 약자는요=GPU
"""


ROOM_INFO = """
01|집 도면에 작은방 실측값을 기록하는 상황|벽 안쪽에서 기본으로 재야 할 두 방향은요=가로&세로|테이블 크기는 가로 외에 어떤 치수가 필요해요=깊이|침대에서 매트리스만큼 중요한 외곽 기준은요=프레임
02|좁은 방에 침대와 책상을 마주 보게 두는 안|통로를 재기 전에 어떤 가구를 뒤로 빼 보나요=의자|앉을 공간을 표시한 뒤 남는 부분의 무엇을 재나요=통로|벽을 따라 놓는 다른 방법은요=어긋
03|침대와 책상 사이에 필요할 때만 시야를 차단하는 계획|열었다 닫는 천 소재 대안이 뭔가요=커튼|설치할 레일의 고정 위치 두 가지는요=벽&천장|레일을 달기 전에 구멍을 뚫어도 되는지 어떤 작업을 확인할까요=타공
04|천장을 뚫지 않고 책상에서 잠자리가 안 보이게 하는 방법|바닥에 세우는 가림막 유형은요=독립형/자립형/스탠드형|제품 아래에서 공간을 차지하는 지지 구조의 명칭은요=받침/안정대|고정식 커튼 대신 어떤 가림판을 놓나요=파티션/칸막이
09|Urban Concepts 접착식 커튼 레일 설치 조건|붙이면 안 되는 마감재는요=벽지|기본 Standard 시험 기준 몇 kg까지인가요=2[.]5kg|Extra Strong 모델의 시험 하중은요=3[.]5kg
10|매트리스 규격으로만 침대 바닥 면적을 잡는 경우|상단에서 튀어나오는 부품을 뭐라고 하죠=헤드보드/머리판|치수표에서 어느 구조의 바깥쪽을 재나요=프레임|침대 아래쪽에 추가로 확인할 돌출 부품은요=발판
11|침대 밑 서랍을 당겨서 쓰는 수납형 제품|끝까지 당겼을 때 필요한 여유를 무슨 깊이라고 부르나요=인출깊이/서랍.*깊이|옆에 둔 가림막의 어느 부위와 부딪힐 수 있나요=받침|서랍 쪽으로 방에 드나들 때 어떤 문이 걸리는지 확인하죠=방문/출입문
12|책상을 아래에 넣는 벙커침대 설치 조건|위층 머리 공간을 재려면 방의 세로 높이 중 어디까지 재요=천장|침구 쪽에서 확인할 두께 항목은요=매트리스|아래에서 공부할 때 확보할 두 가구의 사용 공간은요=책상&의자
13|침대와 옷장 사이 간격이 빠듯한 상황|문짝이 옆으로 움직이는 대안 이름은요=슬라이딩/미닫이|앞으로 열리는 문 방식의 명칭이 뭐죠=여닫이|천으로 가리는 수납 방식의 이름은요=커튼
15|아이가 있는 방에 다단 서랍장을 들이는 계획|전도 사고 예방을 위해 어떤 면에 고정할지 확인해야 해요=벽|높은 가구의 넘어짐을 막는 장치를 어디에 부착하나요=벽.*고정/고정.*벽|설치 방법을 안내하는 주체는 누구인가요=제조사
16|좁은 통로 때문에 책상 깊이를 줄이는 경우|눈과의 거리가 짧아질 수 있는 장비는요=모니터|방 안에서 이동하는 데 도움이 되는 부분은요=통로/동선|화면과 함께 책상 위에 놓는 타이핑 장비도 알려주세요=키보드
17|침대와 파티션 사이로 바퀴 의자를 뺄 때|바닥 깔개 중 어느 부분에 바퀴가 걸리나요=러그.*가장자리/러그.*끝|칸막이 밑은 어떤 부분을 살펴보나요=안정대/받침|의자를 쓰기 위한 깊이는 어느 방향으로 잡아요=뒤
18|공간 분리용 커튼 레일의 브래킷 시공|브래킷 부착 면을 두 곳으로 나누면 어디죠=벽&천장|구멍을 뚫기 전에 바탕면에서 확인할 속성은요=재질/소재|제품마다 다른 시공법을 어떤 안내에서 보나요=설치가이드/설치안내/설명서
19|침대 머리판으로 창문 아랫부분이 가려지는 경우|신선한 공기를 들일 때 어떤 기능에 지장이 있나요=환기|햇빛에 미칠 영향은 어떤 항목인가요=채광/자연광|도면에 창 위치 외에 창짝의 무엇을 표시하죠=방향
20|바깥 공기와 접한 외벽에 옷장을 붙이는 계획|가구 뒤로 공기가 안 통하면 무엇이 차기 쉬워요=습기/결로|공기 흐름 외에 어떤 관리 작업용으로 간격을 두나요=청소|벽 외에 실측할 개구부의 위치는요=창문
22|잠과 공부를 한 방에서 해결하는 조명 구성|책상 표면만 밝히는 등 이름은요=작업등/스탠드|침대 조명에서 줄여야 할 시각적인 불편은요=눈부심|일하는 조명의 빛이 직접 퍼지지 않게 볼 가구 쪽은요=침대
23|재택근무 방에서 PC와 침대 옆 충전기를 함께 쓰는 환경|전기 플러그를 꽂는 벽면 위치는 뭐라고 부르죠=콘센트|유선 네트워크에 필요한 단자는요=인터넷단자/랜포트/통신단자|가구를 놓은 뒤 전선이 어디를 가로지르면 곤란해요=통로/동선
24|원룸에 침대와 별도로 소파랑 식탁도 놓는 계획|바깥 치수 외에 사람의 두 동작을 고려한 공간은요=앉&일어|가구까지 이어지는 동선의 출발점은요=출입문/방문|가구 외에 접근을 막지 말아야 하는 개구부는요=창문
25|대형 소파를 엘리베이터와 계단으로 반입할 때|조립 후 크기 대신 어느 상태의 치수를 봐야 해요=포장/박스|승강기 입구의 폭 외에 잴 방향은요=높이|계단 위쪽에서 신체 어느 부분이 닿을지 재나요=머리
26|이케아 PAX 236cm 프레임의 설치 규격|경첩형에 필요한 천장 높이는 몇 cm죠=237cm/237센티|미닫이 도어를 달 때의 최소 천장고는요=240cm/240센티|도어를 생략할 때 필요한 상부까지의 높이는요=237cm/237센티
"""


def information(index, rng):
    styles = [
        "{} 관련 내용을 정리 중이에요. {}",
        "{} 관련해서 질문이 하나 있어요. {}",
        "제가 궁금한 건 {} 쪽입니다. {}",
        "자료를 읽다 막혔어요. {} 기준으로 {}",
        "체크리스트에 넣으려고요. {} 관련해서 {}",
        "{}에 관해 나온 설명 중에 한 가지만요. {}",
        "{} 쪽을 처음 알아보고 있는데 {}",
        "정확한 근거가 필요합니다. {} 관련 자료에서는 {}",
        "{} 얘기가 나왔어요. {}",
        "짧게 답해 주셔도 됩니다. {} 말인데요, {}",
    ]
    profiles = advisor._guides()
    cards = {
        p.payload["chunk_key"]: p.payload
        for p in retrieval._load_points(
            retrieval.DEFAULT_CARDS,
            retrieval.DEFAULT_SUPPLEMENT,
            retrieval.DEFAULT_EXPANDED,
        )
    }
    for domain, bank in (("pc", PC_INFO), ("interior", ROOM_INFO)):
        for line in bank.strip().splitlines():
            key, subject, *fields = line.split("|")
            tag = ("JINBONG:CHK-" if domain == "pc" else "interior-") + key
            doc = (profiles if domain == "pc" else cards)[tag]
            if not len(fields) == 3:
                raise ValueError(key)
            for i in range(5):
                request, terms = fields[i % 3].split("=")
                if i >= 3:
                    second, extra = fields[i - 2].split("=")
                    request = request.rstrip("?.") + "? 그리고 " + second
                    terms += "&" + extra
                terms = terms.replace("/", "|")
                if not matches(doc["chunk_text"], terms):
                    raise ValueError((key, terms))
                for style in rng.sample(styles, len(styles)):
                    q = style.format(subject, request)
                    if not q.endswith("?"):
                        q += "?"
                    if accept(index, [q]):
                        break
                else:
                    raise ValueError("새 질문 표현 필요 " + tag)
                yield {
                    "domain": domain,
                    "kind": "info",
                    "turns": [q],
                    "gold": {
                        "terms": [terms],
                        "key": tag,
                        "intent": "spec" if domain == "pc" else None,
                    },
                }


# 상황, 대상과 요구를 교차시키되 하나의 원문을 숫자만 바꿔 두 번 쓰지 않는다.
TEXT = {
    "pc/budget": (
        "조립비는 나중에 따로 낼 거라|이번 달 카드 지출을 관리하는 중이라|게임용 본체를 준비하는데|추가 부품 비용을 배분하기 전에|예산표를 업데이트하려고|결제 직전이라서|혼자 조립을 시작하기 전에|본체에 쓸 금액이 한정돼서|장바구니를 검토하면서|나중에 램도 사야 해서|모니터는 별도 자금으로 사기로 해서",
        "현재 담은 품목만|CPU와 그래픽카드 두 개만|지금 견적의 두 항목만|선택한 제품에 한해서|고른 CPU랑 GPU만|현재 구성에서 구매할 것만|견적 화면에 나온 부품만",
        "소계와 남은 예산을 같이 정리해 줄래요?|가격 합계랑 한도 대비 차액을 적어 주세요.|계산했을 때 총액이 얼마고 예산이 얼마나 남나요?|다 더하면 얼마죠? 잔액이나 부족분도 함께요.|제가 쓴 금액과 예산 차이를 원으로 부탁드려요.|지금까지의 합계와 남거나 모자라는 돈을 나란히 알려줘요.|총 얼마 들고 얼마 남았는지 알고 싶어요.",
    ),
    "pc/choice": (
        "지출이 어디에 몰렸는지 보려는데|가격표에서 두 항목을 대조할 때|조립 비용 내역을 요약하려고요.|견적에서 한 항목만 기록하려는데|제품 하나만 단가를 다시 보고 싶어요.|카드 결제액을 분리하려고요.|둘을 가격 순으로 세우면|부품별 금액을 비교 중이에요.|가족에게 견적을 설명해야 해서요.|제가 단가를 잘 읽었나 보려고요.",
        "CPU와 GPU 가운데|고른 두 부품 중|지금 담은 그래픽카드와 CPU 중에서|프로세서와 그래픽카드를 비교하면|현재 두 제품을 놓고|이 둘 중|지금 구성의 GPU와 프로세서 중",
        "더 {side} 쪽은 뭐고 원화로 얼마죠?|더 {side} 건 어느 부품인지랑 단가가 궁금해요.|더 {side} 부품 하나의 가격과 종류를 말해 주시겠어요?|더 {side} 쪽 종류와 그 부품 가격을 적어 줘요.|어느 제품이 더 {side} 건지 금액과 함께 알려주세요.|가격을 비교해서 더 {side} 쪽 이름과 금액을 말해 줘요.",
    ),
    "pc/fit": (
        "조립을 맡기기 전이에요.|이 구성을 그대로 쓸 생각인데|부팅할 때 문제가 생길까 봐요.|호환 검사에서 제일 신경 쓰이는 부분이에요.|제조사 기준이 궁금합니다.|두 모델의 조합을 골랐어요.|두 개 다 아직 결제 전인데요.|지금 담은 모델 그대로입니다.|조립 단계에서 막히지 않으려면|사양서보다 현재 선택을 기준으로 봤을 때",
        "제 CPU와 메인보드는|견적에 담긴 보드랑 프로세서는|현재 구성의 CPU랑 보드는|선택 목록의 메인보드와 CPU는|조립할 프로세서와 메인보드가|제가 장바구니에 넣은 보드와 CPU가",
        "호환된다고 확인됐나요?|지원 여부가 어떻게 표시돼요?|서로 맞나요? 조건이 있으면 알려 주세요.|호환성 검사 상태가 어느 단계인지 알려 줘요.|조합상 정상 동작하는지 근거가 있나요?|공식 지원이 확인된 조합인지 봐주세요.",
    ),
    "interior/budget": (
        "배송은 따로 알아볼 테니|방 꾸미는 데 얼마나 들지 정리 중이에요.|카드 일시불을 생각하는데|지금 상품 목록이 딱 마음에 들어요.|하나씩 계산하기 번거로워서요.|가구값만 지출로 적을 거예요.|두 가지를 한 번에 들이려고요.|추가 물품은 필요 없어서|회의 때 보여줄 비용이 필요해요.|결정하기 전에 예산표를 채우려고",
        "방금 추천한 책상과 의자를|지금 화면에 있는 추천 품목을|추천받은 두 가구를|이 추천 목록을|보이는 두 제품을|현재 제안한 조합을|화면의 책상 하나와 의자 하나를",
        "다 합치면 총 몇 원일까요?|같이 구매하면 합계가 어떻게 돼요?|한꺼번에 사는 경우 총액을 계산해 주세요.|전부 더한 가격이 궁금해요.|포함한 상품값 전체가 얼마죠?|모두 사면 얼마를 내게 될까요?",
    ),
    "interior/choice": (
        "시험 준비용 방에|주말에 쓸 작업방에|처음 꾸미는 자취방에|업무에 쓸 작은방에|아들 공부방에|혼자 쓰는 사무실에|서재 겸 침실에|노트북으로 일할 공간에|지금 치수를 적어 둔 방에|이사한 집의 별도 서재에",
        "둘 책상과 의자를 예산 안에서|들어갈 의자와 책상을 설정한 한도 안으로|맞는 책상 한 개와 의자 한 개를|놓을 작업용 책상과 의자를|같이 쓸 의자랑 책상을 총액과 함께|둘 가구로 책상과 의자를 예산에 맞춰서",
        "후보로 제안해 주세요. 선택은 제가 할게요.|세트로 추천해 줄 수 있어요? 금액도 부탁합니다.|같이 비교해 볼 수 있게 추천해 주세요.|우선 후보 목록으로만 보여 주세요.|고를 수 있도록 가격까지 표시해서 추천해 줘요.|추천 부탁해요. 장바구니에는 넣지 마세요.",
    ),
    "interior/fit": (
        "밤에 걸을 공간을 확보하려는데|이사 전에 가구 위치를 잡는 중이에요.|그려 둔 동선을 기준으로|잠자리 옆을 매일 지날 예정이라|도면에서 색칠한 구역을 기준으로|출입구에서 반대편까지 가려는데|방 안쪽을 오갈 때|청소기를 끌고 다니려는데|표시해 둔 통행 폭을 기준으로|문에서 책상 쪽으로 갈 때",
        "침대 끝이 통로를|지금 놓은 침대가 보행 구역을|침대가 통행로를|도면의 침대가 지나는 공간을|침대 프레임이 통로 영역을|잠자리 가구가 통로를",
        "막는지 판단해 주세요.|가로막고 있는지 도면만 보고 알려 주세요.|침범하고 있나요? 배치 검사 결과가 궁금합니다.|조금이라도 차지하는지 확인할 수 있을까요?|막아서 겹침이 생기나요?|침범하는지 계산해 주세요. 다른 가구는 제외하고요.",
    ),
}


def phrases(rng, *components):
    options = list(product(*(s.split("|") for s in components)))
    rng.shuffle(options)
    return [" ".join(str(x) for x in v) for v in options]


def pick(index, options, **kwargs):
    while options:
        q = options.pop().format(**kwargs)
        if accept(index, [q]):
            return q
    raise ValueError("새 발화 후보 부족")


def states(db, index, rng):
    choices = {k: phrases(rng, *fields) for k, fields in TEXT.items()}
    for domain, term in [("pc", "본체 예산"), ("interior", "가구 예산")]:
        choices[domain + "/first"] = phrases(
            rng,
            "다시 금액 정했어요.|결정했어요.|지출액을 정했어요.|지출 계획을 새로 세웠어요.|예산표를 고쳤어요.|다시 생각해 봤어요.|금액을 새로 합의했어요.|상한을 조정했어요.|결제 계획이 달라졌어요.|견적을 다시 검토했어요.|새로 계산한 값이에요.",
            "이번에 쓸|앞으로 적용할|제|이번 구매의|새로 정한|이번에 확정한|현재|제가 쓸",
            term
            + "을 {money}원으로 바꿔주세요.|"
            + term
            + "은 {money}원으로 확정할게요.|"
            + term
            + "을 {money}원으로 정정할게요.|"
            + term
            + "은 {money}원으로 다시 잡아줘요.|"
            + term
            + "을 {money}원으로 수정해 주세요.",
        )
        choices[domain + "/recall"] = phrases(
            rng,
            "다음 단계 전에|제가 맞게 입력했는지 보려고|확인 차원에서|정리해서 적어 두려고|잠깐만요,|계산을 시작하기 전에|금액만 다시 보게|기록이 남았는지 확인하려고|금액을 대조하려는데|한번만 더",
            "마지막으로 확정한|제가 조금 전에 정정한|새로 반영된|지금 적용 중인|방금 입력한|수정하고 난 뒤의|제일 최근에 결정한",
            term
            + "이 몇 원인지 말해 줄래요?|"
            + term
            + "만 원 단위로 알려 주시겠어요?|"
            + term
            + " 값 하나만 다시 읽어 주세요.|"
            + term
            + "이 얼마로 저장됐는지 알려 주세요.|"
            + term
            + "만 기억한 대로 적어 줘요.",
        )
    choices["pc/complex"] = phrases(
        rng,
        "부품 배분을 계산 중이에요.|나머지는 다음 달에 사려고요.|본체만 따져 볼게요.|제 계획을 한번 검산해 주세요.|금액을 원으로 정리하고 있어요.|견적이 한도 안에 드는지부터 봐요.|주요 부품부터 정했어요.",
        "본체 예산은 {a}만원이고 GPU에 {g}만원, CPU에 {c}만원을 잡았습니다.|CPU에 {c}만원과 그래픽카드에 {g}만원을 배정하고 전체 예산은 {a}만원이에요.|총예산 {a}만원에 프로세서 {c}만원, GPU {g}만원으로 생각해요.|그래픽카드와 CPU를 각각 {g}만원과 {c}만원으로 보고 본체 한도는 {a}만원입니다.|총 {a}만원을 쓸 건데 CPU는 {c}만원이고 GPU는 {g}만원이에요.",
        "초과 금액 또는 쓸 수 있는 잔액은요?|이대로 사면 얼마나 남거나 부족한지 궁금해요.|예산과 차액이 얼마인지, 초과인지도 알려주세요.|남는 돈이나 모자라는 액수를 원 단위로 알고 싶어요.|나머지 부품에 쓸 돈이나 초과액이 얼마나 되죠?|어느 정도 부족한지 아니면 얼마가 남는지 계산해줘요.",
    )
    choices["interior/complex"] = phrases(
        rng,
        "가구 두 개를 받을 때|지금 견적을 기준으로|현재 담은 것에|이 가구를 주문할 때|이사하는 날에|상품값 말고|책상과 의자를 들이면서",
        "{fee}로 {price:,}원이 추가되면|{fee}를 {price:,}원 더 낸다고 가정하면|{fee} {price:,}원이 더 들어요.|{fee} {price:,}원까지 합친다고 보면|{fee} {price:,}원을 더하면",
        "총액이 얼마고 제 한도와의 차액은요?|전체 합계와 남거나 모자라는 돈이 얼마죠?|전부 얼마이며 예산에 비해 얼마가 남거나 부족해요?|총비용이랑 예산 초과액 또는 잔액을 함께 계산해 주세요.|가구 포함 총액을 구하고 남는 돈이나 부족한 액수도 적어주세요.|합계를 내고 예산과 비교해서 넘는지 얼마나 남는지도 알려 주세요.",
    )
    for row in expanded(db, fresh=True):
        d, k = row["domain"], row["kind"]
        i = int(row.pop("id").split("-")[-1])
        if k == "memory":
            a = row["gold"]["amount"]
            while True:
                first = pick(
                    index, choices[d + "/first"], money=f"{a:,}" if i % 2 else a
                )
                last = pick(index, choices[d + "/recall"])
                whole = overlap.masked(first + last)
                if (
                    whole not in index.prior
                    and whole not in index.new
                    and not index.near(whole)
                ):
                    index.new.add(whole)
                    index.index(whole)
                    break
            row["turns"] = [first, last]
        else:
            c, g = row.pop("allocation", (0, 0))
            row["turns"] = [
                pick(
                    index,
                    choices[d + "/" + k],
                    a=row.get("survey", {}).get("budget", 0) // 10000,
                    c=c,
                    g=g,
                    side="비싼" if i % 2 == 0 else "저렴한",
                    fee="배송비" if i % 2 else "설치비",
                    price=10250 + 500 * i,
                )
            ]
        yield row


def fingerprints():
    return {
        "questions": sha(EXAM),
        "catalog": sha(ROOT / "catalog.json"),
        "index": retrieval.index_fingerprint(),
        "cards": sha(ROOT / "interior-index/meta.json"),
    }


def verify():
    manifest = json.loads(MANIFEST.read_bytes())
    if (
        not FRESH
        or manifest["hashes"] != fingerprints()
        or manifest["masked_turns"] != 1400
        or manifest["total"] != TOTAL
    ):
        raise ValueError("새 시험 봉인 확인")
    if any(
        sha(EXAM) == sha(overlap.OUT / name / "cases.jsonl")
        for name in ("site", "site-1200", "site-four")
    ):
        raise ValueError("이전 시험 재사용")


def main():
    if not FRESH or EXAM.exists() or MANIFEST.exists():
        raise ValueError("기존 문항 보존")
    rng = random.Random(28122026)
    db = catalog()
    index = overlap.Index().load(prior())
    print("기존 발화 및 대화", len(index.prior), sum(index.counts.values()), flush=True)
    rows = list(information(index, rng)) + list(states(db, index, rng))
    rng.shuffle(rows)
    for i, c in enumerate(rows):
        c["id"] = f"fresh-{c['domain']}-{c['kind']}-{i:04d}"
        c["synthetic"] = True
    validate(rows)
    utterances = [overlap.masked(q) for r in rows for q in r["turns"]]
    if len(set(utterances)) != 1400 or index.prior.intersection(utterances):
        raise ValueError("중복 확인")
    (ROOT / "catalog.json").write_bytes(encode(db))
    EXAM.write_bytes(b"".join(encode(c) for c in rows))
    manifest = {
        "hashes": fingerprints(),
        "total": len(rows),
        "masked_turns": len(utterances),
        "masked_prior": len(index.prior),
        "history": index.counts,
        "rejected": index.rejected,
        "prior_equal": 0,
        "prior_near": 0,
        "types": Counter(c["domain"] + "/" + c["kind"] for c in rows),
    }
    MANIFEST.write_bytes(encode(manifest))
    verify()
    print(len(rows), len(utterances), index.rejected)


if __name__ == "__main__":
    os.umask(0o077)
    main()
