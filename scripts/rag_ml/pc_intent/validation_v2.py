"""Independent fictional PC conversations, written separately from the training templates."""

from scenarios import example


def validation_plans():
    def case(no, intent, *turns, **fields):
        return example("authored", f"dev2-{no:03}", list(turns), intent, **fields)

    # Revisions and withdrawals. A prior constraint survives unless explicitly changed.
    yield case(
        1,
        "change",
        "초기 한도는 143만 원으로 잡았어요.",
        "기록해 둘게요.",
        "여윳돈이 생겼네요. 상한을 162로 정정합니다.",
        budget_krw=1620000,
    )
    yield case(
        2,
        "change",
        "중고로 건진 파워하고 케이스는 또 쓸게요.",
        "두 가지 다 두시나요?",
        "케이스는 보내기로 했으니 파워 하나만 살릴게요.",
        keep=["파워"],
    )
    yield case(
        3,
        "change",
        "조명 없는 컴퓨터로 알아봐 주시겠어요?",
        "다른 외형 조건도 있으세요?",
        "빛은 상관없어졌고 색만 흰색으로 통일해요.",
        prefer=["화이트"],
    )
    yield case(
        4,
        "change",
        "한도 235만원, 그중 그래픽이 92예요.",
        "배분을 확정할까요?",
        "전부 합쳐 이백십만 원으로 낮춰요. 그래픽 몫은 그대로 두죠.",
        budget_krw=2100000,
        gpu_krw=920000,
    )
    yield case(
        5,
        "change",
        "140만 원에서 화면 구입비까지 빼야 합니다.",
        "화면도 함께 주문할 예정이세요?",
        "회사에서 모니터를 받게 됐어요. 이제 140 전부 본체에 써요.",
        budget_krw=1400000,
        scope="tower",
    )
    yield case(
        6,
        "change",
        "이번엔 4K 환경에 맞추려고요.",
        "게임은 어떤 걸 하세요?",
        "게임 얘기는 미뤄두고 화면 해상도부터 풀HD로 수정해요.",
        resolution="FHD",
    )
    yield case(
        7,
        "change",
        "일단 소형으로 부탁합니다.",
        "크기가 최우선인가요?",
        "공간이 생겨서 그 제한은 풀어요. 전기 덜 쓰는 쪽이 최우선입니다.",
        prefer=["저전력"],
    )
    yield case(
        8,
        "change",
        "총액 177만원, 그래픽은 그 안에서 49만원.",
        "그래픽에 더 배정할까요?",
        "57이면 어떨까 싶긴 해요.",
        "실제로 바꿔 드릴까요?",
        "결정했어요. 그래픽 몫만 방금 숫자로 갱신하세요.",
        budget_krw=1770000,
        gpu_krw=570000,
    )
    yield case(
        9,
        "change",
        "문서 작업용이고 백삼십만 원을 넘기지 말아 주세요.",
        "반드시 지킬 조건이 있을까요?",
        "예산은 유지하고 쓰임새는 사진 보정 하나로 바꿔 주세요.",
        budget_krw=1300000,
        uses=["사진 보정"],
    )
    yield case(
        10,
        "change",
        "QHD에 165헤르츠, 목표는 100fps였어요.",
        "목표치 수정이 필요한가요?",
        "주사율은 두고 목표 프레임 수만 75까지 내리겠습니다.",
        resolution="QHD",
        hz=165,
        fps=75,
    )
    yield case(
        11,
        "change",
        "코딩이 메인이고 종종 블렌더도 씁니다.",
        "어떤 쪽이 우선일까요?",
        "순서를 바꿔서 블렌더 먼저, 코딩은 부수적으로 봐주세요.",
        uses=["블렌더", "코딩"],
    )
    yield case(
        12,
        "change",
        "인텔은 넣지 마시고 팬 소음 적게 부탁드려요.",
        "제외 조건을 유지할까요?",
        "브랜드 제한은 다 풀죠. 조용한 건 계속 중요해요.",
        prefer=["저소음"],
    )
    yield case(
        13,
        "change",
        "지금 SSD는 재활용하고 블렌더 돌리려고요.",
        "기존 저장장치 확인 부탁드립니다.",
        "확인해 보니 고장이네요. 물려 쓸 부품 없다고 고쳐주세요.",
        uses=["블렌더"],
    )
    yield case(
        14,
        "change",
        "예산 184에 로아가 주 목적입니다.",
        "다른 요청은 없나요?",
        "처음엔 화면 별도였는데 이제 같은 금액에 모니터도 넣죠.",
        budget_krw=1840000,
        scope="with_monitor",
        uses=["로스트아크"],
    )
    yield case(
        15,
        "change",
        "그래픽 예산은 52만원, 발로만 합니다.",
        "원하는 그래픽 후보가 있나요?",
        "두 장만 보여주세요.",
        "RX 6600 다음에 RTX 3060입니다.",
        "목록 맨 위 모델로 변경할게요.",
        gpu_krw=520000,
        uses=["발로란트"],
        items=["RX 6600"],
    )
    yield case(
        16,
        "change",
        "파워는 남기고 소음 적게 해 주세요.",
        "그래픽을 바꿀까요?",
        "지금은 저소음 조건만 취소할게요.",
        keep=["파워"],
    )

    # Recall and hypotheticals. Proposed values are not commitments.
    yield case(
        17,
        "recall",
        "지출 상한선은 백팔십오만 원입니다.",
        "이백만 원으로 늘리는 안은요?",
        "늘리지 않았어요. 제 상한선만 읽어주세요.",
        budget_krw=1850000,
    )
    yield case(
        18,
        "recall",
        "총 230만에 그래픽 68을 배정했었죠.",
        "그래픽을 77로 하면 어떨까요?",
        "제안은 보류요. 지금 그래픽에 얼마 잡혔어요?",
        budget_krw=2300000,
        gpu_krw=680000,
    )
    yield case(
        19,
        "recall",
        "검은색에 크기는 작은 걸로 정할게요.",
        "기억해 두겠습니다.",
        "제가 정한 색이랑 크기 조건 좀 복기해 주세요.",
        prefer=["블랙", "소형"],
    )
    yield case(
        20,
        "recall",
        "램하고 파워를 가져와서 쓸게요.",
        "다시 쓸 부품은 두 개군요.",
        "제가 챙겨 간다던 것들이 뭐였더라구요?",
        keep=["메모리", "파워"],
    )
    yield case(
        21,
        "recall",
        "모니터 포함 합계는 199만 원으로요.",
        "금액을 조정할까요?",
        "186으로 내렸을 때도 궁금하긴 했어요.",
        "그대로 적용할까요?",
        "아뇨. 원안의 범위랑 총액만 말해주세요.",
        scope="with_monitor",
        budget_krw=1990000,
    )
    yield case(
        22,
        "recall",
        "그래픽카드 쪽으로 쓸 돈이 48만입니다.",
        "본체 전체도 정하셨나요?",
        "정한 항목만 얼마라고 했었는지요?",
        gpu_krw=480000,
    )
    yield case(
        23,
        "recall",
        "포토샵으로 작업할 거라 본체만 135만으로 생각해요.",
        "메모리를 더 넣는 안도 있습니다.",
        "신청했던 작업 용도랑 범위를 다시 얘기해줘요.",
        budget_krw=1350000,
        scope="tower",
        uses=["포토샵"],
    )
    yield case(
        24,
        "recall",
        "주로 롤 하고 쓰던 화면은 FHD에 75Hz예요.",
        "QHD 구입도 고려하실까요?",
        "그건 사양할게요. 지금 쓰는 화면 조건을 제가 어떻게 말했죠?",
        uses=["리그 오브 레전드"],
        resolution="FHD",
        hz=75,
    )
    yield case(
        25,
        "what_if",
        "250만 중에서 그래픽 예산은 80만으로 배정했어요.",
        "계속 진행할까요?",
        "비교표용으로만 그래픽을 95까지 올리면 나머지가 얼마나 될까요?",
        budget_krw=2500000,
        gpu_krw=800000,
        trial_gpu_krw=950000,
    )
    yield case(
        26,
        "what_if",
        "일단 합계 155만, 모니터도 함께 삽니다.",
        "지금 금액 기준으로 볼까요?",
        "화면은 넣은 채로 145만에 끊는 경우도 계산만요.",
        budget_krw=1550000,
        scope="with_monitor",
        trial_budget_krw=1450000,
    )
    yield case(
        27,
        "what_if",
        "조립비까지 전부 이백만 원이고 글카에 육십만 원 써요.",
        "네, 한도 확인했습니다.",
        "총액 이백이십만 원, 카드 칠십만 원인 가정도 보여 주세요.",
        budget_krw=2000000,
        gpu_krw=600000,
        trial_budget_krw=2200000,
        trial_gpu_krw=700000,
    )
    yield case(
        28,
        "what_if",
        "카드 예산만 57만까지 정해 뒀어요.",
        "전체 가격도 정할까요?",
        "전체는 아직요. 카드 한도가 43일 때를 가정해 주세요.",
        gpu_krw=570000,
        trial_gpu_krw=430000,
    )
    yield case(
        29,
        "what_if",
        "본체에만 137을 쓰려 합니다. 단위는 만원이고요.",
        "상한을 160으로 바꿀까요?",
        "예시는 보고 싶어요. 정식 변경은 하지 마세요.",
        budget_krw=1370000,
        scope="tower",
        trial_budget_krw=1600000,
    )
    yield case(
        30,
        "what_if",
        "그림은 포토샵으로 그리고 예산은 112만원이에요.",
        "비교안도 원하시나요?",
        "한도를 127만원으로 쳤을 때 차이만 부탁해요.",
        uses=["포토샵"],
        budget_krw=1120000,
        trial_budget_krw=1270000,
    )
    yield case(
        31,
        "what_if",
        "172만원 중 54만을 글카에 쓰고 롤을 하려 합니다.",
        "바꾸실 조건은요?",
        "본예산은 고정하고 그래픽에 63만 쓴다 치면요?",
        uses=["리그 오브 레전드"],
        budget_krw=1720000,
        gpu_krw=540000,
        trial_gpu_krw=630000,
    )
    yield case(
        32,
        "what_if",
        "코딩용으로 128만 원까지 가능해요.",
        "케이스는 어느 색이 좋으세요?",
        "색상은 미정이고 만일 전체 비용이 백십만원이면 뭘 줄여야 할까요?",
        uses=["코딩"],
        budget_krw=1280000,
        trial_budget_krw=1100000,
    )
    yield case(
        33,
        "what_if",
        "배그용 그래픽 후보를 둘만 보여주실래요?",
        "앞쪽이 RTX 4070, 뒤쪽이 RX 7700 XT예요.",
        "결정은 미루고 뒤쪽 거라고 치면 QHD 기준 어떨까요?",
        uses=["배틀그라운드"],
        items=["RX 7700 XT"],
        resolution="QHD",
    )
    yield case(
        34,
        "what_if",
        "영상 편집용, 전부 210에 글카는 77만이었어요.",
        "변경할 계획이 있으신가요?",
        "아직 확정 말고 총액만 193으로 내린다고 보면요?",
        uses=["영상 편집"],
        budget_krw=2100000,
        gpu_krw=770000,
        trial_budget_krw=1930000,
    )

    # A single proposal can be accepted. Multiple candidates need a unique referent.
    yield case(
        35,
        "accept",
        "밤에 켜둘 거라 저소음이 우선이에요.",
        "말씀하신 조건에 맞춰 한 가지 구성을 제안했습니다.",
        "추가 변경 없이 제시한 안대로 가죠.",
        prefer=["저소음"],
    )
    yield case(
        36,
        "accept",
        "기존 케이스는 유지, 새로 살 것만 88만원까지입니다.",
        "한 가지 조합을 정리했어요.",
        "그럼 그 구성으로 하겠습니다.",
        keep=["케이스"],
        budget_krw=880000,
    )
    yield case(
        37,
        "accept",
        "전체는 187, 그래픽카드는 62만으로 해주세요.",
        "이 조건으로 추천안을 드렸어요.",
        "방금 주신 조합을 채택할게요.",
        budget_krw=1870000,
        gpu_krw=620000,
    )
    yield case(
        38,
        "accept",
        "겉에 불빛 안 나오는 게 중요합니다.",
        "조명 없는 구성을 보내드렸습니다.",
        "맘에 들어요. 말씀하신 구성으로 정해요.",
        prefer=["무조명"],
    )
    yield case(
        39,
        "accept",
        "블렌더가 주 용도고 AMD 선호합니다.",
        "나머지는 제가 골라 놓은 대로 할까요?",
        "네 나머지는 골라 주신 조합에 맡겨요.",
        uses=["블렌더"],
        prefer=["AMD"],
    )
    yield case(
        40,
        "accept",
        "본체만 백육십만 원에 오토캐드 돌리려고요.",
        "견적 한 건을 보내드렸습니다.",
        "확인했으니 그 제안 그대로 진행하죠.",
        scope="tower",
        budget_krw=1600000,
        uses=["오토캐드"],
    )
    yield case(
        41,
        "unclear",
        "CPU 후보를 한 쌍만요.",
        "i5-12400F와 Ryzen 5 5600이 있어요.",
        "그 모델을 담아달라는 얘기예요.",
        ask="reference",
    )
    yield case(
        42,
        "unclear",
        "메모리하고 SSD 둘 다 고민이에요.",
        "어느 쪽부터 보시죠?",
        "그쪽부터 안내 부탁할게요.",
        ask="reference",
    )
    yield case(
        43,
        "unclear",
        "글카에 81만원까지 가능하니 두 개 뽑아주세요.",
        "RTX 4060과 RX 7600 중 어떤 쪽일까요?",
        "네 그걸 선택하려고요.",
        gpu_krw=810000,
        ask="reference",
    )
    yield case(
        44,
        "unclear",
        "영상 편집용 컴을 두 가지 안으로 부탁해요.",
        "A안과 B안을 정리했습니다.",
        "그 견적을 선택할게요. 그거요.",
        uses=["영상 편집"],
        ask="reference",
    )
    yield case(
        45,
        "unclear",
        "컴퓨터 본체만 새로 살 건데 137만원입니다.",
        "구성은 1안, 2안 두 가지입니다.",
        "마음에 드는 걸 골랐어요. 그걸로요.",
        scope="tower",
        budget_krw=1370000,
        ask="reference",
    )
    yield case(
        46,
        "unclear",
        "모니터 두 가지 중 결정하려 합니다.",
        "검은색 모델과 흰색 모델이 있어요.",
        "저걸로 바꾸는 게 낫겠어요.",
        ask="reference",
    )
    yield case(
        47,
        "unclear",
        "옵치2에 쓸 카드 두 장만 후보로요.",
        "RX 6600, RTX 3060을 골랐습니다.",
        "방금 언급한 것 중 그 제품으로 합시다.",
        uses=["오버워치 2"],
        ask="reference",
    )
    yield case(
        48,
        "unclear",
        "포토샵용 견적을 세 개로 부탁해요.",
        "가, 나, 다 세 안 중 어떤 건가요?",
        "제 생각엔 그 안이요.",
        uses=["포토샵"],
        ask="reference",
    )

    # New builds: numeric language, unknowns, display ownership, refresh rate and FPS.
    yield case(
        49,
        "build",
        "새로 조립해 보려고 해요. 마크 할 거고 쓸 수 있는 돈은 백사십삼만 원이에요.",
        uses=["마인크래프트"],
        budget_krw=1430000,
    )
    yield case(
        50,
        "build",
        "모니터를 미리 주문했거든요. 나머지 본체만 168 안에서 코딩할 걸로 맞춰 주세요. 만원 단위요.",
        uses=["코딩"],
        budget_krw=1680000,
        scope="tower",
    )
    yield case(
        51,
        "build",
        "컴퓨터 견적 부탁드립니다. 사진 보정이 주업이에요.",
        "최대로 얼마까지 생각하세요?",
        "아직 얼마 들지 몰라서 금액은 못 정했습니다.",
        uses=["사진 보정"],
        ask="budget",
    )
    yield case(
        52,
        "build",
        "게임 방송할 데스크톱을 새로 사요. 총액 235만인데 화면까지 한꺼번에 살지는 생각 좀 해봐야겠네요.",
        uses=["게임 방송"],
        budget_krw=2350000,
        ask="scope",
    )
    yield case(
        53,
        "build",
        "문서 작업용 PC로요. 모니터까지 묶은 견적 상한은 구십칠만원입니다.",
        uses=["문서 작업"],
        scope="with_monitor",
        budget_krw=970000,
    )
    yield case(
        54,
        "build",
        "컴퓨터 처음 조립해요. 예산은 총 172만원 선입니다.",
        "기존에 가지고 계신 게 있나요?",
        "아무것도 없어서 모니터까지 함께 구입하려고 합니다.",
        scope="with_monitor",
        budget_krw=1720000,
        ask="usage",
    )
    yield case(
        55,
        "build",
        "데탑 신품으로 배그 할 건데 225만 생각합니다.",
        "쓰시는 디스플레이는요?",
        "제 모니터 주사율은 165고 QHD입니다. 게임은 110프레임 방어 목표예요.",
        uses=["배틀그라운드"],
        budget_krw=2250000,
        resolution="QHD",
        hz=165,
        fps=110,
    )
    yield case(
        56,
        "build",
        "롤 할 컴퓨터 새로 한 대요. 132만 잡고요. 쓰던 모니터는 FHD 240짜리인데 게임은 120fps면 족해요.",
        uses=["리그 오브 레전드"],
        budget_krw=1320000,
        resolution="FHD",
        hz=240,
        fps=120,
    )
    yield case(
        57,
        "build",
        "4K로 블렌더 할 조립 PC 원해요. 화면은 가지고 있으니까 견적에서 빼주시고 소비전력 적은 쪽이 좋아요.",
        uses=["블렌더"],
        scope="tower",
        resolution="4K",
        prefer=["저전력"],
        ask="budget",
    )
    yield case(
        58,
        "build",
        "전부 1,960,000원으로 조립 상담 가능해요?",
        "어디에 활용하실지요?",
        "프리미어 프로가 일순위, 가끔 메이플도 합니다. 화면 값은 제외할게요.",
        uses=["프리미어 프로", "메이플스토리"],
        budget_krw=1960000,
        scope="tower",
    )
    yield case(
        59,
        "build",
        "컴 맞출 때 총 181만원 중 GPU에 67만 원까지만 쓰려고요. 게임은 로아 하나예요.",
        uses=["로스트아크"],
        budget_krw=1810000,
        gpu_krw=670000,
    )
    yield case(
        60,
        "build",
        "본체만 구입하고 싶어요. 마지노선 백이십만원이고 조용한 걸 선호해요.",
        budget_krw=1200000,
        scope="tower",
        prefer=["저소음"],
        ask="usage",
    )
    yield case(
        61,
        "build",
        "새 시스템 조립 상담인데 209만원에 화면을 살지 말지 결정이 안 돼요. 주로 다빈치 리졸브 씁니다.",
        budget_krw=2090000,
        uses=["다빈치 리졸브"],
        ask="scope",
    )
    yield case(
        62,
        "build",
        "발로란트만 할 컴퓨터 새로 알아봐요. 158만원 상한, QHD로 초당 144프레임은 필요해요. 주사율은 모릅니다.",
        budget_krw=1580000,
        uses=["발로란트"],
        resolution="QHD",
        fps=144,
    )

    # Upgrades and recommendations. A component is not a workload.
    yield case(
        63,
        "upgrade",
        "지금 PC의 파워만 새 걸로 갈려구요. 다 합쳐 십칠만 원까진 돼요.",
        budget_krw=170000,
        items=["파워"],
        ask="usage",
    )
    yield case(
        64,
        "upgrade",
        "램을 좀 더 좋은 걸로 바꾸려구요. 오토캐드 쓰는 컴입니다.",
        uses=["오토캐드"],
        items=["메모리"],
        ask="budget",
    )
    yield case(
        65,
        "upgrade",
        "CPU랑 메인보드는 계속 쓸게요. 나머지 업글 비용은 통틀어 116만 원입니다.",
        keep=["CPU", "메인보드"],
        budget_krw=1160000,
        ask="usage",
    )
    yield case(
        66,
        "upgrade",
        "게임 방송하는데 그래픽만 교체하고 싶습니다. 글카에만 오십오만원 가능합니다.",
        uses=["게임 방송"],
        gpu_krw=550000,
        items=["그래픽카드"],
    )
    yield case(
        67,
        "upgrade",
        "컴퓨터를 업그레이드할까 합니다. SSD는 놔두고요.",
        "목적과 금액은요?",
        "사진 보정용이고 남은 부품에 총 105만 생각하고 있어요.",
        keep=["SSD"],
        uses=["사진 보정"],
        budget_krw=1050000,
    )
    yield case(
        68,
        "upgrade",
        "컴퓨터에서 쿨러 하나 교체하려고요. CPU 쿨러 교체에 총 9만 원, 소음 적은 쪽으로요.",
        items=["CPU 쿨러"],
        prefer=["저소음"],
        budget_krw=90000,
        ask="usage",
    )
    yield case(
        69,
        "upgrade",
        "로아 할 때 느려서 기존 PC 손볼까 합니다. 케이스는 그대로 둘 거고요. 그래픽카드만 교체할 생각이에요.",
        uses=["로스트아크"],
        keep=["케이스"],
        items=["그래픽카드"],
        ask="budget",
    )
    yield case(
        70,
        "upgrade",
        "코딩용 데탑에서 메인보드만 업그레이드하고 싶어요. 다 해서 28만원 안쪽으로.",
        uses=["코딩"],
        budget_krw=280000,
        items=["메인보드"],
    )
    yield case(
        71,
        "upgrade",
        "쓰던 컴에서 저장장치만 손보고 싶습니다.",
        "어떤 부품을 바꾸시려고요?",
        "바꿀 건 SSD예요. 전부 24만원이고 프리미어 프로 작업용입니다.",
        items=["SSD"],
        uses=["프리미어 프로"],
        budget_krw=240000,
    )
    yield case(
        72,
        "upgrade",
        "본체 내부를 업그레이드할래요. i7-13700K는 유지할게요. 그래픽 작업은 블렌더로 해요.",
        keep=["i7-13700K"],
        uses=["블렌더"],
        ask="budget",
    )

    yield case(
        73,
        "recommend",
        "문서 작업에 적당한 것 좀 찍어 주세요. 뭘 사야 할지 모르겠어요.",
        uses=["문서 작업"],
        ask="target",
    )
    yield case(
        74,
        "recommend",
        "포토샵 위주로 쓸 거라서 딱 맞는 부품을 권해주시면 좋겠어요. 쓸 돈은 전체 121만원입니다.",
        uses=["포토샵"],
        budget_krw=1210000,
        ask="target",
    )
    yield case(
        75,
        "recommend",
        "배그 돌리게 글카 한 장만 추천을요.",
        "모니터 상황도 알 수 있을까요?",
        "화면은 QHD고 모델은 몰라요. 그래픽 예산은 아직 비어 있어요.",
        items=["그래픽카드"],
        uses=["배틀그라운드"],
        resolution="QHD",
        ask="budget",
    )
    yield case(
        76,
        "recommend",
        "코딩용으로 뭘 고를지 같이 봐주실래요?",
        "어느 쪽인가요?",
        "모니터 한 대 골라주세요. 예산은 총 36만원.",
        uses=["코딩"],
        items=["모니터"],
        budget_krw=360000,
    )
    yield case(
        77,
        "recommend",
        "게임 방송할 건데 컴퓨터 부품 중에 뭐 살지 추천받고 싶어요.",
        uses=["게임 방송"],
        ask="target",
    )
    yield case(
        78,
        "recommend",
        "블렌더 작업에 쓸 그래픽카드를 골라주세요. GPU 한도는 칠십구만원, AMD 제품은 빼고요.",
        uses=["블렌더"],
        items=["그래픽카드"],
        gpu_krw=790000,
        exclude=["AMD"],
    )
    yield case(
        79,
        "recommend",
        "그래픽카드 사려고요. 쓸 곳은 옵치2고 모니터는 주사율 180에 FHD, 추천 가능할까요?",
        uses=["오버워치 2"],
        items=["그래픽카드"],
        resolution="FHD",
        hz=180,
        ask="budget",
    )
    yield case(
        80,
        "recommend",
        "화이트로 된 케이스 권해 주실래요? 문서 작업용이고 총 14만원 잡았어요.",
        uses=["문서 작업"],
        items=["케이스"],
        prefer=["화이트"],
        budget_krw=140000,
    )
    yield case(
        81,
        "compare",
        "영상 편집할 때 RTX 3060 Ti가 나은가요 아니면 RX 6700 XT가 나은가요?",
        uses=["영상 편집"],
        items=["RTX 3060 Ti", "RX 6700 XT"],
    )
    yield case(
        82,
        "compare",
        "CPU는 두 모델까지 추렸습니다.",
        "무엇과 무엇인가요?",
        "i5-14400F랑 Ryzen 5 7600입니다. 둘 차이를 듣고 싶어요.",
        items=["i5-14400F", "Ryzen 5 7600"],
    )
    yield case(
        83,
        "compare",
        "로아에 맞춰 그래픽 64만 원까지 보고 있어요.",
        "RX 7600 또는 RTX 4060이 후보예요.",
        "정하는 건 나중에 하고 두 후보 장단점부터요.",
        uses=["로스트아크"],
        gpu_krw=640000,
        items=["RX 7600", "RTX 4060"],
    )
    yield case(
        84,
        "compare",
        "FHD에서 발로 할 때 RTX 3070 대 RTX 4060 Ti, 차이가 궁금해요.",
        uses=["발로란트"],
        resolution="FHD",
        items=["RTX 3070", "RTX 4060 Ti"],
    )
    yield case(
        85,
        "compatibility",
        "보드로 B550 골랐거든요. Ryzen 7 5800X랑 같이 쓸 수 있는지만 봐주세요.",
        items=["B550", "Ryzen 7 5800X"],
    )
    yield case(
        86,
        "compatibility",
        "CPU를 두 개 보여 주시겠어요?",
        "목록은 i7-13700K, i5-14400F입니다.",
        "첫째 쪽을 B760에 꽂아도 되나요?",
        items=["i7-13700K", "B760"],
    )
    yield case(
        87,
        "compatibility",
        "Z790하고 i5-13600K가 서로 호환되는지 확인만 해주세요. 주문은 아닙니다.",
        items=["Z790", "i5-13600K"],
    )
    yield case(
        88,
        "compatibility",
        "코딩할 컴인데 Ryzen 5 5600과 A620 조합이 되는지 검토를 부탁드립니다.",
        uses=["코딩"],
        items=["Ryzen 5 5600", "A620"],
    )
    yield case(
        89,
        "price",
        "RX 7800 XT 한 장 가격 좀 확인할게요. 제 예산은 아직 얘기 안 했습니다.",
        items=["RX 7800 XT"],
    )
    yield case(
        90,
        "price",
        "후보 둘을 나열 부탁드려요.",
        "순서는 RTX 4080, RTX 4070 Ti입니다.",
        "후자 판매가를 알고 싶습니다.",
        items=["RTX 4070 Ti"],
    )
    yield case(
        91,
        "price",
        "상한은 164만원으로 잡아 둡니다.",
        "어떤 가격이 궁금하세요?",
        "구성 정하기 전에 i5-12400F 단가 하나만요.",
        budget_krw=1640000,
        items=["i5-12400F"],
    )
    yield case(
        92,
        "stock",
        "라이젠 쪽에서 Ryzen 7 7700 지금 수량 남은 게 있는지 궁금합니다.",
        items=["Ryzen 7 7700"],
    )
    yield case(
        93,
        "stock",
        "파워랑 SSD 둘 중 하나부터 장만할 건데요.",
        "어느 품목을 먼저 보실까요?",
        "후자만 입고 일정 확인 부탁드려요.",
        items=["SSD"],
    )
    yield case(
        94,
        "stock",
        "그래픽 쪽으로 45만원 잡아놨는데 RTX 3060 재고부터 알아봐 주실 수 있나요?",
        gpu_krw=450000,
        items=["RTX 3060"],
    )
    yield case(
        95,
        "spec",
        "제품 정보 질문입니다. RTX 4070 SUPER에 붙은 메모리가 몇 기가인지요?",
        items=["RTX 4070 SUPER"],
    )
    yield case(
        96,
        "spec",
        "메인보드 두 종 보여주세요.",
        "B650, X570 순서로 안내했습니다.",
        "왼쪽 첫 번째 모델의 포트 구성만요.",
        items=["B650"],
    )
    yield case(
        97,
        "spec",
        "포토샵용으로 i5-13600K 보고 있는데 코어 수가 어떻게 되나 궁금해요.",
        uses=["포토샵"],
        items=["i5-13600K"],
    )
    yield case(
        98,
        "support",
        "며칠 전부터 모니터가 켜졌다 꺼져요. 점검 맡기려면 어디로 가나요?",
        items=["모니터"],
    )
    yield case(
        99,
        "support",
        "RTX 3070 카드를 교체해야 할 것 같아요.",
        "상위 기종을 구매하실 계획이세요?",
        "아뇨, 초기 불량 교환 절차를 묻는 겁니다.",
        items=["RTX 3070"],
    )
    yield case(
        100,
        "support",
        "컴에서 파워가 타는 냄새가 나서 수리 문의 드립니다. 접수 순서가 궁금해요.",
        items=["파워"],
    )
