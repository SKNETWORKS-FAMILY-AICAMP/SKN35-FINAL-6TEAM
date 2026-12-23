"""Frozen fictional dialogues written separately from the training templates."""

from scenarios import example


def heldout():
    # Alternating customer/agent turns. No assistant reply following the last question.
    def case(dialogue, intent, **fields):
        yield (
            split,
            example(
                "authored", f"{split}-{next(numbers):02}", dialogue.split("|"), intent, **fields
            ),
        )

    numbers = iter(range(1, 100))
    split = "validation"
    yield from case(
        "백오십만 원에 발로란트용으로 조립할래요", "build", budget_krw=1500000, uses=["발로란트"]
    )
    yield from case(
        "화면은 사둬서 컴만 맞추면 돼요. 119만 원 안에서 영상 편집할 거요",
        "build",
        budget_krw=1190000,
        scope="tower",
        uses=["영상 편집"],
    )
    yield from case(
        "본체 새로 하나 견적 내주세요|어디에 쓰시나요?|영상 편집이에요",
        "build",
        uses=["영상 편집"],
        ask="budget",
    )
    yield from case(
        "예산 185만으로 모니터까지 조립 세트 알아봐요",
        "build",
        budget_krw=1850000,
        scope="with_monitor",
        ask="usage",
    )
    yield from case(
        "140만이면 롤용 새 컴 살 수 있죠? 모니터를 이 돈에 넣을지는 고민 중",
        "build",
        budget_krw=1400000,
        uses=["리그 오브 레전드"],
        ask="scope",
    )
    yield from case(
        "PC 처음 사요. 배그 하게요|예산이랑 화면은요?|180만. QHD 144 쓰는데 90프레임만 되면 됩니다",
        "build",
        uses=["배틀그라운드"],
        budget_krw=1800000,
        resolution="QHD",
        hz=144,
        fps=90,
    )
    yield from case(
        "집에 i5-12400F 있는데 그거 살려서 컴 업글하고 싶어요. 코딩용이에요",
        "upgrade",
        keep=["i5-12400F"],
        uses=["코딩"],
        ask="budget",
    )
    yield from case(
        "파워는 남기고 나머지 손봅시다. 영상 편집이 느려요. 전부 98만원",
        "upgrade",
        keep=["파워"],
        uses=["영상 편집"],
        budget_krw=980000,
    )
    yield from case(
        "SSD만 바꿀까 합니다. 예산은 총 32만원",
        "upgrade",
        items=["SSD"],
        budget_krw=320000,
        ask="usage",
    )
    yield from case(
        "로아용 부품 추천해줘요|어느 부품이요?|글카 한 장이요. 거기만 46만 쓸래요",
        "recommend",
        uses=["로스트아크"],
        gpu_krw=460000,
        items=["그래픽카드"],
    )
    yield from case(
        "포토샵 작업에 좋은 부품 추천받고 싶은데요", "recommend", uses=["포토샵"], ask="target"
    )
    yield from case(
        "RTX 3060, RTX 4060 중 블렌더에 뭐가 더 좋아요?",
        "compare",
        items=["RTX 3060", "RTX 4060"],
        uses=["블렌더"],
    )
    yield from case(
        "B650 보드 알아보는 중인데 Ryzen 5 7600하고 궁합이 맞을까요?",
        "compatibility",
        items=["B650", "Ryzen 5 7600"],
    )
    yield from case("RTX 4060 파는 값 알려주실래요?", "price", items=["RTX 4060"])
    yield from case("RTX 4070 품절 풀렸나요", "stock", items=["RTX 4070"])
    yield from case(
        "CPU 후보 둘 있어요?|i5-12400F, i5-14400F 순입니다.|뒤에 있는 모델 코어 수는요",
        "spec",
        items=["i5-14400F"],
    )
    yield from case("SSD 인식이 안 돼서 수리 접수하려는데요", "support", items=["SSD"])
    yield from case(
        "본체만 175만원에 게임 방송 하려고 합니다|알겠습니다|175는 오타고 157까지예요",
        "change",
        budget_krw=1570000,
        uses=["게임 방송"],
        scope="tower",
    )
    yield from case(
        "총 198만원 중 글카에 72만원 잡았어요|수정할까요?|나머진 그대로 두고 그래픽만 58로 해주세요",
        "change",
        budget_krw=1980000,
        gpu_krw=580000,
    )
    yield from case(
        "총 135만원에 롤 할래요|다른 게임도 하나요?|이제 롤 접었고 배그 위주로 다시 골라주세요",
        "change",
        budget_krw=1350000,
        uses=["배틀그라운드"],
    )
    yield from case(
        "예산 220만원이요|260만원까지 쓰실래요?|그건 과한데요. 처음 정한 예산 다시 보여줘요",
        "recall",
        budget_krw=2200000,
    )
    yield from case(
        "전체 180, 글카 60만원으로 잡고 있어요|네 확인했어요|글카에 80을 몰아주면 다른 부품에 얼마 남나요? 변경은 아직",
        "what_if",
        budget_krw=1800000,
        gpu_krw=600000,
        trial_gpu_krw=800000,
    )
    yield from case(
        "총 170만원에 영상 편집용 조립으로요|네|견적은 건드리지 말고 205만이면 어떻게 될지도 보고 싶어요",
        "what_if",
        budget_krw=1700000,
        uses=["영상 편집"],
        trial_budget_krw=2050000,
    )
    yield from case(
        "소음 적은 거 원해요|견적을 제안드렸어요.|남은 건 추천대로 구성해 주시면 돼요",
        "accept",
        prefer=["저소음"],
    )
    yield from case(
        "그래픽 둘만 골라주세요|RX 7600, RTX 4060 두 가지입니다.|그 카드로 가요",
        "unclear",
        ask="reference",
    )
    yield from case(
        "CPU는 인텔이면 좋겠어요|다른 선호사항은요?|인텔 조건 없애고 AMD 쪽으로 넣어주세요",
        "change",
        prefer=["AMD"],
    )
    yield from case(
        "FHD 모니터에 120fps 원해요|네|정확히는 해상도가 QHD네요",
        "change",
        resolution="QHD",
        fps=120,
    )
    yield from case(
        "총 190 중 글카는 65만 원으로 할래|확인했습니다|70만으로 하면?|변경할까요?|그래요 글카 그걸로 확정",
        "change",
        budget_krw=1900000,
        gpu_krw=700000,
    )
    yield from case(
        "SSD 계속 쓰려고요|알겠습니다|착각했어요. 남길 건 메모리예요", "change", keep=["메모리"]
    )
    yield from case(
        "모니터 포함 165만원입니다|다른 건요?|모니터는 구해서 본체만으로 고쳐줘요",
        "change",
        scope="tower",
        budget_krw=1650000,
    )

    split = "test"
    yield from case(
        "모니터는 기존에 있는 걸로 할게요. 본체만 백삼십만 원. 발로란트용으로 새로 조립 원합니다",
        "build",
        scope="tower",
        budget_krw=1300000,
        uses=["발로란트"],
    )
    yield from case(
        "이번에 컴 장만하는데 2,100,000원 넘으면 안 돼요. 4K 화면으로 사진 보정 많이 하고 가끔 배그합니다",
        "build",
        resolution="4K",
        budget_krw=2100000,
        uses=["사진 보정", "배틀그라운드"],
    )
    yield from case(
        "동생 컴을 새로 사려구요. 모니터 포함입니다|예산은요?|155까지요 만원 단위로",
        "build",
        budget_krw=1550000,
        scope="with_monitor",
        ask="usage",
    )
    yield from case(
        "컴 맞추고 싶은데 165Hz가 적혀 있어요. 주로 옵치2 합니다",
        "build",
        hz=165,
        uses=["오버워치 2"],
        ask="budget",
    )
    yield from case(
        "프리미어 프로 쓰는 데탑 새로 사고 싶어요|예산과 다른 조건 있으세요?|220만원 이하, 밤에 쓸 거라 저소음 필수",
        "build",
        budget_krw=2200000,
        uses=["프리미어 프로"],
        prefer=["저소음"],
    )
    yield from case(
        "조립 컴 하나요. 148만 원까지고 화면은 QHD 165헤르츠. 롤 120fps 나오면 만족",
        "build",
        budget_krw=1480000,
        resolution="QHD",
        hz=165,
        fps=120,
        uses=["리그 오브 레전드"],
    )
    yield from case(
        "170만 들여서 마크용 새 컴 하려구요. 디스플레이도 여기 넣을지는 미정임",
        "build",
        budget_krw=1700000,
        uses=["마인크래프트"],
        ask="scope",
    )
    yield from case(
        "작업실에 놓을 조립 본체만 185만에 세팅해줘. 블렌더 돌리고 인텔은 빼줘",
        "build",
        budget_krw=1850000,
        scope="tower",
        uses=["블렌더"],
        exclude=["인텔"],
    )
    yield from case(
        "새로 안 맞춰요. CPU만 교체하고 그래픽카드는 남길게요. 코딩하고 총액 65만원까지",
        "upgrade",
        budget_krw=650000,
        items=["CPU"],
        keep=["그래픽카드"],
        uses=["코딩"],
    )
    yield from case(
        "다빈치 리졸브 느려요. SSD 빼곤 전부 업그레이드하고 싶음",
        "upgrade",
        keep=["SSD"],
        uses=["다빈치 리졸브"],
        ask="budget",
    )
    yield from case(
        "그래픽만 업글해 주세요|어디에 얼마나 쓰실 건가요?|로아 하는데 글카 57만원까진 괜찮아요",
        "upgrade",
        uses=["로스트아크"],
        items=["그래픽카드"],
        gpu_krw=570000,
    )
    yield from case(
        "60만원 안쪽으로 램을 교체할까 해요 다른 건 아직 못 정했어요",
        "upgrade",
        items=["메모리"],
        budget_krw=600000,
        ask="usage",
    )
    yield from case(
        "메모리 업그레이드하려고요. 포토샵 쓰고 파워는 안 바꿀 거예요. 총 42만원",
        "upgrade",
        keep=["파워"],
        items=["메모리"],
        budget_krw=420000,
        uses=["포토샵"],
    )
    yield from case(
        "QHD에 어울리는 배그용 그래픽 추천받고 싶어요",
        "recommend",
        resolution="QHD",
        items=["그래픽카드"],
        uses=["배틀그라운드"],
        ask="budget",
    )
    yield from case(
        "영상 편집 하는 사람한테 하나 골라줄 수 있어요?",
        "recommend",
        uses=["영상 편집"],
        ask="target",
    )
    yield from case(
        "추천 부탁|뭘 찾으세요?|오토캐드 쓸 건데 글카요. 얘한테만 49만원 정도",
        "recommend",
        uses=["오토캐드"],
        items=["그래픽카드"],
        gpu_krw=490000,
    )
    yield from case(
        "두 개 추려줘요|1번 RTX 4060, 2번 RX 7600입니다.|마지막 거 가격대는 어떻게 되죠?",
        "price",
        items=["RX 7600"],
    )
    yield from case("RX 7800 XT 이번 주에 물량 있나요?", "stock", items=["RX 7800 XT"])
    yield from case(
        "후보 다시 보여주세요|RTX 4070 또는 RTX 4080입니다.|앞쪽 제품 메모리가 얼마예요?",
        "spec",
        items=["RTX 4070"],
    )
    yield from case(
        "Ryzen 5 5600이 고장난 것 같아요. AS 신청은 어디로?", "support", items=["Ryzen 5 5600"]
    )
    yield from case(
        "B550에 Ryzen 5 5600 같이 물려도 되나요?", "compatibility", items=["B550", "Ryzen 5 5600"]
    )
    yield from case(
        "저 롤 해요|RTX 3060과 RX 6600을 골랐어요.|둘 중에 어느 쪽이 낫다는 건지 설명 좀, 아직 확정하진 말고",
        "compare",
        items=["RTX 3060", "RX 6600"],
        uses=["리그 오브 레전드"],
    )
    yield from case(
        "RTX 4060 vs RX 7600, 영상 편집 기준 성능 차이 궁금해요",
        "compare",
        items=["RTX 4060", "RX 7600"],
        uses=["영상 편집"],
    )
    yield from case(
        "본체만 160만원에 로아용이요|네|그럼 130이면 어떨지 보기만 할래요",
        "what_if",
        scope="tower",
        uses=["로스트아크"],
        budget_krw=1600000,
        trial_budget_krw=1300000,
    )
    yield from case(
        "본체만 160만원에 로아용이요|네|쓸 수 있는 돈이 줄어서 총 130으로 내려주세요",
        "change",
        scope="tower",
        uses=["로스트아크"],
        budget_krw=1300000,
    )
    yield from case(
        "총 210만, GPU 75만으로 결정했어요|확인할게요|그걸 88만 쓰는 경우 나머지 비용은요? 그래픽만 가정이요",
        "what_if",
        budget_krw=2100000,
        gpu_krw=750000,
        trial_gpu_krw=880000,
    )
    yield from case(
        "총 210만, GPU 75만으로 결정했어요|확인할게요|그냥 GPU에 88만원 확정할래요",
        "change",
        budget_krw=2100000,
        gpu_krw=880000,
    )
    yield from case(
        "전체 240, 그래픽 99만원으로 해요|네|총 200에 그래픽 80만이면 어떻게 되나 계산만",
        "what_if",
        budget_krw=2400000,
        gpu_krw=990000,
        trial_budget_krw=2000000,
        trial_gpu_krw=800000,
    )
    yield from case(
        "예산 165만원, 글카 55만이에요|그럼 70만원으로 올릴까요?|안 올린다니까요. 처음 말씀드린 두 금액이 얼마죠",
        "recall",
        budget_krw=1650000,
        gpu_krw=550000,
    )
    yield from case(
        "전체 155만원 안으로요|알겠습니다|195만원까지 된다면요?|바꾸실 건가요?|아니요 그건 가정이고 확정한 액수가 궁금해요",
        "recall",
        budget_krw=1550000,
    )
    yield from case(
        "전체 155만원 안으로요|알겠습니다|195만원까지 된다면요?|바꾸실 건가요?|좋습니다 195로 올립시다",
        "change",
        budget_krw=1950000,
    )
    yield from case(
        "배그랑 포토샵 둘 다 해요. 175만원까지|네|포토샵은 회사에서만 써요. 여기선 조건에서 뺍시다",
        "change",
        uses=["배틀그라운드"],
        budget_krw=1750000,
    )
    yield from case(
        "제 모니터는 4K 60입니다|목표 성능은요?|화면을 잘못 봤어요 4K 말고 QHD 144입니다. 목표 fps는 모름",
        "change",
        resolution="QHD",
        hz=144,
    )
    yield from case(
        "메인보드는 놔두고 CPU를 바꿀 거예요|맞나요?|반대예요 CPU를 남기고 보드를 바꿔요",
        "change",
        keep=["CPU"],
        items=["메인보드"],
    )
    yield from case(
        "AMD 빼고 구성해 주세요|그 다음은요?|아까 AMD 빼달라는 건 철회합니다. 대신 흰색이면 좋겠어요",
        "change",
        prefer=["화이트"],
    )
    yield from case(
        "그래픽카드 후보 알려주세요|RTX 4080과 RTX 4070입니다.|그걸로 바꿀래요",
        "unclear",
        ask="reference",
    )
    yield from case(
        "부품 좀 보여줘요|CPU와 그래픽카드 중 뭐요?|그거 있잖아요 그거", "unclear", ask="reference"
    )
    yield from case(
        "총액 140만원 이내예요|이 구성으로 끝낼까요?|네, 남은 거까지 다 추천대로 가죠",
        "accept",
        budget_krw=1400000,
    )
    yield from case(
        "블렌더용입니다. 225만원까지 잡았어요|이 견적대로 진행할까요?|그대로 구성하시면 돼요",
        "accept",
        uses=["블렌더"],
        budget_krw=2250000,
    )
    yield from case(
        "글카 60만원까지예요|첫 번째 RTX 4060, 다음 RX 7600입니다.|둘 중 첫 번째로 선택을 변경할게요",
        "change",
        gpu_krw=600000,
        items=["RTX 4060"],
    )
