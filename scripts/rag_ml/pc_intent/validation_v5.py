"""Standalone fictional V5 development data. No generator or inference imports."""

from scenarios import example

ROUTE_QUESTIONS = {
    "compare": (
        "아까 본 모니터 두 대 중 색을 더 넓게 표현하는 게 어느 건가요?",
        "모양이 똑같아 보이는데 키보드 신형하고 구형은 뭐가 바뀌었나요?",
        "그래픽카드 후보 둘 다 살펴봤어요. 둘 사이에 소음 차이가 큰가요?",
        "첫 노트북과 두 번째 노트북의 배터리 시간을 나란히 보고 싶습니다.",
        "본체 두 종류 중 확장하기 더 편한 쪽이 궁금하네요.",
        "저장 장치 두 개 골랐는데 쓰기 속도 면에서 우위가 있는 쪽은요?",
    ),
    "price": (
        "옵션에서 모니터 받침대를 다른 걸로 고르면 더 내는 돈이 있나요?",
        "학생 할인을 적용하면 선택한 노트북의 최종 결제액은요?",
        "본체에 무선 랜을 추가하려는데 별도 요금인지요?",
        "저 CPU는 박스 없이 구매할 때 금액을 알 수 있을까요?",
        "마우스랑 패드를 세트로 주문하려고 합니다. 총 얼마를 보내면 되죠?",
        "이 키보드는 기본 금액에 스위치 선택 비용까지 들어 있나요?",
    ),
    "compatibility": (
        "집에 있는 맥북에서 저 허브를 통해 외부 화면 두 개 연결이 가능할까요?",
        "완제품 컴퓨터에 별도로 산 그래픽카드를 달 수 있는지 봐 주세요.",
        "이 모니터에도 제 책상에 달아 놓은 암을 쓸 수 있을지 모르겠어요.",
        "기존에 쓰던 CPU 쿨러를 새 보드로 옮겨도 장착 구멍이 맞으려나요?",
        "제 노트북과 이 충전기가 전력 규격상 같이 써도 되는 건가요?",
        "이 파워 케이블을 구입 예정인 그래픽카드 단자에 꽂을 수 있을까요?",
    ),
    "spec": (
        "사진에 보이는 스피커가 모니터 자체에 내장돼 있어요?",
        "상품 설명의 노트북 화면은 빛 반사를 줄인 패널인가요?",
        "이 보드에 그래픽카드 꽂는 슬롯 수를 알고 싶습니다.",
        "완성품에 설치되는 파워 제조사가 어딘지 알 수 있을까요?",
        "마우스 케이블 길이가 대략 몇 센티쯤 될까요?",
        "키보드를 뒤집었을 때 높이 조절 다리가 달려 있나요?",
    ),
    "stock": (
        "출고 가능한 메인보드가 지금은 몇 장 정도 남았나요?",
        "세일 중인 마우스 흰색은 전부 소진된 건가요?",
        "아까 올린 케이스 새 물량은 몇 월쯤 풀릴까요?",
        "그 노트북은 지점에 가면 바로 살 수 있는 수량이 있습니까?",
        "이번에 들어온 그래픽카드는 이미 예약분으로 다 나갔어요?",
        "회사에서 동일한 키보드 스무 대를 찾는데 한꺼번에 확보되나요?",
    ),
    "support": (
        "노트북 액정이 갈라졌는데 유상 수리 신청하려면 어떻게 하나요?",
        "제 모니터 전원이 들어왔다 나갔다 해서 보증 처리를 받고 싶어요.",
        "그래픽카드 고장으로 접수하면 점검 비용이 발생합니까?",
        "본체가 도착한 날부터 켜지지 않습니다. 초기 불량 신고할게요.",
        "키가 한 개 빠진 키보드도 서비스센터에서 고쳐 주나요?",
        "새 마우스에 스크롤 문제가 있는데 어디로 보내서 교환받죠?",
    ),
    "recommend": (
        "기숙사에서 쓸 건데 조용한 키보드 중 하나 골라 주시겠어요?",
        "여러 화면 띄워 놓고 개발하기 편한 모니터가 뭐가 있을까요?",
        "작업실에서 자주 들고 옮길 만한 본체 제품을 몇 개 알려 주세요.",
        "처음 PC 게임 시작하는 학생이 쓸 마우스로 뭐가 좋을까요?",
        "오래된 사진을 따로 보관할 외장 드라이브를 추천받고 싶습니다.",
        "영상을 편집하는데 지금 구입할 만한 그래픽카드가 있을지요?",
    ),
}


def development():
    for intent, questions in ROUTE_QUESTIONS.items():
        for i, question in enumerate(questions, 1):
            yield {
                "source": "authored_route",
                "task": "route",
                "group": f"dev5-route-{intent}-{i}",
                "turns": [question],
                "target": {"intent": intent},
            }
    for i, (turns, fields) in enumerate(plans(), 1):
        yield example("authored", f"dev5-plan-{i:03}", turns, **fields)


def plans():
    def case(intent, *turns, **fields):
        return list(turns), {"intent": intent, **fields}

    yield case(
        "build",
        "가게 카운터에 둘 컴을 조립해 주세요. 문서 작업용이고 화면은 따로 있어서 본체에만 880,000원 쓸래요.",
        uses=["문서 작업"],
        scope="tower",
        budget_krw=880000,
    )
    yield case(
        "build",
        "아이와 쓸 조립식 PC를 알아봐요. 합계는 백사십칠만 원이요.",
        "주 용도와 구매할 품목을 말씀해 주세요.",
        "마크를 주로 하고 모니터까지 필요합니다.",
        uses=["마인크래프트"],
        scope="with_monitor",
        budget_krw=1470000,
    )
    yield case(
        "build",
        "새 데스크톱 상한은 만원 기준 196입니다. 기존 파워를 쓸 거예요.",
        "어떻게 사용하실 건가요?",
        "주로 프리미어 프로죠. 용도는 그게 다예요.",
        budget_krw=1960000,
        keep=["파워"],
        uses=["프리미어 프로"],
    )
    yield case(
        "build",
        "발로용으로 새 PC를 맞출게요. 제 모니터는 180Hz FHD고 목표는 초당 150프레임입니다. 지출은 158만원 이내요.",
        budget_krw=1580000,
        uses=["발로란트"],
        resolution="FHD",
        hz=180,
        fps=150,
    )
    yield case(
        "build",
        "조립 본체 값으로만 이백삼만 원을 잡았습니다. 검은색이 좋아요.",
        scope="tower",
        prefer=["블랙"],
        budget_krw=2030000,
        ask="usage",
    )
    yield case(
        "build",
        "밤에 쓸 조립 컴퓨터라 팬이 조용했으면 합니다. 하는 일은 코딩인데 상한은 못 잡았어요.",
        prefer=["저소음"],
        uses=["코딩"],
        ask="budget",
    )
    yield case(
        "build",
        "책상이 좁아 소형 조립 컴을 원합니다. 합쳐서 127만 원입니다.",
        "어떤 프로그램 쓰시나요?",
        "사진 보정이 메인이고 문서 작업은 가끔 합니다.",
        uses=["사진 보정", "문서 작업"],
        prefer=["소형"],
        budget_krw=1270000,
    )
    yield case(
        "build",
        "블렌더를 쓸 조립 견적 좀 부탁드려요. 모두 265만원에 카드 몫은 구십칠만원입니다.",
        budget_krw=2650000,
        gpu_krw=970000,
        uses=["블렌더"],
    )
    yield case(
        "build",
        "컴퓨터 새로 조립하려는데 170까지 생각해요. 만원이 단위예요.",
        "모니터도 사시나요?",
        "롤을 할 거고 화면도 이 돈으로 사야 할지는 아직 몰라요.",
        budget_krw=1700000,
        uses=["리그 오브 레전드"],
        ask="scope",
    )
    yield case(
        "build",
        "새 본체 살 건데 화면은 빼고요. 4K 영상 편집하고 SSD는 옮겨 달려 합니다. 금액은 얼마나 잡을지 모르겠어요.",
        scope="tower",
        resolution="4K",
        uses=["영상 편집"],
        keep=["SSD"],
        ask="budget",
    )
    yield case(
        "build",
        "게임 방송할 데스크톱에 화면까지 천천히 장만하려고요. 합계 이백오십팔만 원 선입니다. AMD는 제외해요.",
        budget_krw=2580000,
        scope="with_monitor",
        uses=["게임 방송"],
        exclude=["AMD"],
    )
    yield case(
        "build",
        "오토캐드용 PC 한 대 조립 견적 부탁해요. 모니터도 새로 살지 말지 애매합니다. 일단 1,830,000원이 한계예요.",
        budget_krw=1830000,
        uses=["오토캐드"],
        ask="scope",
    )
    yield case(
        "build",
        "모니터를 사는 비용도 예산에 넣어 데스크톱 한 대 조립해요. 149만원까지만 지출합니다.",
        scope="with_monitor",
        budget_krw=1490000,
        ask="usage",
    )
    yield case(
        "build",
        "새 컴 조립에 전부 211만원 쓸 거고 화면은 갖고 있습니다. 본체만요.",
        "자주 하는 게임은요?",
        "로아를 주로 하고 가끔 배그도 돌려요.",
        uses=["로스트아크", "배틀그라운드"],
        budget_krw=2110000,
        scope="tower",
    )

    yield case(
        "upgrade",
        "부팅용 SSD만 바꾸고 싶어요. 비용은 총액 65,000원 선입니다.",
        items=["SSD"],
        budget_krw=65000,
        ask="usage",
    )
    yield case(
        "upgrade",
        "집 컴에 쓰던 CPU는 남겨 놓고 메인보드를 교체해요. 코딩용이고 22만 원까지만 쓸래요.",
        items=["메인보드"],
        keep=["CPU"],
        uses=["코딩"],
        budget_krw=220000,
    )
    yield case(
        "upgrade",
        "영상 편집하는 컴퓨터 램만 늘릴게요. 다 합쳐 138,000원 선이에요.",
        items=["메모리"],
        uses=["영상 편집"],
        budget_krw=138000,
    )
    yield case(
        "upgrade",
        "그래픽 업그레이드하려고요. 글카에 팔십사만 원까지 내겠습니다.",
        "사용 환경은요?",
        "QHD에서 오버워치 2 해요.",
        gpu_krw=840000,
        items=["그래픽카드"],
        resolution="QHD",
        uses=["오버워치 2"],
    )
    yield case(
        "upgrade",
        "CPU 쿨러 교체하려고 문의해요. 오토캐드 쓰는데 저소음으로 갈래요. 금액은 고민 중이에요.",
        items=["CPU 쿨러"],
        prefer=["저소음"],
        uses=["오토캐드"],
        ask="budget",
    )
    yield case(
        "upgrade",
        "메이플용 본체를 업그레이드할래요. 지금 쓰는 케이스, SSD는 그대로 둘게요. 한도 102만원입니다.",
        uses=["메이플스토리"],
        keep=["케이스", "SSD"],
        budget_krw=1020000,
    )
    yield case(
        "upgrade",
        "PC 부품 교환 건인데요.",
        "어떤 걸 교환하실까요?",
        "파워만 새로 사려 합니다. 교체비까지 십육만원으로 돼요?",
        budget_krw=160000,
        items=["파워"],
        ask="usage",
    )
    yield case(
        "upgrade",
        "쓰던 코딩용 컴에서 케이스를 더 작은 걸로 교체해요. 예산은 9만 5천 원입니다.",
        items=["케이스"],
        prefer=["소형"],
        uses=["코딩"],
        budget_krw=95000,
    )
    yield case(
        "upgrade",
        "블렌더 돌리는 기계를 좀 손보고 싶습니다. CPU를 바꾸고 램만 재활용해요.",
        items=["CPU"],
        keep=["메모리"],
        uses=["블렌더"],
        ask="budget",
    )
    yield case(
        "upgrade",
        "게임 방송 때문에 그래픽카드 바꿀 거예요. 총 108만원 중 카드로 쓸 수 있는 몫이 82만입니다.",
        items=["그래픽카드"],
        uses=["게임 방송"],
        budget_krw=1080000,
        gpu_krw=820000,
    )

    yield case(
        "change",
        "새 PC에 램하고 SSD는 가져다 씁니다.",
        "재사용할 부품이 더 있나요?",
        "램을 동생 줘서 SSD만 재사용으로 남겨 주세요.",
        keep=["SSD"],
    )
    yield case(
        "change",
        "조용한 제품으로 보고 인텔은 피할게요.",
        "반영하겠습니다.",
        "아무 제조사든 살 수 있어요. 소음 얘기는 그대로 두시죠.",
        prefer=["저소음"],
    )
    yield case(
        "change",
        "예산 226만으로 모니터도 구입해요.",
        "구입 목록 보시겠어요?",
        "화면을 얻었거든요. 같은 돈으로 본체만 사는 걸로 변경합니다.",
        scope="tower",
        budget_krw=2260000,
    )
    yield case(
        "change",
        "AMD 제외에 흰색으로 맞춰 주세요.",
        "두 조건 기억하겠습니다.",
        "보니까 색깔은 뭐든 상관없네요. 회사 제한만 두죠.",
        exclude=["AMD"],
    )
    yield case(
        "change",
        "이전에 쓰던 메인보드를 살릴 생각입니다.",
        "다른 건요?",
        "보드를 팔기로 했어요. 쓰던 거 가져갈 계획 자체를 취소할게요.",
    )
    yield case(
        "change",
        "본체에 162만 원 한도로 생각합니다.",
        "화면을 이미 갖고 계신가요?",
        "생각이 달라졌어요. 그 돈 안에 모니터까지 구입하는 걸로 할래요.",
        scope="with_monitor",
        budget_krw=1620000,
    )
    yield case(
        "change",
        "다빈치 리졸브용에 저장장치는 SSD 하나 재활용할게요. 저전력이 좋아요.",
        "추가 요청 있나요?",
        "SSD 가져간다는 것만 없던 일로 하죠.",
        uses=["다빈치 리졸브"],
        prefer=["저전력"],
    )
    yield case(
        "change",
        "파워는 재사용이고 소형에 무조명으로요.",
        "세 가지 다 적용되게 볼까요?",
        "조명이 있어도 좋고 커도 돼요. 파워 옮기는 것만 부탁해요.",
        keep=["파워"],
    )
    yield case(
        "change",
        "배틀그라운드를 주로 하고 가끔 코딩했는데요.",
        "앞으로도 같으세요?",
        "이제 게임 안 합니다. 코딩 용도만 남겨 줘요.",
        uses=["코딩"],
    )
    yield case(
        "change",
        "전부 242만원 중 96만 원은 글카 몫입니다.",
        "배분을 손보고 싶으세요?",
        "네 카드만 8만원 덜 써서 88만원으로 확정할게요.",
        budget_krw=2420000,
        gpu_krw=880000,
    )
    yield case(
        "change",
        "화면은 QHD에 주사율이 120이었어요.",
        "지금도 그걸 쓰세요?",
        "네 근데 정정합니다. 주사율이 144Hz네요.",
        resolution="QHD",
        hz=144,
    )
    yield case(
        "change",
        "전체 179, GPU 62로요. 전부 만원 기준입니다.",
        "어떤 부분 바꾸실래요?",
        "총액만 191로 수정 확정이요.",
        budget_krw=1910000,
        gpu_krw=620000,
    )
    yield case(
        "change",
        "코딩용 데스크톱은 139만원까지 봐요.",
        "153만 원에 맞춰 보는 게 어떨까요?",
        "잠시 대안으로만 볼게요.",
        "이제 결정하셨는지요?",
        "방금 제안한 153만원을 정식 상한으로 올려 주세요.",
        uses=["코딩"],
        budget_krw=1530000,
    )
    yield case(
        "change",
        "저소음에 검은색을 선호했어요.",
        "그대로인가요?",
        "둘 다 필요 없어요. 그 조건들은 목록에서 없애 주세요.",
    )
    yield case(
        "change",
        "문서 작업용이고 본체만 110만원 생각해요.",
        "한도 유지인가요?",
        "금액은 정하지 않은 상태로 되돌릴게요. 용도랑 범위만 유지합니다.",
        uses=["문서 작업"],
        scope="tower",
    )
    yield case(
        "change",
        "SSD는 들고 갈게요. 화이트가 좋아요.",
        "더 알려 주실 게 있나요?",
        "SSD 대신 파워를 가져가고 색상은 블랙으로 변경해요.",
        keep=["파워"],
        prefer=["블랙"],
    )

    yield case(
        "what_if",
        "아까 전체 230만원, 글카 75만원으로 설정했죠.",
        "계산 더 해 드릴까요?",
        "전체를 204로 두는 경우를 미리 보고 싶어요. 만원이고 아직은 원안 유지입니다.",
        budget_krw=2300000,
        gpu_krw=750000,
        trial_budget_krw=2040000,
    )
    yield case(
        "what_if",
        "GPU에 오십팔만원을 배정합니다. 총액은 일단 안 정하죠.",
        "배정액을 바꾸려고 하세요?",
        "카드에만 칠십만 원까지 쓴다면 어떨지 보는 거예요.",
        gpu_krw=580000,
        trial_gpu_krw=700000,
    )
    yield case(
        "what_if",
        "본체에 1,460,000원만 쓸 예정이에요.",
        "한도를 159만 원까지 늘릴까요?",
        "변경은 나중에요. 그때 가능한 구성을 따로 보고 싶어요.",
        scope="tower",
        budget_krw=1460000,
        trial_budget_krw=1590000,
    )
    yield case(
        "what_if",
        "200만원으로 코딩과 문서 작업을 합니다. 코딩이 우선입니다.",
        "상한이 확실한가요?",
        "185만원이라면 어떤 구성이 될지도 알려 주시겠어요?",
        budget_krw=2000000,
        uses=["코딩", "문서 작업"],
        trial_budget_krw=1850000,
    )
    yield case(
        "what_if",
        "전체 백팔십이만 원, 그래픽카드 육십일만 원으로 해요.",
        "더 쓰는 경우도 보여 드릴까요?",
        "둘 다 올린 전체 215만원과 카드 78만원을 가정만 하죠.",
        budget_krw=1820000,
        gpu_krw=610000,
        trial_budget_krw=2150000,
        trial_gpu_krw=780000,
    )
    yield case(
        "what_if",
        "조립은 화면 포함 236만원 안에 합니다.",
        "조건에 변동이 있나요?",
        "총 198만원 정도로 줄인다면요?",
        "원안에 반영할까요?",
        "아뇨. 두 금액에 따른 차이만 궁금해요.",
        scope="with_monitor",
        budget_krw=2360000,
        trial_budget_krw=1980000,
    )
    yield case(
        "what_if",
        "글카 후보가 뭐였죠? QHD에서 로아 해요.",
        "RX 7700 XT와 RTX 4070입니다.",
        "채택은 안 할 건데 뒷번호 제품을 달면 어떨지 궁금해요.",
        uses=["로스트아크"],
        resolution="QHD",
        items=["RTX 4070"],
    )
    yield case(
        "what_if",
        "영상 편집용으로 298만 원이고 그중 글카에 97만 원 잡았습니다.",
        "그래픽으로 84만원은 어떠세요?",
        "그 배분을 잠시 가정해서 다른 부품에 쓸 돈을 봅시다.",
        uses=["영상 편집"],
        budget_krw=2980000,
        gpu_krw=970000,
        trial_gpu_krw=840000,
    )
    yield case(
        "what_if",
        "집에 있는 메모리는 계속 쓰고 총액은 126만 원입니다.",
        "다른 예산으로도 비교할까요?",
        "139만원이 상한이라고 치고 계산해 보셔요. 원래 금액은 그대로요.",
        keep=["메모리"],
        budget_krw=1260000,
        trial_budget_krw=1390000,
    )
    yield case(
        "what_if",
        "전체 얼마를 쓸지는 모르지만 GPU로 69만 원 한도를 잡았어요.",
        "다른 액수도 검토하시나요?",
        "카드에 750,000원을 쓴다는 가정에서 계산 부탁드려요.",
        gpu_krw=690000,
        trial_gpu_krw=750000,
    )

    yield case(
        "recall",
        "화면까지 모두 173만원이 최대예요.",
        "본체만 따로 볼까요?",
        "아직은 바꾸지 말고 처음 조건이 어떤지 말해 주세요.",
        scope="with_monitor",
        budget_krw=1730000,
    )
    yield case(
        "recall",
        "램, 파워를 가지고 와서 다시 쓸 생각입니다.",
        "추가 장비는요?",
        "제가 들고 간다고 했던 두 가지 이름부터 확인할게요.",
        keep=["메모리", "파워"],
    )
    yield case(
        "recall",
        "조립 컴은 검은색으로 보고 전기를 적게 쓰면 좋겠어요.",
        "조건 두 개를 적었습니다.",
        "제 취향으로 적어 둔 내용이 뭐였죠?",
        prefer=["블랙", "저전력"],
    )
    yield case(
        "recall",
        "총예산 214만, 그래픽카드 상한 66만입니다.",
        "제안 하나 드려도 될까요?",
        "다른 배분을 듣고 싶어요.",
        "전체 190만에 카드는 55만원이면 어떠세요?",
        "제안은 보류할게요. 제가 설정한 숫자만 다시 읽어 주세요.",
        budget_krw=2140000,
        gpu_krw=660000,
    )
    yield case(
        "recall",
        "FHD에서 144프레임을 목표로 롤을 하려고요. 화면은 165헤르츠입니다.",
        "네 확인했습니다.",
        "제가 말했던 주사율하고 게임 목표치가 각각 어떻게 되죠?",
        resolution="FHD",
        hz=165,
        fps=144,
        uses=["리그 오브 레전드"],
    )
    yield case(
        "recall",
        "용도는 코딩에 가끔 사진 보정이에요.",
        "가격대는요?",
        "잠깐만요. 주로 쓴다고 말씀드린 게 뭐였는지부터 볼래요.",
        uses=["코딩", "사진 보정"],
    )
    yield case(
        "recall",
        "모니터 안 사고 본체만, 전체 197만으로 정할게요.",
        "그대로 진행할까요?",
        "총액은 208만으로 바꿔 줘요.",
        "수정해 두겠습니다.",
        "최종적으로 얼마에 뭐 사기로 한 거였죠?",
        budget_krw=2080000,
        scope="tower",
    )
    yield case(
        "recall",
        "인텔은 빼고 SSD 재활용입니다.",
        "조건을 저장했어요.",
        "제가 제외한 회사와 갖고 가는 부품 알려 주실래요?",
        exclude=["인텔"],
        keep=["SSD"],
    )

    yield case(
        "accept",
        "화면까지 155만원에 사무용으로 쓸게요. 하는 건 문서 작업입니다.",
        "조건에 맞춰 한 세트를 추천드렸어요.",
        "읽어 봤고 그 세트 그대로 가겠습니다.",
        scope="with_monitor",
        budget_krw=1550000,
        uses=["문서 작업"],
    )
    yield case(
        "accept",
        "파워랑 SSD는 옮겨 써요.",
        "이 조건으로 만든 한 가지 견적을 보시죠.",
        "딱 제가 찾던 구성이에요. 이걸 채택하죠.",
        keep=["파워", "SSD"],
    )
    yield case(
        "accept",
        "포토샵 작업용으로 작은 게 좋아요.",
        "추천안은 지금 보신 것 하나입니다.",
        "그거요. 제안 수락합니다.",
        uses=["포토샵"],
        prefer=["소형"],
    )
    yield case(
        "accept",
        "글카는 64만 원까지 쓰고 전체 예산은 189만원이에요.",
        "하나만 골라서 견적을 전해 드렸어요.",
        "보내 주신 대로 결정할게요. 손보지 마세요.",
        budget_krw=1890000,
        gpu_krw=640000,
    )
    yield case(
        "accept",
        "본체만 145만원, 가능하면 조용하게요.",
        "이 조건으로 이미 하나 제안드렸어요.",
        "추천받은 조합이 제일 낫네요. 그걸로 부탁합니다.",
        scope="tower",
        budget_krw=1450000,
        prefer=["저소음"],
    )
    yield case(
        "accept",
        "발로 위주로 쓰고 조명은 안 켜지면 좋겠어요.",
        "한 구성으로 추려 안내드렸습니다.",
        "확인했어요. 그 구성으로 마음 정했습니다.",
        uses=["발로란트"],
        prefer=["무조명"],
    )

    yield case(
        "unclear",
        "화면도 구입하고 합계 한도는 221만원이에요.",
        "1번과 2번 두 견적이 있습니다.",
        "결정했어요. 그 안으로 해 달라는 뜻입니다.",
        scope="with_monitor",
        budget_krw=2210000,
        ask="reference",
    )
    yield case(
        "unclear",
        "사진 보정할 CPU 후보 목록을 다시 볼까요?",
        "Ryzen 5 5600과 i5-12400F를 올려 뒀어요.",
        "그 모델에 코어는 몇 개 달린 거죠?",
        uses=["사진 보정"],
        ask="reference",
    )
    yield case(
        "unclear",
        "메모리하고 SSD 중 고민입니다.",
        "어느 걸 질문하시려고요?",
        "지금 그거 돈이 얼마나 들어요?",
        ask="reference",
    )
    yield case(
        "unclear",
        "그래픽카드 두 모델 찾아 주세요. 4K 영상 편집합니다.",
        "첫째 RTX 4070 Ti, 둘째 RX 7900 XT입니다.",
        "저거 아직 매장에 들어와 있죠?",
        uses=["영상 편집"],
        resolution="4K",
        ask="reference",
    )
    yield case(
        "unclear",
        "미니 본체만 사고 싶어요. 135만원입니다.",
        "색상 다른 두 구성을 준비했어요.",
        "아까 그걸 고르는 걸로 할게요.",
        scope="tower",
        prefer=["소형"],
        budget_krw=1350000,
        ask="reference",
    )
    yield case(
        "unclear",
        "메인보드를 고르려고 합니다.",
        "B550과 B650 두 가지 보시죠.",
        "그 보드하고 제 CPU가 맞겠어요?",
        ask="reference",
    )
    yield case(
        "unclear",
        "키보드랑 마우스 둘 다 보고 있었는데요.",
        "두 개 다 구매 원하세요?",
        "아뇨. 이거 하나만 추천받으려고요.",
        ask="reference",
    )
    yield case(
        "unclear",
        "블렌더용 부품으로 파워랑 케이스가 후보예요.",
        "어떤 품목부터 설명드릴까요?",
        "그 제품의 크기가 궁금하거든요.",
        uses=["블렌더"],
        ask="reference",
    )

    yield case(
        "recommend",
        "웹 개발 때문에 코딩용으로 쓸 화면 추천 부탁해요. 24만 5천 원이 한도입니다.",
        items=["모니터"],
        uses=["코딩"],
        budget_krw=245000,
    )
    yield case(
        "recommend",
        "총액은 34만원이고 사진 보정을 하는데 제가 살 만한 거 하나만 추천해 보시겠어요?",
        budget_krw=340000,
        uses=["사진 보정"],
        ask="target",
    )
    yield case(
        "recommend",
        "배그용 글카 좀 골라 주세요.",
        "예산과 모니터 정보가 있나요?",
        "QHD 165헤르츠고 그래픽 한도는 미정이에요.",
        items=["그래픽카드"],
        uses=["배틀그라운드"],
        resolution="QHD",
        hz=165,
        ask="budget",
    )
    yield case(
        "recommend",
        "집에서 문서 작업할 때 쓸 작은 케이스로 6만 원 안에서 상품 하나 골라 주실래요?",
        uses=["문서 작업"],
        budget_krw=60000,
        items=["케이스"],
        prefer=["소형"],
    )
    yield case(
        "recommend",
        "램을 골라 주면 좋겠어요. 영상 편집에 쓰려고 하고 십구만원까지 지출할게요.",
        items=["메모리"],
        uses=["영상 편집"],
        budget_krw=190000,
    )
    yield case(
        "recommend",
        "3D 모델링을 합니다. 제게 적합한 PC 부품 추천이 필요해요.",
        uses=["3D 모델링"],
        ask="target",
    )
    yield case(
        "recommend",
        "포토샵용으로 저장장치 하나 권해 주세요.",
        "어떤 종류와 금액을 생각하세요?",
        "SSD로요. 얼마까지 쓸지는 내일 알 수 있어요.",
        items=["SSD"],
        uses=["포토샵"],
        ask="budget",
    )
    yield case(
        "recommend",
        "로아 돌릴 때 쓸 그래픽카드로 추천 좀요. 칠십육만 원을 카드에만 쓰고 싶어요.",
        items=["그래픽카드"],
        uses=["로스트아크"],
        gpu_krw=760000,
    )

    yield case(
        "compare",
        "포토샵에서 i5-14400F하고 Ryzen 7 7700 중 더 나은 쪽을 비교해 주실래요?",
        uses=["포토샵"],
        items=["i5-14400F", "Ryzen 7 7700"],
    )
    yield case(
        "compare",
        "로아 QHD에서 그래픽카드 차이가 궁금해요.",
        "후보를 두 가지로 정하셨나요?",
        "RTX 4060 Ti, RX 7700 XT 두 제품의 차이를 알고 싶어요.",
        uses=["로스트아크"],
        resolution="QHD",
        items=["RTX 4060 Ti", "RX 7700 XT"],
    )
    yield case(
        "compare",
        "보드가 둘이라고 들었습니다.",
        "B760하고 Z790을 말씀드렸어요.",
        "서로 어떤 점이 다른지 정리 부탁합니다.",
        items=["B760", "Z790"],
    )
    yield case(
        "compare",
        "CPU 후보로 Ryzen 5 7600, Ryzen 7 7700을 놓고 전력 사용량을 비교하고 싶어요.",
        items=["Ryzen 5 7600", "Ryzen 7 7700"],
    )
    yield case(
        "compatibility",
        "메인보드는 두 종류 본 적 있어요.",
        "먼저 A620, 다음으로 B650입니다.",
        "뒤의 보드에 Ryzen 5 7600을 달 수 있을까요?",
        items=["B650", "Ryzen 5 7600"],
    )
    yield case(
        "compatibility",
        "i5-14400F와 H610을 같이 사용해도 인식될지 궁금하네요.",
        items=["i5-14400F", "H610"],
    )
    yield case(
        "compatibility",
        "코딩용 CPU 목록이 있었는데요.",
        "위쪽은 Ryzen 5 5600, 아래는 Ryzen 7 7700입니다.",
        "위쪽에 적힌 CPU를 B550에 장착해 쓸 수 있는지요?",
        uses=["코딩"],
        items=["Ryzen 5 5600", "B550"],
    )
    yield case(
        "compatibility",
        "제품 두 개 중 먼저 말한 것에 대해 확인하려고요.",
        "i5-13600K, 그 다음은 i5-12400F였습니다.",
        "첫 모델이 Z690하고 맞물리는 조합인가요?",
        items=["i5-13600K", "Z690"],
    )
    yield case(
        "price",
        "글카 비용은 68만원으로 잡고요.",
        "RTX 4060 Ti 한 가지를 언급하셨어요.",
        "그 모델은 구입 비용이 어떻게 되죠?",
        gpu_krw=680000,
        items=["RTX 4060 Ti"],
    )
    yield case(
        "price",
        "예산은 아직 계산 전이고요. B650에 지금 붙은 금액부터 알아봐 주세요.",
        items=["B650"],
    )
    yield case(
        "price",
        "후보에 올린 CPU가 뭐였나요?",
        "i7-13700K, i5-14400F 순입니다.",
        "두 번째 것만 따로 지불하면 얼마죠?",
        items=["i5-14400F"],
    )
    yield case(
        "spec",
        "모니터는 QHD고요. RX 7800 XT의 그래픽 메모리가 정확히 몇 기가죠?",
        resolution="QHD",
        items=["RX 7800 XT"],
    )
    yield case(
        "spec",
        "두 메인보드 정보 다시 부탁합니다.",
        "B760과 H610 순서로 보고 계셨죠.",
        "제일 앞에 나온 모델 슬롯 수만 확인할게요.",
        items=["B760"],
    )
    yield case(
        "spec",
        "블렌더 작업용으로 고려하는 Ryzen 7 7700의 클럭 수치를 알고 싶어요.",
        uses=["블렌더"],
        items=["Ryzen 7 7700"],
    )
    yield case(
        "stock", "RTX 4070 SUPER 입고 일정이 언제쯤인지 조회되나요?", items=["RTX 4070 SUPER"]
    )
    yield case(
        "stock",
        "CPU 후보가 뭐죠?",
        "Ryzen 7 5800X를 하나 제안했습니다.",
        "그거 이번 주에 받아 갈 재고가 있나요?",
        items=["Ryzen 7 5800X"],
    )
    yield case(
        "stock",
        "모델을 두 개 봤었어요. 게임 방송용입니다.",
        "RX 7600과 RTX 4060을 보여 드렸어요.",
        "앞쪽 카드가 매진됐는지 알고 싶네요.",
        uses=["게임 방송"],
        items=["RX 7600"],
    )
    yield case(
        "support", "모니터 밝기가 제멋대로 바뀌어서 수리를 신청하려고 합니다.", items=["모니터"]
    )
    yield case(
        "support",
        "중간중간 파워가 자꾸 꺼집니다.",
        "새 상품으로 구매하시겠습니까?",
        "지금 쓰는 부품 보증 접수 방법을 찾는 거예요.",
        items=["파워"],
    )
    yield case(
        "support",
        "구입한 CPU 쿨러 팬이 안 돌아가는데 교환하는 절차 부탁드립니다.",
        items=["CPU 쿨러"],
    )
