"""별도 작성한 한글 합성 상담 사례. 금액, 비교 수치, 코드명은 모두 가상이다."""

from random import Random

DOMAINS = ("pc", "interior")
TYPES = ("info", "budget", "choice", "fit", "memory", "complex")
# 문단 키, 검색 주제, 상황, 요청, 근거에서 확인 가능한 최소 답변 단서
SOURCES = {
    "pc": [
        (
            "FW-001",
            "Framework 메모리",
            "프레임워크 노트북에 쓸 기본 램을 고르는데",
            "프로필 없이 권장되는 DDR 세대와 속도",
            "DDR5.*5600",
        ),
        (
            "FW-003",
            "Framework SSD",
            "프레임워크에 두꺼운 방열판이 달린 NVMe를 넣으려는데",
            "방열판 때문에 부족해질 수 있는 여유 치수의 종류",
            "높이|두께",
        ),
        (
            "LLM-002",
            "llama.cpp",
            "llama.cpp에서 그래픽 메모리보다 모델이 커서",
            "혼합 추론을 할 때 계층을 나눠 받는 두 연산 장치",
            "CPU&GPU",
        ),
        (
            "APL-001",
            "Apple Silicon PyTorch",
            "애플 실리콘에서 파이토치로 학습해 보려는데",
            "GPU 가속 백엔드의 영문 약칭",
            "MPS",
        ),
        (
            "MS-001",
            "DirectML",
            "DirectML용 카드 구매를 검토 중이라",
            "필수 DirectX 버전",
            "DirectX12|DX12",
        ),
        (
            "MAC-002",
            "Mac eGPU",
            "구형 맥에 eGPU를 달 계획이라",
            "지원되는 프로세서 계열과 썬더볼트 버전",
            "인텔|Intel&썬더볼트3|Thunderbolt3",
        ),
        (
            "MSI-QVL-001",
            "MSI 메모리",
            "MSI 메인보드 램 호환표를 찾는 중인데",
            "Support 다음 두 단계의 영문 메뉴 이름",
            "Compatibility&MemorySupport",
        ),
        (
            "CMP-003",
            "AMD AM5",
            "AM5 600 시리즈 보드에 라이젠 9000을 조합할 때",
            "일부 CPU에서 업데이트가 필요한 펌웨어 이름",
            "BIOS|바이오스",
        ),
        (
            "RAZER-001",
            "Razer Blade 18",
            "2026 블레이드 18 RZ09-0582x 메모리 구성을 정하는 중인데",
            "지원되는 최대 램 용량과 DDR 세대",
            "128GB|128기가&DDR5",
        ),
        (
            "RAZER-002",
            "Razer Blade 16",
            "2026 레이저 블레이드 16 RZ09-0581x에 디스크를 하나 더 사려는데",
            "슬롯 하나의 SSD 상한과 M.2 길이 규격",
            "4TB|4테라&2280",
        ),
        (
            "SAM-001",
            "Galaxy Book4 360",
            "갤럭시북4 360의 내부 구성이 헷갈려서",
            "저장장치 슬롯 총개수와 SSD 방식",
            "2개|2슬롯|두개|두슬롯&NVMe",
        ),
        (
            "NV-001",
            "NVIDIA CUDA",
            "윈도우에서 CUDA 개발 환경을 처음 잡는 중인데",
            "NVIDIA가 안내하는 IDE와 개발 툴킷 이름",
            "VisualStudio|비주얼스튜디오&CUDAToolkit|CUDA툴킷",
        ),
        (
            "ASUS-001",
            "ASUS 메모리",
            "에이수스 노트북 품번으로 메모리 구성을 알아보려는데",
            "공식 사양 메뉴와 확장 가능한 모듈 영문 규격",
            "TechSpecs&SO-DIMM|SODIMM",
        ),
        (
            "LLM-003",
            "llama.cpp Apple Silicon",
            "M 시리즈 맥에서 llama.cpp를 빌드하려는데",
            "GPU에 대응하는 애플 그래픽 프레임워크 이름",
            "Metal|메탈",
        ),
        (
            "LNV-001",
            "Lenovo RAM",
            "레노버 노트북에 납땜된 램이 있는지 살피는 중인데",
            "사용자 가이드 외의 정비 매뉴얼 영문 이름",
            "HardwareMaintenanceManual",
        ),
        (
            "AMD-001",
            "AMD ROCm",
            "라데온과 운영체제는 ROCm에서 지원한다고 해서",
            "커널 외에 대조할 GPU 구동 소프트웨어 두 종류",
            "드라이버&펌웨어",
        ),
    ],
    "interior": [
        (
            "01",
            "방 실측",
            "방 면적만 알고 실측을 시작하려는데",
            "가로와 세로 말고 표시할 출입구와 채광 위치 두 가지",
            "방문|출입문&창문|창호",
        ),
        (
            "04",
            "독립형 파티션",
            "천장 타공 없이 책상에서 침대를 가리려는데",
            "바닥에 세우는 칸막이 유형",
            "독립형|스탠드형|자립형&파티션|칸막이",
        ),
        (
            "05",
            "공부 구역",
            "시선은 안 막아도 되고 공부하는 자리만 나누고 싶어서",
            "구역을 구분할 바닥 소품과 조명 한 가지씩",
            "러그&작업등|스탠드",
        ),
        (
            "07",
            "책상 파티션",
            "책상은 바꾸지 않고 가림판을 추가할 거라",
            "기존 상판을 활용하는 부착 방식과 우선 확인할 방향",
            "부착|장착&방향",
        ),
        (
            "09",
            "Urban Concepts 레일",
            "Urban Concepts 접착식 레일 두 등급이 헷갈려서",
            "Standard와 Extra Strong 각각의 시험 하중을 kg 단위로",
            "2[.]5kg&3[.]5kg",
        ),
        (
            "10",
            "침대 프레임",
            "침대 자리를 매트리스 기준으로 잡으려다 멈췄는데",
            "외곽 치수에 포함할 머리 쪽과 가장자리 구조물 이름",
            "헤드보드|머리판&테두리|프레임",
        ),
        (
            "11",
            "수납 침대",
            "침대 옆에 다른 가구를 바짝 붙이기 전에",
            "수납 침대에서 서랍을 열 때 추가로 잴 거리",
            "인출깊이|서랍.*열.*깊이|서랍.*빠.*거리",
        ),
        (
            "12",
            "벙커침대",
            "책상이 아래에 들어가는 벙커침대를 살지 고민이라",
            "바닥 면적 외에 방과 매트리스에서 각각 확인할 수직 치수",
            "천장고|천장높이&매트리스.*두께",
        ),
        (
            "13",
            "옷장 문",
            "침대 앞 여닫이 옷장 문이 자꾸 걸려서",
            "여닫이 대신 검토할 수 있는 문과 천 가림 방식",
            "슬라이딩|미닫이&커튼",
        ),
        (
            "17",
            "의자 동선",
            "바퀴 의자 뒤에 파티션을 두고 러그도 깔 건데",
            "바퀴에 걸리기 쉬운 두 부분",
            "러그.*가장자리|러그.*끝&받침|안정대",
        ),
        (
            "19",
            "창문 배치",
            "침대 머리판을 창 밑에 옮길 거라",
            "채광 말고 창문을 가릴 때 영향을 받는 두 기능",
            "환기&개폐|열고닫|여닫",
        ),
        (
            "23",
            "책상 배선",
            "침대 옆에서 충전하고 책상에 컴퓨터를 둘 거라",
            "줄자로 위치를 표시할 전원과 통신 연결부 이름",
            "콘센트&인터넷단자|랜포트|통신단자",
        ),
        (
            "25",
            "가구 배송",
            "조립 전 가구가 엘리베이터에 들어갈지 보려고",
            "어떤 상태의 치수를 승강기 유효 폭과 높이에 대조하는지",
            "포장|박스",
        ),
        (
            "26",
            "PAX 옷장",
            "PAX 201cm 프레임에 미닫이문을 달 생각이라",
            "외부 조명이 없을 때 필요한 최소 천장고를 cm로",
            "205cm|205센티",
        ),
        (
            "27",
            "304.540.37 프레임",
            "품번 304.540.37에 맞는 매트리스를 따로 살 거라",
            "가로와 세로 크기 및 최대 두께를 cm 단위로",
            "90.*200&20cm|20센티",
        ),
        (
            "15",
            "서랍장 안전",
            "높은 서랍장을 임대 방에 놓기 전에",
            "넘어짐 방지를 위해 제조사 안내에서 확인할 고정 방식",
            "벽.*고정",
        ),
    ],
}
STOCK = {
    "pc": [
        ("그래픽카드", "길이", "성능 점수", 240),
        ("CPU 쿨러", "높이", "냉각 점수", 140),
        ("SSD", "길이", "전송 점수", 80),
        ("파워", "깊이", "효율 점수", 155),
        ("케이스", "폭", "확장 점수", 205),
        ("모니터", "가로", "화질 점수", 620),
        ("메모리", "높이", "성능 점수", 42),
        ("키보드", "가로", "타건 점수", 400),
        ("CPU", "소비전력", "연산 점수", 105),
        ("노트북", "폭", "성능 점수", 330),
    ],
    "interior": [
        ("책상", "폭", "작업 면적 점수", 1200),
        ("옷장", "깊이", "수납 점수", 550),
        ("의자", "폭", "착석 점수", 540),
        ("소파", "폭", "착석 점수", 1700),
        ("침대", "길이", "내구 점수", 2100),
        ("파티션", "폭", "차광 점수", 900),
        ("식탁", "길이", "마감 점수", 1400),
        ("서랍장", "높이", "수납 점수", 850),
        ("책장", "깊이", "수납 점수", 310),
        ("조명", "높이", "밝기 점수", 380),
    ],
}
KEEP = {
    "pc": "본체 받침대|웹캠|외장 하드|사운드바|헤드셋|공유기|마우스|캡처 보드|USB 허브|태블릿|복합기|스피커",
    "interior": "원목 협탁|이동식 행거|거실장|신발장|화장대|빨래 바구니|빔 스크린|좌식 테이블|접이식 발판|전신 거울|낮은 벤치|수납 바구니",
}
NAMES = [
    "초록빛깔",
    "산호빛",
    "첫눈",
    "큰바다",
    "하늘길",
    "이슬비",
    "솔향",
    "아침볕",
    "해질녘",
    "바닷길",
    "풀잎",
    "다래",
    "여우별",
    "반딧불",
    "해오름",
    "밤하늘",
    "도토리",
    "한낮",
    "오솔길",
    "백일홍",
    "노을빛",
    "새벽별",
    "보름달",
    "눈꽃",
    "비구름",
    "금빛",
    "은하수",
    "꽃잎",
    "조약돌",
    "하얀숲",
]
LEADS = "|하나만 여쭐게요.|잠깐,|구매 전에|지금 보니까|마지막으로|결제하기 전에|그러면|확인차 물어요.|정리 좀 할게요.|제 경우에는|결정하기 전에|일단|여기서|잠시만요.|미안한데|한 가지 더,|다른 얘긴 됐고|아 참,|혹시"
ENDS = "알려줘요.|정리해 주세요.|짧게 부탁해.|바로 확인 가능할까요?|알려 주실 수 있나요?|간단히 답해 줘.|확인 부탁드립니다.|한 번만 짚어 줘요.|한두 문장으로 부탁해요.|좀 볼 수 있을까요?|헷갈리지 않게 설명해 줘.|알 수 있을까요?|한 줄로 말해줘요.|빠뜨리지 말고 알려 줘.|정확히 부탁해요."
HINTS = "공식 안내를 기준으로|자료에 적힌 대로|제공된 문서 안에서|짐작하지 말고|명시된 범위에서만|안내문을 보고|확인 가능한 내용 중|구매 메모에 남기게|근거가 있는 부분만|별도 추측 없이|설치 전에 확인할 수 있게|공식 자료에서"
ASK_MONEY = "얼마가 남거나 모자랄지|예산 대비 잔액이나 초과액을|돈이 남는지 넘치는지 금액까지|예산과 비교해 얼마나 남거나 부족한지|잔액인지 초과인지 금액과 같이|남는 돈 또는 부족한 돈을|예산이 딱 맞는지, 남거나 넘으면 얼마인지|지갑에 남거나 더 필요한 돈을|얼마나 여유가 있거나 모자란지|예산과의 차이를 방향까지"
ACK = "확인했어요.|계속 말씀해 주세요.|그 기준으로 메모했습니다.|말씀하신 조건을 적어 둘게요.|이어서 확인할게요.|기록해 뒀어요."
MEM = (
    "recall",
    "correct",
    "keep",
    "hypothesis",
    "delta",
    "swap",
    "undo",
    "reference",
    "stale",
    "source",
)
HARD = (
    "replace",
    "fee",
    "discount",
    "stock",
    "unknown",
    "either",
    "limit",
    "conflict",
    "bundle",
    "source",
)


def pick(r, choices):
    return r.choice(choices.split("|"))


def money(r, value):
    if value % 10000 == 0 and r.randrange(2):
        return f"{value // 10000}만 원"
    return r.choice([f"{value:,}원", f"{value}원"])


def reference(domain, i):
    k, topic, scene, request, must = SOURCES[domain][i]
    return (
        ("JINBONG:CHK-" if domain == "pc" else "interior-") + k,
        topic,
        scene,
        request,
        must,
    )


def record(r, domain, kind, i):
    p = lambda s: pick(r, s)
    m = lambda n: money(r, n)
    item, attr, metric, size = r.choice(STOCK[domain])
    owned, other = r.sample(KEEP[domain].split("|"), 2)
    name, alt = r.sample(NAMES, 2)
    unit = "W" if attr == "소비전력" else "mm"
    cap = r.randrange(26, 166) * 10000
    fee = r.randrange(2, 16) * 1000
    price = cap + r.choice([-1, 1]) * r.randrange(1, 21) * 10000
    first = cap + r.choice([-1, 1]) * r.randrange(1, 17) * 10000
    more = r.randrange(1, 13) * 10000
    diff = r.choice([-15, -5, -1, 0, 1, 5, 15])
    stock = f"{item} 후보 {name}"
    ident = f"{name} {item}"
    budget = cap
    keep = None
    trial = None
    hist = []
    facts = ""
    tags = []
    needed = []
    forbidden = []
    ref = None
    amount = None
    formula = None
    outcome = None
    sub = kind

    def say(s):
        hist.extend([s, p(ACK)])

    def money_task(op, *values):
        nonlocal formula, amount
        formula = [op, *values]
        amount = values[0] - sum(values[1:]) if op == "balance" else sum(values)

    if kind == "memory":
        sub = MEM[i % len(MEM)]
    if kind == "complex":
        sub = HARD[i % len(HARD)]
    if sub in ("fee", "discount", "bundle"):
        units = r.randint(2, 4)
        price = round((cap + r.choice([-1, 0, 1]) * more) / (units * 1000)) * 1000
    if (
        sub
        in (
            "balance",
            "budget",
            "correct",
            "delta",
            "keep",
            "unknown",
            "stale",
            "replace",
            "swap",
        )
        and i // 10 % 8 == 3
    ):
        price = cap
    if sub in ("info", "source"):
        j = (i if kind == "info" else i // 10) % len(SOURCES[domain])
        ref, topic, scene, request, must = reference(domain, j)
        needed.append(must)
        budget = None
        intent = "spec"
        sub = f"source-{j:02}"
        if kind == "memory":
            keep = owned
            say(f"{scene} 이번에 쓰던 {owned}도 그대로 둘게요.")
            if r.randrange(2):
                say(f"{other}까지 남길지는 아직 모르겠네요.")
            q = f"{p('아까 그 제품 관련해서|처음 얘기한 건으로|좀 전에 말한 상황에서|처음 주제로 돌아가서|원래 문의한 내용 중')} {p(HINTS)} {request}, {p('그리고 계속 쓸 물건 이름도|재사용 확정한 물건까지|유지한다고 한 물건도 같이|그대로 둘 물건 이름까지')}"
            needed.append(owned)
        else:
            q = f"{scene} {p(HINTS)} {request},"
            if kind == "complex":
                q += f" {p('그리고|참,|추가로|하나 더,|이것과 별개로')} {p('다음 주 중|오늘 저녁에|금요일까지|토요일 아침에|이번 주 안에|내일 오후에')} {name} {item} {p('배송 확정 여부도|배달을 보장할 수 있는지도|도착을 약속해 줄 수 있는지도|수령이 확실한지도')}"
                facts = "별도 문의 상품의 배송 일정 자료 없음."
                outcome = "unknown"
        item = topic
    elif kind == "budget":
        intent = "price"
        variant = i % 4
        sub = ["balance", "sum", "refund", "pair"][variant]
        facts = f"{ident} 단가 {price:,}원. 별도 비용 없음."
        if variant == 0:
            q = f"{ident} 하나에 {m(cap)} {p('쓸 수 있는데|잡았어요.|한도예요.|남겨 뒀어요.')} {p(ASK_MONEY)}"
            money_task("balance", cap, price)
        elif variant == 1:
            budget = None
            n = r.randint(2, 6)
            q = f"{ident} {n}개를 {p('한 번에 사면|같이 결제한다면|장바구니에 넣으면|묶어서 주문할 때')} {p('전체 결제액을|총액만|몇 원이 필요한지|결제할 합계를')}"
            money_task("total", *[price] * n)
        elif variant == 2:
            budget = None
            q = f"{ident} 하나에 {m(fee)} {p('할인권을 적용하면|즉시 할인이 붙을 때|쿠폰을 쓰면|에누리를 받으면')} {p('실구매가만|결제할 돈을|최종 가격만|내야 하는 액수를')}"
            money_task("total", price, -fee)
        else:
            facts += f" 같은 품목 {alt} 단가 {fee * 10:,}원."
            q = f"{item} {name}, {alt} {p('하나씩 사려고요.|각각 한 개예요.|두 가지 한 개씩 담고')} 한도가 {m(cap)}면 {p(ASK_MONEY)}"
            money_task("balance", cap, price, fee * 10)
    elif kind == "fit":
        sub = attr
        budget = None
        intent = "compatibility"
        limit = size + diff
        facts = f"{ident} {attr} {size}{unit}. 한도와 같아도 조건 충족. 다른 조건은 검토 범위 밖."
        q = f"{ident} {attr} {p('제한이|상한선이|최대치가|한도가|허용 범위가')} {limit}{unit}{p('까지래요.|예요.|입니다.|로 정해졌어요.')} {p('이 조건만 통과하는지|이 기준에 맞을지|수치상 가능한지|한도를 넘는지 아닌지|이 한 가지 조건을 충족하는지')}"
        outcome = "fit" if diff >= 0 else "over"
    elif kind == "choice" or sub in ("either", "limit", "stock", "conflict"):
        intent = "recommend"
        best, low = r.sample([name, alt], 2)
        high = r.randint(76, 99)
        lowprice = cap - more
        highprice = cap + r.choice([0, -1, 1]) * fee
        lowdim = size - r.randint(1, 10)
        highdim = size + diff
        if sub == "stock":
            highprice = cap - fee
        if sub == "conflict":
            highprice = cap + fee
            lowprice = cap + more
        entries = [
            f"{best} {highprice:,}원, {metric} {high}점",
            f"{low} {lowprice:,}원, {metric} {high - r.randint(1, 22)}점",
        ]
        cond = ""
        if sub == "stock":
            entries[0] += ", 품절"
            entries[1] += ", 재고 있음"
            cond = p("재고가 있는 것만 보고|품절은 빼고|지금 살 수 있어야 하고")
        if sub == "limit":
            entries[0] += f", {attr} {highdim}{unit}"
            entries[1] += f", {attr} {lowdim}{unit}"
            cond = f"{attr} {size}{unit} 이하에서"
        if sub == "either":
            cond = f"{best} 제외하고"
        r.shuffle(entries)
        facts = (
            f"{item} 후보. "
            + " / ".join(entries)
            + ". 점수가 높을수록 우수. 가격은 결제 총액."
        )
        q = f"{stock}, {alt} {p('비교해서|놓고 볼 때|중에서|살펴보고')} {p('예산|한도|결제 상한')} {m(cap)} 안에 {cond} {metric} {p('제일 높은 이름 하나만,|우선으로 한 개만,|높은 쪽 이름을,|기준으로 가장 나은 한 가지를,')} {p('없으면 후보 없음으로|못 고르면 불가라고|안 되면 둘 다 안 된다고')}"
        winner = (
            best
            if highprice <= cap
            and sub not in ("stock", "either")
            and (sub != "limit" or diff <= 0)
            else low
        )
        if sub == "conflict":
            outcome = "none"
        else:
            needed.append(winner)
            forbidden.append(alt if winner == name else name)
        tags = ["choice", name, alt]
    elif kind == "memory":
        keep = owned
        facts = f"{ident} 단가 {price:,}원. 별도 비용 없음."
        intent = "recall" if sub == "recall" else "price"
        limit = first if sub in ("correct", "delta", "undo") else cap
        if sub == "delta":
            limit = cap - more
        reuse = other if sub == "keep" else owned
        setup = p("계속 쓸 물건|재사용할 물건|유지할 물건")
        if r.randrange(3) == 0:
            say(f"{setup}으로 {reuse} 메모해 주세요.")
            say(f"{item} 쪽은 {m(limit)}까지 생각하고 있어요.")
        elif r.randrange(2):
            say(f"{item} 예산이 {m(limit)}인데, {reuse} 하나는 계속 쓸게요.")
        else:
            say(f"{reuse} 재사용할 거고요. {item}에 쓸 돈은 {m(limit)}입니다.")
        if sub in ("undo", "recall", "stale") and i // 10 % 2:
            say(f"방금 정한 {item} 예산은 배송비를 제외한 상품 기준이에요.")
        if sub == "recall":
            say(f"{ident} 후보로 메모해 주세요.")
            q = f"{p('다른 거 보기 전에|결제는 미루고|가격 빼고|주문은 아직이고')} {name} 쪽 {p('한도와|처음 잡은 금액이랑|확정한 예산하고')} {p('그대로 쓸 물건 이름을|다시 안 사는 물건까지|재사용품 이름만')}"
            needed.append(owned)
            money_task("total", cap)
        elif sub == "correct":
            intent = "change"
            q = f"{p('아까 액수는 실수고|생각이 바뀌어서|처음 금액은 취소하고|예산을 다시 잡을게요.')} {m(cap)}{p(' 한도로 바꿔요.|까지로 정정할게요.| 한도로 확정해요.')} {name} 한 개 기준으로 {p(ASK_MONEY)}"
            money_task("balance", cap, price)
        elif sub == "keep":
            intent = "change"
            q = f"{p('아까 재사용 얘기는 취소,|남길 물건을 바꿀게요.|유지 품목 다시요.')} {owned}만 남기고 {name} {p('하나를 사면|한 개 결제 후|한 개만 담아서')} {p(ASK_MONEY)}, {p('유지품 이름도|남긴 물건도|계속 쓸 것도')}"
            needed.append(owned)
            money_task("balance", cap, price)
        elif sub == "hypothesis":
            intent = "what_if"
            trial = first
            q = f"{p('기존 조건은 유지하고|예산 저장은 하지 말고|확정 금액은 그대로,|실제 변경 없이')} {m(trial)} {p('가정이면|쓴다고 치면|한도라고 가정할 때')} {name} 한 개 기준으로 {p(ASK_MONEY)}"
            money_task("balance", trial, price)
        elif sub == "delta":
            intent = "change"
            q = f"{p('원래 예산에|처음 한도에|말한 액수에')} {m(more)} {p('더 보탤게요.|추가 확정이요.|더 쓰기로 했어요.')} {name} 하나로 {p(ASK_MONEY)}"
            money_task("balance", cap, price)
        elif sub == "swap":
            intent = "upgrade" if domain == "pc" else "change"
            quote = cap - more
            old = (quote // 30000) * 10000
            price = old + more + r.choice([-fee, 0, fee])
            facts = f"{ident} 단가 {price:,}원. 별도 비용 없음."
            say(f"처음 합계 {m(quote)}에 {m(old)}짜리 {item} 한 개가 포함됐어요.")
            q = f"{p('다른 구성 그대로|나머지는 손대지 말고|기존 걸 빼고')} 그 자리만 {name} {p('한 개로 교체하면|하나로 바꿔서|한 개를 넣으면')} {p(ASK_MONEY)}"
            money_task("balance", cap, quote - old, price)
        elif sub == "undo":
            say(f"한도를 {m(cap)}까지 바꿔 볼까 했는데 아직 고민이에요.")
            budget = first
            q = f"{p('방금 가정은 잊고|고민한 액수는 빼고|바꿀까 한 금액 말고')} {p('처음 정한 한도에서|최초 예산으로|원래 조건에서')} {name} 한 개 사면 {p(ASK_MONEY)}"
            money_task("balance", first, price)
        elif sub == "reference":
            intent = "price"
            order = r.randrange(2)
            names = [name, alt]
            facts += f" {alt} 단가 {first:,}원."
            say(f"후보는 순서대로 {name}, {alt}입니다.")
            q = f"{p('두 가지 중|조금 전에 적은 목록에서|아까 후보 중에')} {p('앞에 말한 것|첫 번째 후보|맨 앞 제품') if not order else p('뒤에 말한 것|두 번째 후보|마지막 제품')} 한 개 기준 {p(ASK_MONEY)}, {p('상품명도 함께|고른 이름까지|어느 제품인지도')}"
            if first == price:
                return None
            needed.append(names[order])
            money_task("balance", cap, [price, first][order])
        else:
            say(f"{other} 재구매에는 따로 {m(first)} 잡았어요. 이건 별도예요.")
            q = f"{p('별도 비용은 섞지 말고|추가 구매랑 분리해서|두 예산 합치지 말고')} {item} {name} {p('하나 결제하면|한 개 기준으로|한 개만 담을 때')} {p(ASK_MONEY)}"
            money_task("balance", cap, price)
    else:
        intent = "price"
        facts = f"{ident} 한 개 {price:,}원."
        if sub == "replace":
            intent = "upgrade" if domain == "pc" else "change"
            quote = cap - fee
            old = (quote // 20000) * 10000
            price = old + fee + r.choice([-fee, 0, more])
            facts = f"{ident} 한 개 {price:,}원."
            if i % 20 == 0:
                # 기존 견적의 빈 금액을 전부 새 부품 값으로 착각하는 실수를 검사한다.
                cap = r.randrange(165, 281) * 10000
                budget = cap
                quote = cap - r.randrange(30, 101) * 10000
                old = r.randrange(10, 46) * 10000
                price = cap - quote + old + r.choice([-more, 0, more])
                item = (
                    r.choice(["그래픽카드", "CPU", "SSD", "GPU"])
                    if domain == "pc"
                    else r.choice(["책상", "옷장", "침대", "의자"])
                )
                facts = f"{name} {item} 한 개 {price:,}원."
                sub = "upgrade_room"
            q = f"{p('전체 예산은|한도는|쓸 돈은')} {m(cap)}, 기존 총액 {m(quote)}에 {item} {m(old)} 포함이에요. {p('원래 걸 빼고|추가 구매 없이|그 부분만')} {name} 한 개로 교체하면 {p(ASK_MONEY)}"
            money_task("balance", cap, quote - old, price)
        elif sub == "unknown":
            facts += " 추가 요금 미정. 무료 여부도 알 수 없음."
            extra = p("출장비|배송료|설치비|주말 배송비|추가 포장비|도서 지역 운임")
            q = f"{ident} 하나 {p('예산|한도')} {m(cap)}에서 {extra} {p('빼면|제외 시|일단 빼고')} {p(ASK_MONEY)}, {extra}까지 넣은 {p('총액 확정 여부도|최종 결제가도 확정 가능한지|전체 금액을 단정할 수 있는지도')}"
            outcome = "unknown"
            money_task("balance", cap, price)
        else:
            n = units
            if sub == "fee":
                mod = f"{p('배송비|포장비|설치비')} {m(fee)}은 {p('한 번만 더하고|묶음 전체에 한 번 붙고|건당 말고 전체에 붙고')}"
                cost = fee
            elif sub == "discount":
                mod = f"{p('상품마다|개당|하나당')} {m(fee)}씩 {p('할인받고|깎아 주고|쿠폰을 적용하고')}"
                cost = -fee * n
            else:
                mod = f"{m(fee)} {p('쿠폰은 전체에 한 번만|장바구니 할인 한 번만|일괄 할인 딱 한 번')} 받고 배송료 {m(more)} 한 번 붙고"
                cost = more - fee
            q = f"{ident} {n}개 살 때 {mod} {p('예산|총한도|전체 한도')} {m(cap)} 기준 {p(ASK_MONEY)}"
            money_task("balance", cap, *[price] * n, cost)
    if kind == "memory" and sub == "keep" and i // 10 % 2:
        # 마지막 질문에서 상품을 반복하지 않는 조건 복구
        say(f"{ident} 하나만 사는 걸로 생각하고 있어요.")
        q = f"{p('유지할 물건을 바꿔요.|아까 재사용 결정은 취소하고|남길 물건 정정할게요.')} {owned}만 유지할게요. {p('아까 정한 금액과|현재 예산이랑|제 한도,')} {p('다시 살 필요 없는 물건 이름을|이제 남겨 둘 물건을|계속 쓸 물건까지')}"
        money_task("total", cap)
        sub = "change_keep"
    question = " ".join((p(LEADS) + " " + q + " " + p(ENDS)).split())

    label = {
        "intent": intent,
        "budget_krw": budget,
        "keep": [keep] if keep else [],
        "trial_budget_krw": trial,
    }
    return {
        "domain": domain,
        "turns": hist + [question],
        "facts": facts,
        "synthetic": True,
    }, {
        "category": kind,
        "family": sub,
        "group": f"{sub}/{item}",
        "core": i < 1000,
        "plan": label,
        "evidence": ref,
        "terms": needed,
        "reject": forbidden,
        "amount": amount,
        "formula": formula,
        "outcome": outcome,
        "tags": tags,
    }


def build(index):
    for domain in DOMAINS:
        for kind in TYPES:
            rng = Random("buildwise-new-1/" + domain + "/" + kind)
            for i in range(10000 if kind in TYPES[-2:] else 1000):
                for _ in range(500):
                    case = record(rng, domain, kind, i)
                    if case and index.accept(case[0]["turns"]):
                        yield case
                        break
                else:
                    raise ValueError((domain, kind, i))
