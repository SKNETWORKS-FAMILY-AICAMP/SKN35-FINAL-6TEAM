"""Separately authored fictional development conversations. No training templates."""

from scenarios import example

ROUTE_QUESTIONS = {
    "recommend": (
        "눈이 덜 피곤한 사무실용 화면 하나만 골라 주실래요?",
        "코딩 학원에 들고 다닐 가벼운 노트북이면 뭘 사죠?",
        "무선 마우스가 필요한데 손 작은 사람한테 괜찮은 게 있을까요?",
        "소형 컴에 넣을 저장 장치로 어떤 제품을 권하세요?",
        "키보드 소리가 잘 안 들리는 쪽으로 하나 짚어 주세요.",
        "출장용 보조 모니터를 찾고 있는데 후보 좀 부탁드려요.",
    ),
    "compare": (
        "같은 노트북 기본형이랑 고급형, 메모리 말고도 다른 점이 있나요?",
        "매장에 걸린 두 모니터가 크기는 같던데 뭘로 구분하죠?",
        "게이밍 마우스 유선 버전과 무선 버전의 장단점을 알고 싶어요.",
        "이 데스크톱을 옆 모델과 나란히 놓고 성능 차이를 알려 주실 수 있나요?",
        "포트 구성이 A형 허브하고 B형 허브에서 어떻게 달라지나요?",
        "두 외장 SSD 중에서 무게가 덜 나가는 건 어느 거예요?",
    ),
    "price": (
        "가방 빼고 노트북 단품으로 결제하면 얼마를 내게 되나요?",
        "사진에 나온 그래픽카드 판매가에 부가세가 들어간 건가요?",
        "현금으로 지불하면 이 키보드 얼마까지 가능한가요?",
        "완제품 본체에서 램을 늘리는 옵션에 추가금이 붙어요?",
        "진열된 모니터 두 대를 같이 사면 합계가 어떻게 되죠?",
        "그 허브의 오늘 기준 소비자 가격 좀 적어 주세요.",
    ),
    "compatibility": (
        "원래 쓰던 노트북에 이 메모리 꽂아도 인식할까요?",
        "책상에 있는 화면을 이 도킹 스테이션에 연결해 쓸 수 있나요?",
        "제가 고른 작은 케이스 안에 저 긴 그래픽카드가 들어갈까요?",
        "저 무선 키보드를 태블릿이랑 묶어서 쓸 수 있을지 궁금해요.",
        "이 CPU와 장바구니에 넣은 보드의 소켓이 서로 맞아요?",
        "지금 가진 파워로 새로 고른 그래픽카드 구동이 가능할까요?",
    ),
    "spec": (
        "이 노트북의 충전기 제외 무게가 궁금합니다.",
        "진열된 본체 안에 저장장치가 총 몇 개 들어가 있어요?",
        "박스를 뜯으면 모니터 선도 동봉돼 있나요?",
        "여기 키보드에는 숫자 키패드가 따로 붙어 있나요?",
        "이 그래픽카드 출력 단자의 종류와 개수를 알려 주세요.",
        "그 미니 PC 메모리가 보드에 납땜된 방식인가요?",
    ),
    "stock": (
        "노트북 은색으로 이번 주 안에 물량 들어오는지요?",
        "웹에서는 품절인데 매장에는 같은 모니터가 하나라도 있을까요?",
        "조립용으로 저 CPU 열 개를 바로 빼 주실 수 있는 수량인가요?",
        "기다리던 마우스가 다시 입고됐는지 확인 좀요.",
        "검은 키보드 오늘 가져갈 수 있게 남은 거 있나요?",
        "예약해 둔 그래픽카드 다음 입고일이 잡혔을까요?",
    ),
    "support": (
        "구입한 노트북이 자꾸 재부팅되는데 점검은 어디에 맡기나요?",
        "도착한 모니터에 검은 점이 보여요. 불량 접수하고 싶습니다.",
        "보증기간 내에 키보드 한 줄이 먹통이 됐어요. 수리 절차가 궁금해요.",
        "마우스를 한 번 눌러도 두 번씩 찍힙니다. 교환 담당자 연결되나요?",
        "그래픽카드 팬이 멈춰서 보냈는데 수리 상황 확인이 될까요?",
        "본체에서 타는 냄새가 나서 꺼 놨습니다. 방문 점검 신청은 어떻게 하죠?",
    ),
}


def development():
    for intent, questions in ROUTE_QUESTIONS.items():
        for i, question in enumerate(questions, 1):
            yield {
                "source": "authored_route",
                "group": f"dev4-route-{intent}-{i}",
                "task": "route",
                "turns": [question],
                "target": {"intent": intent},
            }
    for i, (turns, fields) in enumerate(plans(), 1):
        yield example("authored", f"dev4-plan-{i:03}", turns, **fields)


def plans():
    def case(intent, *turns, **fields):
        return list(turns), {"intent": intent, **fields}

    yield case(
        "build",
        "재택으로 문서 작업할 컴퓨터 맞춥니다. 화면은 회사에서 주니까 백삼십만 원 전부 본체에 써 주세요.",
        uses=["문서 작업"],
        budget_krw=1300000,
        scope="tower",
    )
    yield case(
        "build",
        "자취방에 처음 들일 조립식 컴이에요. 178만원 준비했습니다.",
        "쓰실 프로그램은요?",
        "포토샵이 주고 사진 보정도 합니다. 모니터도 한꺼번에 사야 해요.",
        budget_krw=1780000,
        uses=["포토샵", "사진 보정"],
        scope="with_monitor",
    )
    yield case(
        "build",
        "새 PC는 본체만 부탁합니다. 팬이 조용해야 해요. 총 백육십오예요, 만 원 단위로.",
        budget_krw=1650000,
        scope="tower",
        prefer=["저소음"],
        ask="usage",
    )
    yield case(
        "build",
        "새 컴에서 롤 돌리려고 합니다. 예산은 아직 감이 없어요.",
        uses=["리그 오브 레전드"],
        ask="budget",
    )
    yield case(
        "build",
        "디자인실에 놓을 데스크톱 견적 낼게요. 블렌더가 주 용도입니다.",
        "구입 한도가 어떻게 되나요?",
        "2,380,000원까지요. 화면까지 바꿀지는 답을 못 드리겠네요.",
        budget_krw=2380000,
        uses=["블렌더"],
        ask="scope",
    )
    yield case(
        "build",
        "화면이랑 본체 다 합친 조립 견적 요청합니다. 한도 99만원.",
        budget_krw=990000,
        scope="with_monitor",
        ask="usage",
    )
    yield case(
        "build",
        "메이플 위주로 할 새 본체에만 152만원 쓸 거예요. 지금 쓰는 화면은 FHD 165Hz고 게임은 120프레임 목표예요.",
        budget_krw=1520000,
        uses=["메이플스토리"],
        resolution="FHD",
        hz=165,
        fps=120,
        scope="tower",
    )
    yield case(
        "build",
        "새 컴 조립비까지 243만입니다. 그중 GPU 몫은 89만으로 잡죠.",
        "주로 뭘 돌리세요?",
        "다빈치 리졸브 하나면 됩니다.",
        uses=["다빈치 리졸브"],
        budget_krw=2430000,
        gpu_krw=890000,
    )
    yield case(
        "build",
        "조립 견적 좀 짜 주세요. 코딩용이에요. 집에 여분 모니터가 있어서 본체만 살 거고요.",
        uses=["코딩"],
        scope="tower",
        ask="budget",
    )
    yield case(
        "build",
        "배그 하려고 새로 장만합니다. 그래픽카드는 76만 원 안으로, 총 201만원으로요. 인텔 제품은 빼주세요.",
        uses=["배틀그라운드"],
        gpu_krw=760000,
        budget_krw=2010000,
        exclude=["인텔"],
    )
    yield case(
        "build",
        "오토캐드 돌릴 조립컴 한 대요. 화면 가격을 넣을지는 내일 알 수 있어요. 지출은 최대 이백십육만원입니다.",
        uses=["오토캐드"],
        budget_krw=2160000,
        ask="scope",
    )
    yield case(
        "build",
        "아이 방에 둘 작은 PC를 조립하고 싶습니다. 전부 117만원이에요.",
        "어떤 용도인가요?",
        "마크만 할 거예요. 모니터도 가격 안에 넣어 주세요.",
        budget_krw=1170000,
        uses=["마인크래프트"],
        scope="with_monitor",
        prefer=["소형"],
    )
    yield case(
        "build",
        "4K에서 영상 편집할 조립 데스크톱을 원해요. SSD는 쓰던 걸 옮기고 총액은 272만원입니다.",
        uses=["영상 편집"],
        resolution="4K",
        keep=["SSD"],
        budget_krw=2720000,
    )
    yield case(
        "build",
        "로아랑 발로를 할 PC 새로 맞추고 싶어요. 로아를 더 많이 합니다. 184만원이 한계예요.",
        uses=["로스트아크", "발로란트"],
        budget_krw=1840000,
    )

    yield case(
        "upgrade",
        "기존 PC의 파워만 바꿔 주실래요? 공임까지 십이만 원 한도로요.",
        items=["파워"],
        budget_krw=120000,
        ask="usage",
    )
    yield case(
        "upgrade",
        "램 용량을 늘리려고요. 총 8만 원으로 사진 보정용 컴퓨터 업그레이드가 필요합니다.",
        items=["메모리"],
        uses=["사진 보정"],
        budget_krw=80000,
    )
    yield case(
        "upgrade",
        "영상 편집하는 데스크톱에 SSD 하나 더 달 생각이에요.",
        "지출 계획을 세우셨나요?",
        "아직 금액은 못 잡았어요.",
        uses=["영상 편집"],
        items=["SSD"],
        ask="budget",
    )
    yield case(
        "upgrade",
        "지금 쓰는 CPU는 둔 채 메인보드만 교체하고 싶어요. 한도는 23만 원입니다. 주로 코딩해요.",
        uses=["코딩"],
        keep=["CPU"],
        items=["메인보드"],
        budget_krw=230000,
    )
    yield case(
        "upgrade",
        "그래픽카드만 업글하려고요. GPU에 칠십삼만 원까지 내요. QHD에서 배그를 144fps로 해 보고 싶어요.",
        items=["그래픽카드"],
        gpu_krw=730000,
        uses=["배틀그라운드"],
        resolution="QHD",
        fps=144,
    )
    yield case(
        "upgrade",
        "케이스만 작은 걸로 교체하려는데 다 합쳐서 105,000원 안에요.",
        budget_krw=105000,
        items=["케이스"],
        prefer=["소형"],
        ask="usage",
    )
    yield case(
        "upgrade",
        "블렌더 작업하는 컴을 손보고 싶어요. SSD와 파워는 계속 쓸래요. 전체 115만 원까지 가능해요.",
        budget_krw=1150000,
        uses=["블렌더"],
        keep=["SSD", "파워"],
    )
    yield case(
        "upgrade",
        "제 PC CPU 쿨러를 저소음 제품으로 교체하고 싶습니다. 프리미어 프로 돌려요.",
        uses=["프리미어 프로"],
        items=["CPU 쿨러"],
        prefer=["저소음"],
        ask="budget",
    )
    yield case(
        "upgrade",
        "옵치2용으로 기존 PC의 CPU만 바꾸려고요.",
        "얼마 정도 잡고 오셨어요?",
        "모두 합쳐 삼십만 원까지로 잡았죠.",
        uses=["오버워치 2"],
        items=["CPU"],
        budget_krw=300000,
    )
    yield case(
        "upgrade",
        "데스크톱에 달린 저장 장치 교체 관련입니다.",
        "교체 대상과 사용 환경을 알려 주세요.",
        "SSD를 바꿀 거고 문서 작업해요. 총액 13만원이에요.",
        items=["SSD"],
        uses=["문서 작업"],
        budget_krw=130000,
    )

    yield case(
        "change",
        "화이트에 조명 없는 조립을 부탁드렸어요.",
        "둘 다 반영할까요?",
        "조명 유무는 상관없어졌고 흰색만 지켜 주세요.",
        prefer=["화이트"],
    )
    yield case(
        "change",
        "지금 쓰는 램과 SSD는 챙겨 가요. 주 용도는 포토샵이고요.",
        "두 부품 모두 다시 쓰시죠?",
        "램은 팔았어요. 이제 남은 SSD만 옮겨 달라는 뜻이에요.",
        keep=["SSD"],
        uses=["포토샵"],
    )
    yield case(
        "change",
        "기존 파워를 새 컴에 달기로 했습니다.",
        "그대로 진행할까요?",
        "검사 결과 못 쓴다네요. 재활용 조건은 모두 삭제해요.",
    )
    yield case(
        "change",
        "화면 포함 187만원에 문서 작업용이요.",
        "구성에 수정할 점이 있나요?",
        "학교에서 화면을 받아요. 금액은 두고 본체로 범위를 줄여 주세요.",
        scope="tower",
        budget_krw=1870000,
        uses=["문서 작업"],
    )
    yield case(
        "change",
        "총 214만에 글카로 80만까지 써요.",
        "금액을 다시 확인해 주세요.",
        "전체는 건드리지 말고 그래픽카드 몫을 68만원으로 낮출게요.",
        budget_krw=2140000,
        gpu_krw=680000,
    )
    yield case(
        "change",
        "인텔은 제외하고 케이스는 블랙으로 정했죠.",
        "브랜드 제약을 다시 볼까요?",
        "네 제조사 제약은 풀었어요. 색깔은 그대로 갑니다.",
        prefer=["블랙"],
    )
    yield case(
        "change",
        "코딩이 메인이고 가끔 포토샵도 합니다.",
        "또 하실 작업이 있나요?",
        "포토샵은 다른 기기에서 할 거라 목록에서 빼요.",
        uses=["코딩"],
    )
    yield case(
        "change",
        "게임 방송용으로 250만원 잡고 있습니다.",
        "220만원도 한번 고려해 보실래요?",
        "네, 그게 낫겠어요. 말씀해 주신 한도로 정식 수정합니다.",
        uses=["게임 방송"],
        budget_krw=2200000,
    )
    yield case(
        "change",
        "화면은 QHD 165헤르츠라고 말씀드렸는데요.",
        "설정이 다른가요?",
        "라벨 보니 180헤르츠였어요. 해상도는 맞습니다.",
        resolution="QHD",
        hz=180,
    )
    yield case(
        "change",
        "모니터는 안 살 거고 174만원 있어요.",
        "본체만 넣을까요?",
        "마음을 바꿔서 모니터도 구매하겠습니다. 같은 한도 안에서요.",
        budget_krw=1740000,
        scope="with_monitor",
    )
    yield case(
        "change",
        "아까 CPU 쿨러는 가져가고 조용한 걸 원한다고 했어요.",
        "바뀐 게 있나요?",
        "소음은 신경 쓰지 말아 주세요. 쿨러는 살려요.",
        keep=["CPU 쿨러"],
    )
    yield case(
        "change",
        "GPU 상한은 52만원이고 전체는 아직 몰라요.",
        "총 150만원 기준으로 할까요?",
        "총액은 미정으로 두고 GPU만 61만 원으로 확정합니다.",
        gpu_krw=610000,
    )
    yield case(
        "change",
        "컴퓨터에 백팔십만원 쓰고 모니터도 사려고요.",
        "조정할 부분이 있으세요?",
        "본체하고 화면 다 살 건데 전부 합쳐 207로 올릴게요. 단위는 만원입니다.",
        budget_krw=2070000,
        scope="with_monitor",
    )
    yield case(
        "change",
        "SSD를 재활용하고 조명 없는 걸 원합니다.",
        "더 필요하신 항목은요?",
        "이제 SSD도 가져가지 않을게요. 조명 조건도 지우셔도 됩니다.",
    )
    yield case(
        "change",
        "FHD에서 발로를 120프레임으로 하고 싶어요.",
        "목표 프레임을 확정하시겠어요?",
        "144로 올릴게요. 해상도는 바꾸지 않습니다.",
        uses=["발로란트"],
        resolution="FHD",
        fps=144,
    )
    yield case(
        "change",
        "배그 위주로 하던 PC입니다. 총 168만원 준비해요.",
        "주 용도가 달라졌나요?",
        "게임은 접었습니다. 사진 보정 전용이라고 수정해 주세요.",
        budget_krw=1680000,
        uses=["사진 보정"],
    )

    yield case(
        "what_if",
        "본체까지만 해서 225만원 쓸 거예요.",
        "줄인 안도 보실래요?",
        "장바구니는 유지하고 이백만원 선이면 어디까지 되는지만 궁금해요.",
        scope="tower",
        budget_krw=2250000,
        trial_budget_krw=2000000,
    )
    yield case(
        "what_if",
        "전체는 아직 모릅니다. 그래픽카드로 육십이만원까지 내요.",
        "카드 한도를 바꿀까요?",
        "49만일 때도 따져 보고 효율 보고 결정하죠.",
        gpu_krw=620000,
        trial_gpu_krw=490000,
    )
    yield case(
        "what_if",
        "총액 236만원 중 GPU는 93만원이에요.",
        "조건을 확인했습니다.",
        "총액만 219만원으로 낮춘다는 가정 아래 다른 부품 예산이 궁금합니다.",
        budget_krw=2360000,
        gpu_krw=930000,
        trial_budget_krw=2190000,
    )
    yield case(
        "what_if",
        "로아용으로 175만 원 정도예요.",
        "혜택을 더해서 총 192만 원으로 바꿔 볼까요?",
        "일단 시뮬레이션만요. 아직 확정은 하지 맙시다.",
        budget_krw=1750000,
        uses=["로스트아크"],
        trial_budget_krw=1920000,
    )
    yield case(
        "what_if",
        "영상 편집용 전체 205만이고 GPU에 71만 잡았어요.",
        "다른 안도 필요하세요?",
        "둘 다 더 쓸 수 있다고 치죠. 전체 240, 그래픽카드 88로 보면요? 만원 단위입니다.",
        budget_krw=2050000,
        gpu_krw=710000,
        trial_budget_krw=2400000,
        trial_gpu_krw=880000,
        uses=["영상 편집"],
    )
    yield case(
        "what_if",
        "4K 화면으로 블렌더를 할 때 쓸 글카 후보가 궁금해요.",
        "RTX 4070 SUPER 다음에 RX 7800 XT를 볼게요.",
        "첫 제품을 쓴다고 보면 어떤가요? 구매 결정은 나중에 할게요.",
        items=["RTX 4070 SUPER"],
        resolution="4K",
        uses=["블렌더"],
    )
    yield case(
        "what_if",
        "모니터 포함 백오십만원을 잡아 둬요.",
        "다른 금액도 고려해 볼까요?",
        "총 172만 원까지 가능하다고 가정하죠.",
        "그대로 확정할까요?",
        "잠깐만요. 방금 가정과 원래 안을 비교만 부탁드려요.",
        budget_krw=1500000,
        trial_budget_krw=1720000,
        scope="with_monitor",
    )
    yield case(
        "what_if",
        "총예산 이백육십이고 글카에 구십 쓸 겁니다. 단위는 만 원이에요.",
        "카드에 72만원만 배분해 볼까요?",
        "그럴 경우의 여유 금액만 알려 주세요.",
        budget_krw=2600000,
        gpu_krw=900000,
        trial_gpu_krw=720000,
    )
    yield case(
        "what_if",
        "SSD는 다시 쓸 거고 비용은 전부 144만원까지예요.",
        "다른 가능성도 있으세요?",
        "총액이 130만 원에 그친다면 어떨지도 알고 싶네요.",
        budget_krw=1440000,
        trial_budget_krw=1300000,
        keep=["SSD"],
    )
    yield case(
        "what_if",
        "글카에는 오십일만원 쓸 생각이고 용도는 게임 방송입니다.",
        "확인했어요. 총액은요?",
        "총한도는 다음에요. 카드에만 67만 원 쓰면 달라질까요?",
        gpu_krw=510000,
        trial_gpu_krw=670000,
        uses=["게임 방송"],
    )

    yield case(
        "recall",
        "케이스하고 CPU 쿨러는 물려 쓰려고 챙겼습니다.",
        "기억해 둘게요.",
        "그때 제가 가져온다고 한 부품을 다시 적어 주시겠어요?",
        keep=["케이스", "CPU 쿨러"],
    )
    yield case(
        "recall",
        "화면까지 191만원을 넘기지 말아 주세요.",
        "조금 올려 210만 원으로 잡을까요?",
        "그 제안은 보류합니다. 처음 제가 말한 범위랑 액수는요?",
        scope="with_monitor",
        budget_krw=1910000,
    )
    yield case(
        "recall",
        "영상 편집하고 가끔 게임 방송합니다.",
        "예산 정하셨나요?",
        "돈 얘기 전에 주 용도와 부 용도부터 읽어 주세요.",
        uses=["영상 편집", "게임 방송"],
    )
    yield case(
        "recall",
        "전체 255만원에 그래픽카드는 91만원입니다.",
        "배분은 검토하셨나요?",
        "카드에 77만원만 넣는 경우도 보려고요.",
        "반영할까요?",
        "보류입니다. 확정된 두 숫자가 뭐였는지 알려 주세요.",
        budget_krw=2550000,
        gpu_krw=910000,
    )
    yield case(
        "recall",
        "화면 QHD에 144Hz고 롤은 180fps 정도 원합니다.",
        "모니터 정보 확인했습니다.",
        "제가 요청한 프레임과 주사율이 각각 몇이었죠?",
        resolution="QHD",
        hz=144,
        fps=180,
        uses=["리그 오브 레전드"],
    )
    yield case(
        "recall",
        "컴퓨터는 작은 게 좋고 AMD는 제외입니다.",
        "메모했습니다.",
        "색상 말고 제가 건 조건이 뭔지 확인하고 싶네요.",
        prefer=["소형"],
        exclude=["AMD"],
    )
    yield case(
        "recall",
        "램은 재활용하고 본체만 132만원까지 생각해요.",
        "더 가져오실 물건이 있나요?",
        "추가할 건 없고 지금까지 조건을 정리해 주시겠어요?",
        keep=["메모리"],
        budget_krw=1320000,
        scope="tower",
    )
    yield case(
        "recall",
        "총 168만원으로 정하죠.",
        "이대로 둘까요?",
        "아니요 182만원으로 변경 확정합니다.",
        "수정했습니다.",
        "그럼 현재 상한은 얼마인가요?",
        budget_krw=1820000,
    )

    yield case(
        "accept",
        "코딩용 본체에만 156만원 쓸 수 있어요.",
        "조건에 맞게 한 가지 조합을 제안했습니다.",
        "검토 마쳤고 그 조합을 채택할게요.",
        scope="tower",
        uses=["코딩"],
        budget_krw=1560000,
    )
    yield case(
        "accept",
        "포토샵 용도로 흰색이 좋아요.",
        "추천안을 하나 전달했어요.",
        "추가로 손볼 곳 없네요. 그 추천으로 정하겠습니다.",
        uses=["포토샵"],
        prefer=["화이트"],
    )
    yield case(
        "accept",
        "쓰던 SSD만 재사용합니다.",
        "그대로 옮기는 안을 추천드렸어요.",
        "마음에 들어요. 추천안 그대로 가면 되겠어요.",
        keep=["SSD"],
    )
    yield case(
        "accept",
        "전체 198만원, 글카 79만 원 선에 맞추려고요.",
        "이 배분에 맞는 제안 한 건입니다.",
        "이견 없습니다. 보여 주신 구성으로 결정합니다.",
        budget_krw=1980000,
        gpu_krw=790000,
    )
    yield case(
        "accept",
        "화면도 같이 사야 해요. 전부 225만 원이고 블렌더 위주입니다.",
        "모니터까지 넣은 견적 한 건을 보냈습니다.",
        "네 그 목록이 좋네요. 그렇게 고르겠습니다.",
        budget_krw=2250000,
        scope="with_monitor",
        uses=["블렌더"],
    )
    yield case(
        "accept",
        "저소음이 필수고 파워는 옮겨 쓸래요.",
        "그 조합을 기준으로 제안해 드렸습니다.",
        "보내 주신 제안을 받아들일게요.",
        prefer=["저소음"],
        keep=["파워"],
    )

    yield case(
        "unclear",
        "PC 한도를 164만 원으로 잡았습니다.",
        "절약형, 확장형 두 안이 있어요.",
        "마음은 정했어요. 그걸 채택하죠.",
        budget_krw=1640000,
        ask="reference",
    )
    yield case(
        "unclear",
        "코딩할 때 쓸 화면 후보 좀 부탁해요.",
        "두 가지를 표에 표시했습니다.",
        "그 제품이요. 얼마에 살 수 있을까요?",
        uses=["코딩"],
        ask="reference",
    )
    yield case(
        "unclear",
        "SSD랑 파워를 보고 있어요.",
        "두 부품 가운데 무엇부터 알아볼까요?",
        "아까 얘기했던 쪽이요.",
        ask="reference",
    )
    yield case(
        "unclear",
        "CPU 후보는 두 가지로 봅니다. 오토캐드 돌려요.",
        "i5-12400F와 Ryzen 5 7600이 있습니다.",
        "그 녀석은 코어가 몇 개죠?",
        uses=["오토캐드"],
        ask="reference",
    )
    yield case(
        "unclear",
        "총액 120만원에 화면까지 사야 해요.",
        "기본형과 소형 견적 중에서 고르시겠어요?",
        "그대로 진행해 주시면 돼요. 그거 말이에요.",
        budget_krw=1200000,
        scope="with_monitor",
        ask="reference",
    )
    yield case(
        "unclear",
        "로아용 그래픽카드 두 모델만 볼게요.",
        "RX 7600 아니면 RTX 4060입니다.",
        "그쪽 모델 재고가 궁금해졌어요.",
        uses=["로스트아크"],
        ask="reference",
    )
    yield case(
        "unclear",
        "보드와 메모리를 알아보는 중이에요.",
        "어느 부품에 대해 물어보시는 건가요?",
        "그 물건은 호환에 문제없을까요?",
        ask="reference",
    )
    yield case(
        "unclear",
        "포토샵 때문에 부품 두 개를 교체할지 고민입니다.",
        "메모리와 CPU 중 어떤 걸 바꾸실까요?",
        "제가 말한 거 하나만 교체해 주세요.",
        uses=["포토샵"],
        ask="reference",
    )

    yield case(
        "recommend",
        "주로 사진 보정합니다. 아예 어떤 걸 사면 좋을지 추천받고 싶어요.",
        uses=["사진 보정"],
        ask="target",
    )
    yield case(
        "recommend",
        "23만 원 안에서 문서 작업할 때 쓸 화면 한 대 권해 주실 수 있어요?",
        items=["모니터"],
        uses=["문서 작업"],
        budget_krw=230000,
    )
    yield case(
        "recommend",
        "롤 하려고 GPU를 알아봅니다. 어떤 제품이 괜찮을까요?",
        "화면과 그래픽 예산은요?",
        "FHD에 120헤르츠인데 금액은 다음에 정해요.",
        uses=["리그 오브 레전드"],
        resolution="FHD",
        hz=120,
        items=["그래픽카드"],
        ask="budget",
    )
    yield case(
        "recommend",
        "영상 편집에 적당한 SSD 추천 부탁해요. 지출은 165,000원까지요.",
        uses=["영상 편집"],
        items=["SSD"],
        budget_krw=165000,
    )
    yield case(
        "recommend",
        "블렌더 돌리는 컴퓨터에 부품 하나 추천해 봐 주세요. 40만원 있어요.",
        uses=["블렌더"],
        budget_krw=400000,
        ask="target",
    )
    yield case(
        "recommend",
        "코딩하는데 쓸 케이스 한 개 골라주세요. 검은색으로 7만원까지요.",
        items=["케이스"],
        uses=["코딩"],
        prefer=["블랙"],
        budget_krw=70000,
    )
    yield case(
        "recommend",
        "배그 할 때 쓸 글카를 골라 주셨으면 해요. 카드 몫은 86만원이고 AMD 말고요.",
        items=["그래픽카드"],
        uses=["배틀그라운드"],
        exclude=["AMD"],
        gpu_krw=860000,
    )
    yield case(
        "recommend",
        "게임 방송하는 데 쓸 램을 추천해 주세요. 살 금액을 정하진 못했어요.",
        items=["메모리"],
        uses=["게임 방송"],
        ask="budget",
    )

    yield case(
        "compare",
        "RX 6600 대 RX 7600, 둘이 배그에서 어떤 차이가 날지 정리해 주세요.",
        uses=["배틀그라운드"],
        items=["RX 6600", "RX 7600"],
    )
    yield case(
        "compare",
        "비교할 CPU를 두 개 골라 봤습니다.",
        "어떤 모델인가요?",
        "Ryzen 5 5600하고 Ryzen 5 7600의 장단점을 표로 보고 싶습니다.",
        items=["Ryzen 5 5600", "Ryzen 5 7600"],
    )
    yield case(
        "compare",
        "QHD에서 로아를 주로 합니다.",
        "후보로 RTX 4070과 RX 7800 XT가 있습니다.",
        "두 후보 간 성능 차이를 요약해 주실래요?",
        uses=["로스트아크"],
        resolution="QHD",
        items=["RTX 4070", "RX 7800 XT"],
    )
    yield case(
        "compare",
        "GPU에는 77만 원까지 써요. RTX 4060 Ti와 RTX 4070은 어떤 점이 다른가요?",
        gpu_krw=770000,
        items=["RTX 4060 Ti", "RTX 4070"],
    )

    yield case(
        "compatibility",
        "B650하고 Ryzen 7 7700을 같이 조립해도 작동할까요?",
        items=["B650", "Ryzen 7 7700"],
    )
    yield case(
        "compatibility",
        "영상 편집용 CPU 둘 중에 고르고 있습니다.",
        "i5-13600K와 i7-13700K가 후보입니다.",
        "두 번째 걸 Z790 보드에 올릴 수 있나 해서요.",
        items=["i7-13700K", "Z790"],
        uses=["영상 편집"],
    )
    yield case(
        "compatibility",
        "Ryzen 5 5600의 소켓이 B550 메인보드에 맞는지 알아봐 주세요.",
        items=["Ryzen 5 5600", "B550"],
    )
    yield case(
        "compatibility",
        "제가 보던 보드가 두 개 있었죠?",
        "H610, B760 순서였습니다.",
        "앞 모델과 i5-12400F를 조합해도 괜찮은지요?",
        items=["H610", "i5-12400F"],
    )

    yield case(
        "price",
        "예산을 말씀드리기 전에 RTX 3060 Ti 판매가부터 알 수 있을까요?",
        items=["RTX 3060 Ti"],
    )
    yield case(
        "price",
        "그래픽 비용으로 63만원 잡았어요.",
        "RX 7600과 RTX 4060을 살펴보시겠어요?",
        "뒤에 적힌 카드 한 장은 얼마죠?",
        gpu_krw=630000,
        items=["RTX 4060"],
    )
    yield case(
        "price", "CPU 구매 금액이 궁금합니다. i5-14400F 단품 가격 좀요.", items=["i5-14400F"]
    )

    yield case("spec", "RTX 4070 Ti에 영상 출력 단자가 몇 개 달려 있는지요?", items=["RTX 4070 Ti"])
    yield case(
        "spec",
        "작업용 프로세서를 알아봅니다.",
        "Ryzen 7 5800X와 i5-13600K를 볼까요?",
        "앞에 나온 CPU의 스레드 수만 궁금합니다.",
        items=["Ryzen 7 5800X"],
    )
    yield case(
        "spec",
        "화면이 4K 60Hz예요. RX 7900 XT 메모리 용량은 어떻게 되나요?",
        resolution="4K",
        hz=60,
        items=["RX 7900 XT"],
    )

    yield case("stock", "창고에 RTX 4060 Ti 남은 수량 조회 가능할까요?", items=["RTX 4060 Ti"])
    yield case(
        "stock",
        "CPU는 코딩용으로 살 거예요.",
        "i5-14400F와 Ryzen 5 7600을 볼 수 있어요.",
        "두 번째 제품 오늘 재고 있습니까?",
        uses=["코딩"],
        items=["Ryzen 5 7600"],
    )
    yield case("stock", "B760 재입고가 다음 주 안에 될지 알고 싶어요.", items=["B760"])

    yield case(
        "support", "파워에서 소음이 나서 수리를 맡길 때 어떤 서류가 필요한가요?", items=["파워"]
    )
    yield case(
        "support",
        "부팅할 때마다 SSD 인식이 풀립니다.",
        "장치 교체 구매를 원하시나요?",
        "지금은 고장 신고부터 하고 싶어요.",
        items=["SSD"],
    )
    yield case("support", "화면에 줄이 생겨서 모니터 불량 접수할 곳을 찾습니다.", items=["모니터"])
