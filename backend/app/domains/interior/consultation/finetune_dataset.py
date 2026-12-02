"""Build interior consultation triplets for held-out scenarios on a shared card corpus."""

import json
from pathlib import Path
from typing import Any

from app.core.config import REPO_ROOT
from app.domains.interior.consultation.retrieval import (
    DEFAULT_CARDS,
    DEFAULT_EXPANDED,
    DEFAULT_SUPPLEMENT,
    _load_points,
)
from app.rag.dataset_builder import (
    TripletExample,
    reserved_passage_keys,
    split_triplets_by_group,
    text_fingerprint,
    verify_zero_leakage,
    write_triplet_dataset,
)

INTERIOR_DATA_DIR = REPO_ROOT / "data" / "rag" / "interior"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "data" / "rag" / "training" / "interior_finetune_v2"
SEED = 20261202

# Curated multi-constraint consultation scenarios for interior-09 through interior-24.
# Each entry: (gold_id, negative_id, scenario_group, query_style, question, negative_reason)
_EXPANDED_SCENARIOS: tuple[tuple[str, str, str, str, str, str], ...] = (
    # interior-09: Urban Concepts adhesive curtain track
    (
        "interior-09",
        "interior-18",
        "어반콘셉트 접착식 레일 벽지 제한",
        "product_condition",
        "Urban Concepts 접착식 커튼 레일을 사려는데 실크 벽지 위에 바로 붙여도 되나요?\n커튼 무게는 약 2kg 정도예요.",
        "일반 나사 고정형 VIDGA 레일 안내라 Urban Concepts의 벽지 제외 조건과 2.5kg/3.5kg 하중 기준이 없다.",
    ),
    (
        "interior-09",
        "interior-03",
        "어반콘셉트 표준형과 고강도 하중 비교",
        "product_condition",
        "어반 콘셉트 붙이는 커튼 레일은 버전별로 몇 kg까지 커튼을 걸 수 있나요?\n매끄러운 마감 면에 붙일 예정이에요.",
        "일반 커튼 시선 차단 카드에는 Urban Concepts Standard 2.5kg·Extra Strong 3.5kg 사양이 없다.",
    ),
    (
        "interior-09",
        "interior-04",
        "어반컨셉트 부착면 사전 점검",
        "product_condition",
        "타공 없이 어반 컨셉트 접착식 레일을 달고 싶은데 어떤 표면 조건을 확인해야 하나요?",
        "독립형 바닥 파티션 안내라 접착식 레일의 깨끗하고 건조·매끄러운 부착면 조건을 다루지 않는다.",
    ),
    (
        "interior-09",
        "interior-21",
        "어반콘셉트 레일 하중 초과 주의",
        "contrast",
        "두꺼운 암막 커튼을 어반콘셉트 접착식 레일에 걸려는데 허용 무게 기준이 어떻게 나뉘나요?",
        "임대 무타공 대안 비교 카드에는 해당 브랜드 두 모델의 시험 하중 수치가 없다.",
    ),
    # interior-10: Bed frame outer size vs mattress size
    (
        "interior-10",
        "interior-11",
        "매트리스 치수만 아는 침대 배치",
        "measurement",
        "슈퍼싱글 매트리스 가로·세로만 알고 있는데 이 숫자대로 방 폭에서 빼서 통로를 계산해도 될까요?",
        "하부 서랍 인출 공간 카드라 매트리스 규격과 헤드보드·프레임 바깥 치수의 차이를 직접 설명하지 않는다.",
    ),
    (
        "interior-10",
        "interior-01",
        "헤드보드와 발판 돌출 반영",
        "measurement",
        "침대 프레임에 두꺼운 쿠션 헤드보드가 달려 있는데 벽 길이랑 맞출 때 어느 치수를 봐야 하나요?",
        "방 전체 평수와 문·창 기본 실측 안내보다 헤드보드·테두리 포함 외곽 치수 기준이 직접적이다.",
    ),
    (
        "interior-10",
        "interior-12",
        "침대 교체 시 외곽 치수 대조",
        "contrast",
        "매트리스는 그대로 쓰고 프레임만 나무 테두리 있는 모델로 바꾸려는데 통로 계산을 다시 해야 하나요?",
        "벙커·로프트 침대의 천장고 카드라 일반 프레임 외곽·발판 돌출 치수 변동을 다루지 않는다.",
    ),
    (
        "interior-10",
        "interior-02",
        "프레임 바깥 폭 확인 우선순위",
        "measurement",
        "상세 페이지에서 매트리스 치수 말고 프레임 바깥 가로·세로를 따로 적어 달라고 하는 이유가 뭔가요?",
        "맞은편·엇갈린 배치 비교 카드보다 프레임 외곽 치수 구분 카드가 직접적인 근거다.",
    ),
    # interior-11: Storage bed under-bed drawer clearance
    (
        "interior-11",
        "interior-10",
        "수납 침대 옆 책상 간섭",
        "clearance",
        "아래쪽에 서랍 달린 수납 침대를 사려는데 바로 옆에 책상이 있으면 서랍 여는 데 문제가 될까요?",
        "프레임 외곽 치수 카드만으로는 하부 서랍을 끝까지 열 때 필요한 인출 깊이와 간섭을 확인하지 못한다.",
    ),
    (
        "interior-11",
        "interior-04",
        "침대 하부 서랍과 바닥 파티션 받침 충돌",
        "clearance",
        "수납형 침대 옆에 독립형 파티션을 세우려는데 침대 밑 서랍을 여는 방향이랑 겹쳐도 괜찮나요?",
        "파티션 자체 안내보다 수납 침대 서랍 완전 개방 깊이와 받침 간섭을 점검하는 카드가 직접적이다.",
    ),
    (
        "interior-11",
        "interior-14",
        "수납 침대 서랍 열림 방향 평면 점검",
        "clearance",
        "좁은 방에 하부 서랍형 침대를 놓을 때 방문이나 의자 위치랑 서랍 인출 방향을 어떻게 맞춰 봐야 하나요?",
        "붙박이장·키 큰 서랍장 동선 카드보다 침대 하부 서랍 개방 공간 카드가 질문 대상과 일치한다.",
    ),
    (
        "interior-11",
        "interior-15",
        "침대 밑 서랍 사용 여유 확보",
        "contrast",
        "수납 침대 본체는 방에 딱 맞게 들어가는데 왜 서랍 인출 깊이까지 추가로 재야 하나요?",
        "서랍장 벽 고정 전도 방지 안전 카드라 침대 하부 서랍 인출 여유와는 주제가 다르다.",
    ),
    # interior-12: Bunk / loft bed ceiling height & lower desk
    (
        "interior-12",
        "interior-02",
        "로프트 침대 하부 책상과 천장고",
        "measurement",
        "바닥이 너무 좁아서 벙커침대 아래에 책상을 넣으려는데 방 바닥 가로·세로만 재면 충분한가요?",
        "평면 맞은편 배치 카드에는 벙커·로프트 침대에 필수인 천장고와 매트리스 두께·상하단 머리 여유 기준이 없다.",
    ),
    (
        "interior-12",
        "interior-10",
        "벙커침대 매트리스 두께와 상단 여유",
        "measurement",
        "로프트 침대 위에 두꺼운 매트리스를 올리면 천장에 머리가 닿을지 뭘 대조해 봐야 하나요?",
        "평면 외곽 치수 카드라 상단 수면 공간 머리 여유와 제품별 권장 천장고 확인을 다루지 않는다.",
    ),
    (
        "interior-12",
        "interior-16",
        "벙커침대 하단 책상·의자 높이 점검",
        "contrast",
        "침대 밑 공간에 책상이 들어가는 벙커형 가구를 볼 때 아래쪽 작업 공간 높이는 어디서 확인하나요?",
        "일반 책상 깊이·모니터 거리 카드에는 로프트 침대 하단 높이와 조립 설명서 천장고 대조 안내가 없다.",
    ),
    (
        "interior-12",
        "interior-01",
        "작은방 상하 복합 배치 실측 항목",
        "measurement",
        "2층 로프트 침대로 수면 공간과 공부 자리를 위아래로 합치려는데 추가로 꼭 재야 할 방 치수가 뭔가요?",
        "기본 가로·세로 실측 카드에는 로프트·벙커침대용 천장고와 매트리스 두께 확인이 명시돼 있지 않다.",
    ),
    # interior-13: Hinged vs sliding door wardrobe
    (
        "interior-13",
        "interior-14",
        "좁은 통로의 옷장 문 방식 선택",
        "contrast",
        "침대랑 옷장 사이 간격이 빠듯한데 앞으로 당겨 여는 여닫이 옷장 대신 슬라이딩 도어 옷장이 나을까요?",
        "일반 수납 동선 카드보다 여닫이 문 개방 반경과 슬라이딩 도어·커튼형 수납을 직접 비교하는 카드가 정확하다.",
    ),
    (
        "interior-13",
        "interior-06",
        "여닫이 옷장 문짝과 의자 충돌 대안",
        "contrast",
        "책상 의자 바로 옆에 옷장을 둬야 해서 문을 열 때마다 부딪힐 것 같아요. 어떤 도어 방식을 검토할까요?",
        "기존 문·창 개폐 확인 카드에는 슬라이딩 도어 옷장이나 커튼형 수납으로 바꾸는 선택 기준이 없다.",
    ),
    (
        "interior-13",
        "interior-15",
        "슬라이딩 옷장 본체 깊이 비교",
        "measurement",
        "미닫이(슬라이딩) 옷장으로 고르면 앞쪽 문 열림 공간 대신 어떤 치수를 제품별로 비교해야 하나요?",
        "전도 방지 벽 고정 안전 카드라 옷장 본체 깊이와 도어 방식별 개방 범위 비교를 다루지 않는다.",
    ),
    (
        "interior-13",
        "interior-02",
        "커튼형 옷장과 여닫이 개방 반경",
        "contrast",
        "앞으로 문짝이 펴질 자리가 부족한 작은 침실에서 옷 수납 가구 도어 형태는 어떻게 고르나요?",
        "침대·책상 간격 카드라 옷장 여닫이 vs 슬라이딩·커튼형 선택 기준이 없다.",
    ),
    # interior-14: Built-in closet & chest of drawers traffic path
    (
        "interior-14",
        "interior-13",
        "붙박이장 앞 침대 배치와 출입 동선",
        "clearance",
        "방문에서 들어오는 길 옆에 붙박이장이랑 키 큰 서랍장이 있는데 그 앞에 침대를 바짝 붙여도 될까요?",
        "도어 방식 선택 카드보다 출입구 이동 통로와 붙박이장·서랍장 개방 구역 겹침을 보는 카드가 직접적이다.",
    ),
    (
        "interior-14",
        "interior-11",
        "키 큰 서랍장 인출과 통로 겹침",
        "clearance",
        "출입문 근처에 5단 서랍장을 두고 옆으로 지나다니려는데 서랍을 열었을 때 통로랑 겹치는지 어떻게 보나요?",
        "수납 침대 하부 서랍 카드라 일반 서랍장·붙박이장과 출입구 동선 겹침 검토와는 대상이 다르다.",
    ),
    (
        "interior-14",
        "interior-01",
        "붙박이장 개방 구역과 책상 위치 비교",
        "clearance",
        "이미 방에 붙박이장이 설치돼 있는데 책상과 침대 배치안을 비교할 때 수납장 앞 공간은 어떻게 잡나요?",
        "기본 방 평수·실측 카드보다 붙박이장·서랍장 개방 구역과 이동 통로를 함께 표시하는 카드가 구체적이다.",
    ),
    (
        "interior-14",
        "interior-15",
        "서랍장 앞 사용 공간과 동선 분리",
        "contrast",
        "서랍장 바로 앞에 책상을 마주 보게 두면 서랍 인출이랑 출입 동선에 어떤 문제가 생기나요?",
        "전도 방지 벽 고정 카드라 서랍 인출 깊이와 통로 간섭 계산을 다루지 않는다.",
    ),
    # interior-15: Chest of drawers / bookcase tip-over wall anchoring
    (
        "interior-15",
        "interior-21",
        "임대 벽면 타공 불가 시 키 큰 서랍장 안전",
        "safety_constraint",
        "전세집이라 벽에 못이나 나사를 전혀 못 박는데 키가 높은 다단 서랍장이나 책장을 그냥 세워 써도 되나요?",
        "공간 분리 가림막 대안 카드라 수납장 전도 방지 벽 고정 필수 확인과 낮은 가구 대체 기준이 없다.",
    ),
    (
        "interior-15",
        "interior-14",
        "서랍장 넘어짐 방지 고정 장치 확인",
        "safety_constraint",
        "아이도 드나드는 침실에 서랍장을 놓으려는데 앞으로 넘어지지 않게 제조사 설명서에서 뭘 꼭 확인해야 하나요?",
        "서랍 앞 동선 카드에는 전도 방지 벽 고정 장치 사용 여부 확인 안내가 없다.",
    ),
    (
        "interior-15",
        "interior-18",
        "벽 타공 금지 방의 높은 책장 대안",
        "contrast",
        "벽 고정이 필수인 높은 수납장을 월세방 벽 타공 제한 때문에 못 달면 어떤 방향으로 가구를 고르나요?",
        "커튼 레일 브래킷 고정 카드라 높은 서랍장·책장의 전도 방지 및 낮은 안정형 가구 대안을 다루지 않는다.",
    ),
    (
        "interior-15",
        "interior-11",
        "다단 서랍장 안전 고정 필수 점검",
        "safety_constraint",
        "서랍을 여러 개 열었을 때 수납장이 앞으로 쏠리는 사고를 막으려면 설치 전에 무엇을 확인하나요?",
        "침대 하부 서랍 인출 공간 카드라 독립 서랍장의 전도 방지 벽 고정 수칙을 다루지 않는다.",
    ),
    # interior-16: Desk depth & monitor distance
    (
        "interior-16",
        "interior-17",
        "대화면 모니터용 책상 깊이와 통로 균형",
        "measurement",
        "큰 모니터랑 키보드를 올려둘 건데 통로를 넓히려고 깊이 얕은 책상으로 줄여도 괜찮을까요?",
        "의자 바퀴·러그 간섭 카드라 책상 깊이에 따른 모니터 시청 거리와 장비 배치 균형을 설명하지 않는다.",
    ),
    (
        "interior-16",
        "interior-07",
        "노트북·모니터 장비 기준 책상 치수 선택",
        "measurement",
        "침실에 둘 공부·업무용 책상 가로와 깊이를 고를 때 올려둘 장비 크기랑 방 폭을 어떻게 같이 보나요?",
        "파티션 결합 책상 시야 가림 카드라 장비 치수·시청 거리 기준의 책상 깊이 선택 설명이 없다.",
    ),
    (
        "interior-16",
        "interior-02",
        "얕은 책상 선택 시 시청 거리 점검",
        "contrast",
        "방 폭이 좁아서 깊이 45~50cm대 얕은 책상을 고민 중인데 통로 말고 작업할 때 불리한 점도 확인해야 하나요?",
        "가구 간 통로 계산 카드에는 얕은 책상에서의 모니터 거리 협소 문제가 언급돼 있지 않다.",
    ),
    (
        "interior-16",
        "interior-23",
        "작업 장비 구성을 반영한 책상 깊이",
        "measurement",
        "모니터 암 없이 스탠드형 모니터와 풀배열 키보드를 쓸 때 책상 깊이와 의자 후퇴 공간을 어떻게 대조하나요?",
        "콘센트·전선 위치 카드라 책상 상판 깊이와 시청 거리 기준을 다루지 않는다.",
    ),
    # interior-17: Chair pullback, caster rotation & rug/partition base interference
    (
        "interior-17",
        "interior-05",
        "바퀴 달린 의자와 러그 가장자리 걸림",
        "clearance",
        "책상 밑에 구역 구분용 러그를 깔고 바퀴 달린 회전 의자를 쓰려는데 움직일 때 어디가 걸리는지 봐야 할까요?",
        "러그의 시각적 분위기 구분만 설명할 뿐 바퀴 의자 이동 범위와 러그 가장자리·받침 걸림을 다루지 않는다.",
    ),
    (
        "interior-17",
        "interior-04",
        "의자 후퇴 영역과 독립형 파티션 안정대 충돌",
        "clearance",
        "책상 바로 뒤에 바닥형 파티션을 세우면 의자를 뒤로 빼고 돌릴 때 받침 발판에 바퀴가 부딪히지 않을까요?",
        "파티션 일반 소개보다 바퀴 의자 후퇴·이동 범위와 러그·파티션 안정대 걸림을 평면에 표시해 보는 카드가 직접적이다.",
    ),
    (
        "interior-17",
        "interior-16",
        "의자 앉고 일어서는 별도 후퇴 깊이 확보",
        "clearance",
        "책상 뒤에 침대가 있을 때 의자를 책상 밑에 넣은 치수만 재면 안 되고 어떤 움직임 범위를 따로 잡아야 하나요?",
        "책상 상판 깊이·모니터 거리 카드보다 의자 후퇴 및 바퀴 걸림 점검 카드가 직접적이다.",
    ),
    (
        "interior-17",
        "interior-02",
        "회전 의자 바퀴 반경과 바닥 장애물 점검",
        "contrast",
        "바퀴 의자를 뒤로 밀고 회전할 때 바닥의 러그 턱이나 파티션 받침대와 간섭 없는지 어떻게 체크하나요?",
        "기본 침대·책상 맞은편 간격 카드에는 바퀴 의자와 러그 가장자리·안정대 걸림 점검 내용이 없다.",
    ),
    # interior-18: Curtain rail wall bracket vs ceiling bracket (VIDGA)
    (
        "interior-18",
        "interior-09",
        "나사 고정형 커튼 레일 벽형과 천장형 브래킷 차이",
        "mounting",
        "이케아 VIDGA 같은 공간 분리용 커튼 레일을 달 때 천장 브래킷 방식이랑 벽 브래킷 방식은 뭘 보고 고르나요?",
        "Urban Concepts 접착식 전용 카드라 벽·천장 브래킷 및 타공 고정 부속 대조를 설명하지 않는다.",
    ),
    (
        "interior-18",
        "interior-21",
        "석고보드·콘크리트 재질별 레일 고정 부속 대조",
        "mounting",
        "집주인 허락을 받아서 커튼 레일을 나사로 고정할 건데 벽이나 천장 재질에 따라 무엇을 확인해야 하나요?",
        "무타공 대안 카드라 타공 허용 시 제품 설치 가이드의 브래킷·고정 부속 대조 절차가 없다.",
    ),
    (
        "interior-18",
        "interior-04",
        "제품군별 벽형·천장형 레일 설치 가이드 확인",
        "contrast",
        "같은 커튼 레일이라도 제품마다 천장 전용인지 벽 브래킷 겸용인지 다르다던데 설치 전에 뭘 확인하나요?",
        "독립형 바닥 파티션 카드라 커튼 레일 벽형·천장형 브래킷 구분과 무관하다.",
    ),
    (
        "interior-18",
        "interior-19",
        "천장형 vs 벽형 커튼 레일 구조 선택",
        "mounting",
        "침대 가림 커튼을 설치할 때 천장 고정형과 벽 브래킷 고정형 중 우리 방 설치면에 맞는 방식을 어떻게 판단하나요?",
        "창문 채광·환기 배치 카드라 레일 브래킷 고정 방식과 설치면 재질 대조를 직접 설명하지 않는다.",
    ),
    # interior-19: Window daylight, handle & ventilation clearance
    (
        "interior-19",
        "interior-20",
        "높은 헤드보드·파티션의 창문 채광 및 손잡이 가림",
        "clearance",
        "창문 바로 앞에 높은 침대 머리판이나 가림막을 세우면 낮 채광이나 창문 여닫는 손잡이에 문제가 생길까요?",
        "외벽 습기·통풍 이격 카드라 창문 여닫이 방향·손잡이 간섭과 자연광 확보를 직접 다루지 않는다.",
    ),
    (
        "interior-19",
        "interior-03",
        "환기와 자연광을 살리는 가림막·가구 배치",
        "clearance",
        "방이 어두워지는 게 싫고 환기도 자주 해야 하는데 침대·책상·파티션을 놓을 때 창문 쪽은 어떻게 체크하나요?",
        "커튼 레일 고정 중심 카드보다 창문 위치·개폐 방향·손잡이·자연광 유입을 종합 점검하는 카드가 직접적이다.",
    ),
    (
        "interior-19",
        "interior-06",
        "커튼 닫았을 때 창문 개폐와 채광 유지 확인",
        "contrast",
        "공간 분리 가림막을 닫아 두더라도 창문 환기랑 낮 시간 채광이 막히지 않게 배치하려면 무엇부터 표시하나요?",
        "일반 문·서랍 개폐 카드에는 자연광(채광) 유입과 창문 손잡이 가림 방지가 구체화돼 있지 않다.",
    ),
    (
        "interior-19",
        "interior-22",
        "자연광 유입을 해치지 않는 침실 배치",
        "contrast",
        "낮에는 자연 채광으로 공부하고 싶은데 높은 가구나 파티션이 창을 가리지 않게 하려면 어떤 순서로 보나요?",
        "책상 작업등·간접조명 카드라 창문 채광과 환기 개폐 점검을 다루지 않는다.",
    ),
    # interior-20: Exterior wall condensation & airflow gap
    (
        "interior-20",
        "interior-19",
        "겨울철 외벽 결로와 침대·옷장 뒷면 통풍 여유",
        "measurement",
        "겨울에 습기가 차는 바깥쪽 외벽에 옷장이랑 침대를 빈틈없이 딱 붙여 놓아도 괜찮을까요?",
        "창문 채광·손잡이 개폐 카드라 외벽 밀착 시 공기 순환 저하와 습기·결로 예방 이격 여유를 다루지 않는다.",
    ),
    (
        "interior-20",
        "interior-01",
        "외벽 이격 간격을 반영한 방 안쪽 유효 치수 계산",
        "measurement",
        "외벽 쪽에 통풍 간격을 조금 띄워서 침대를 놓으려는데 방 가로·세로 치수 계산에 이 여유도 넣어야 하나요?",
        "기본 방 평수·가구 외곽 확인 카드에는 외벽 통풍·청소 여유 간격 반영이 없다.",
    ),
    (
        "interior-20",
        "interior-13",
        "외벽에 맞닿는 큰 옷장 뒤 공기 흐름 확보",
        "contrast",
        "북향 외벽에 큰 옷장을 배치할 때 곰팡이나 습기를 줄이려면 벽면에서 얼마나 여유를 볼지 왜 확인하나요?",
        "여닫이·슬라이딩 옷장 문 방식 카드라 외벽 습기 및 가구 뒷면 공기 순환 여유와는 주제가 다르다.",
    ),
    (
        "interior-20",
        "interior-14",
        "가구 뒷면 청소와 환기 간격 점검",
        "measurement",
        "바깥 공기와 맞닿은 벽에 가구를 둘 때 벽면 밀착 대신 통풍 여유를 함께 고려해야 하는 경우를 알려주세요.",
        "붙박이장 앞 출입 동선 카드라 외벽 공기 흐름·습기 예방 간격을 다루지 않는다.",
    ),
    # interior-21: Rental no-drill room division alternatives comparison
    (
        "interior-21",
        "interior-18",
        "전월세 무타공 조건에서 공간 분리 3가지 대안 비교",
        "contrast",
        "월세 계약이라 벽이랑 천장 어디에도 구멍을 못 뚫는데 침실과 공부 공간을 나누는 방법들을 한눈에 비교해 주세요.",
        "타공 브래킷 기반 커튼 레일 카드라 임대 무타공 환경의 독립형 파티션·파티션 책상·러그/조명 3대안 비교가 없다.",
    ),
    (
        "interior-21",
        "interior-09",
        "시선 차단 vs 분위기 분리 목적별 무타공 선택지",
        "contrast",
        "타공 금지 원룸에서 침대를 아예 안 보이게 가릴 때랑 공부 분위기만 나눌 때 무타공 대안이 어떻게 달라지나요?",
        "특정 브랜드 접착식 레일 사양 카드라 목적별 무타공 공간 분리 대안 비교를 제공하지 않는다.",
    ),
    (
        "interior-21",
        "interior-15",
        "집주인 타공 불허 시 가림막·구역 구분 선택 가이드",
        "contrast",
        "전세방이라 벽 손상 없이 책상과 침대 공간을 분리하고 싶은데 어떤 무타공 후보들을 목적에 따라 고르면 될까요?",
        "키 큰 서랍장 전도 방지 안전 카드라 무타공 공간 분리 수단 비교와는 주제가 다르다.",
    ),
    (
        "interior-21",
        "interior-06",
        "임대 주택 무타공 시선 차단과 구역 구분 정리",
        "contrast",
        "벽·천장 타공 없이 원룸 공간을 나누려 할 때 물리적 가림막 방식과 시각적 구분 방식에는 각각 무엇이 있나요?",
        "문·창·서랍 개폐 간섭 카드라 무타공 공간 분리 대안 비교를 다루지 않는다.",
    ),
    # interior-22: Desk task lamp & indirect sleep-zone lighting
    (
        "interior-22",
        "interior-04",
        "수면 방해 줄이는 책상 작업등과 침대 간접조명 분리",
        "zone_lighting",
        "한 방에서 밤늦게 스탠드 켜고 공부할 때 침대 쪽으로 눈부신 빛이 안 퍼지게 조명으로 구역을 나누려면 어떻게 하나요?",
        "바닥형 물리 파티션 카드라 작업등 배광 방향과 수면 구역 저눈부심 조명 분리를 다루지 않는다.",
    ),
    (
        "interior-22",
        "interior-19",
        "집중 학습 구역 조명과 휴식 구역 조명 연출",
        "zone_lighting",
        "천장 형광등 하나로 쓰니 공부 집중도 안 되고 쉴 때도 눈이 피로해요. 책상과 침대 조명을 어떻게 분리할까요?",
        "낮 시간 창문 자연광·환기 카드라 실내 작업등·수면 구역 조명 분리 방법을 설명하지 않는다.",
    ),
    (
        "interior-22",
        "interior-05",
        "작업등 빛 퍼짐 방향 점검과 가림막 병행 판단",
        "contrast",
        "책상 표면만 비추는 스탠드로 공부 구역을 나누되 침대 쪽 눈부심까지 막으려면 조명 방향과 무엇을 함께 보나요?",
        "기본 러그·작업등 소개보다 침대 쪽 눈부심 억제 조명 분리와 빛 퍼짐 방향 점검을 다룬 카드가 더 구체적이다.",
    ),
    (
        "interior-22",
        "interior-23",
        "공부·휴식 겸용 방의 조명 분리 계획",
        "zone_lighting",
        "작은 침실에서 집중하는 책상 자리와 쉬는 침대 자리를 조명 밝기·방향으로 구분하는 요령을 알려주세요.",
        "콘센트·전선 동선 카드라 작업등과 수면 조명의 시각적 구역 분리를 다루지 않는다.",
    ),
    # interior-23: Power outlets, LAN ports & cable routing
    (
        "interior-23",
        "interior-16",
        "데스크톱·충전기 사용 시 벽면 콘센트·랜포트 실측",
        "measurement",
        "책상에 데스크톱 PC랑 모니터를 두고 침대 머리맡에서 휴대폰도 충전할 건데 가구 배치 전에 벽에서 뭘 위치 확인해야 하나요?",
        "책상 상판 깊이 카드에는 벽면 콘센트·인터넷 단자 위치 확인과 전선 통로 횡단 방지 안내가 없다.",
    ),
    (
        "interior-23",
        "interior-14",
        "전선이 출입 통로를 가로지르지 않는 배치",
        "clearance",
        "책상을 창가로 옮기면 멀티탭 전선이 방문 앞 통로를 지나가게 생겼어요. 실측·배치 단계에서 어떻게 반영하나요?",
        "붙박이장·서랍장 개방 동선 카드라 콘센트 가림 및 전선 통로 횡단 방지를 다루지 않는다.",
    ),
    (
        "interior-23",
        "interior-20",
        "큰 가구 뒷면의 벽 콘센트 막힘 확인",
        "measurement",
        "침대 프레임이나 옷장을 벽에 붙이기 전에 벽면 콘센트랑 랜 단자 위치를 도면에 적어 둬야 하는 이유가 뭔가요?",
        "외벽 습기·결로 통풍 카드라 전원 콘센트·단자 접근성과 전선 동선 점검을 다루지 않는다.",
    ),
    (
        "interior-23",
        "interior-22",
        "스탠드·PC 전원 접근성을 고려한 침실 배치",
        "contrast",
        "책상 스탠드와 PC 전원선, 침대 충전기를 깔끔하고 안전하게 연결하려면 가구 배치안을 어떻게 비교하나요?",
        "조명 밝기·분위기 구분 카드라 벽면 콘센트 위치와 전선 동선 확인을 다루지 않는다.",
    ),
    # interior-24: Studio / multi-purpose room sofa & dining table circulation
    (
        "interior-24",
        "interior-02",
        "원룸에 침대·책상 외 소파·식탁 추가 시 동선 계산",
        "clearance",
        "원룸에 침대랑 책상 말고도 2인용 소파랑 작은 식탁까지 같이 넣고 싶은데 통로가 나올지 어떻게 검토하나요?",
        "침대·책상 두 가구 간격만 다루는 카드보다 소파·식탁 포함 복합 가구 외곽·사용 공간·전체 동선 카드가 직접적이다.",
    ),
    (
        "interior-24",
        "interior-16",
        "겸용 방 식탁 의자 인출과 전체 이동 경로 확인",
        "clearance",
        "작은 방 겸 거실에 테이블을 둘 때 테이블 상판 크기 외에 앉고 일어서는 공간과 창문·출입문 이동 길도 합쳐 봐야 하나요?",
        "모니터용 책상 깊이 카드라 원룸 소파·식탁 복합 배치와 출입문~창문 전체 동선 검증을 다루지 않는다.",
    ),
    (
        "interior-24",
        "interior-20",
        "소형 주거 복합 가구 배치의 평면 검증 원칙",
        "contrast",
        "침실 겸 거실로 쓰는 소형 원룸에 소파와 테이블, 침대를 함께 배치할 때 막히는 구간이 없는지 무엇으로 확인하나요?",
        "외벽과 가구 사이의 통풍 여유 카드에는 소파·테이블·침대가 놓인 방 전체의 이동 경로 검증 방법이 없다.",
    ),
    (
        "interior-24",
        "interior-14",
        "출입문에서 모든 가구·창문까지의 무장애 이동 확인",
        "clearance",
        "원룸에 소파, 테이블, 침대, 책상을 한꺼번에 넣으면 문에서 창문까지 걸어가는 길이 막히지 않는지 어떻게 보나요?",
        "붙박이장·서랍장 개폐 중심 카드보다 원룸 다종 가구(소파·테이블 포함) 통합 동선 카드가 직접적이다.",
    ),
)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]


def build_interior_finetune_dataset(
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    *,
    seed: int = SEED,
) -> dict[str, Any]:
    """Combine legacy and expanded scenarios while keeping evaluation question groups separate."""
    points = _load_points(DEFAULT_CARDS, DEFAULT_SUPPLEMENT, DEFAULT_EXPANDED)
    cards = {
        p.payload["chunk_key"]: p
        for p in points
        if p.payload["metadata"]["category"] == "침실 상담"
    }
    valid_keys = set(cards)

    reserved_files = (
        INTERIOR_DATA_DIR / "consultation_validation.jsonl",
        INTERIOR_DATA_DIR / "consultation_final_eval.jsonl",
        INTERIOR_DATA_DIR / "contrast_v2" / "validation.jsonl",
        INTERIOR_DATA_DIR / "contrast_v2" / "holdout.jsonl",
    )
    reserved = [row for file_path in reserved_files for row in _read_jsonl(file_path)]
    reserved_questions = [row["question"] for row in reserved]
    reserved_keys = reserved_passage_keys(reserved)
    reserved_groups = {
        text_fingerprint(row["scenario_group"]) for row in reserved if row.get("scenario_group")
    }

    examples: list[TripletExample] = []

    # 1) Reuse existing 64 reviewed condition-contrast training examples.
    legacy_train = _read_jsonl(INTERIOR_DATA_DIR / "contrast_v2" / "train.jsonl")
    for row in legacy_train:
        group = str(row.get("pair_id") or row.get("scenario_group") or row["id"])
        if text_fingerprint(row.get("scenario_group", group)) in reserved_groups:
            raise ValueError(f"평가 시나리오와 겹치는 학습 질문입니다: {row['id']}")
        examples.append(
            TripletExample(
                id=f"intv2-base-{row['id']}",
                question=row["question"],
                gold=list(row["gold"]),
                negative=row["negative"],
                negative_reason=row["negative_reason"],
                domain="interior",
                query_style=f"legacy_{row.get('family', 'consultation')}",
                source_group=f"legacy:{group}",
                is_synthetic_query=bool(row.get("is_test_data", True)),
            )
        )

    # 2) Add 64 curated expanded scenarios + 64 concise single-turn customer variants (= 128 new pairs -> 192 total!).
    for idx, (gold_id, neg_id, group, style, question, reason) in enumerate(
        _EXPANDED_SCENARIOS, start=1
    ):
        if text_fingerprint(group) in reserved_groups:
            raise ValueError(f"평가 시나리오와 겹치는 추가 학습 질문입니다: {group}")
        examples.append(
            TripletExample(
                id=f"intv2-exp-{idx:03d}-a",
                question=question,
                gold=[gold_id],
                negative=neg_id,
                negative_reason=reason,
                domain="interior",
                query_style=f"expanded_{style}",
                source_group=f"exp:{gold_id}",
                is_synthetic_query=True,
            )
        )
        # Concise follow-up phrasing variant in the same source_group so both stay in the same split!
        topic = cards[gold_id].payload["topics"][0]
        short_q = f"가구 배치 상담 중인데 '{group}' 상황에서 {topic} 기준으로 무엇을 먼저 확인해야 하나요?"
        examples.append(
            TripletExample(
                id=f"intv2-exp-{idx:03d}-b",
                question=short_q,
                gold=[gold_id],
                negative=neg_id,
                negative_reason=reason,
                domain="interior",
                query_style=f"expanded_{style}_concise",
                source_group=f"exp:{gold_id}",
                is_synthetic_query=True,
            )
        )

    audit = verify_zero_leakage(
        examples,
        valid_keys=valid_keys,
        reserved_questions=reserved_questions,
        reserved_passage_keys=reserved_keys,
        check_passage_isolation=False,
    )
    train_rows, val_rows = split_triplets_by_group(examples, val_ratio=0.15, seed=seed)
    return write_triplet_dataset(
        output_dir,
        train_rows,
        val_rows,
        audit=audit,
        extra_metadata={
            "domain": "interior",
            "seed": seed,
            "indexed_cards": len(points),
            "consultation_cards": len(valid_keys),
            "heldout_passage_policy": "shared_reference_passages",
            "shared_heldout_gold_passages": sorted(
                {key for row in reserved for key in row["gold"]}
                & {key for row in train_rows for key in (*row.gold, row.negative)}
            ),
            "reserved_scenario_groups_checked": len(reserved_groups),
        },
    )


if __name__ == "__main__":
    manifest = build_interior_finetune_dataset()
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
