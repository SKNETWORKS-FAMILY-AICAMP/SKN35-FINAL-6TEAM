"""PC 부품 이름을 소리 내어 읽는 법. 음성 읽기 경로가 프론트로 내려 줍니다.

prefix=True 인 이름 바로 뒤의 숫자는 한 자리씩 읽습니다("RTX 5070" → "알티엑스 오공칠공").
영문과 붙은 숫자("14700K", "9800X3D")는 프론트 규칙이 따로 한 자리씩 읽습니다.
하드웨어에서만 쓰는 단위(_UNITS)도 여기서 내려 줍니다. 기가·와트·헤르츠 같은 공통 단위는 프론트 엔진에 있습니다.
"""

from app.contracts.voice import ReadingEntry

_READINGS: tuple[tuple[str, str, bool], ...] = (
    # 그래픽카드
    ("GeForce", "지포스", False),
    ("RTX", "알티엑스", True),
    ("GTX", "지티엑스", True),
    ("Radeon", "라데온", False),
    ("RX", "알엑스", True),
    ("Arc", "아크", False),
    ("Ti", "티아이", False),
    ("SUPER", "슈퍼", False),
    ("XTX", "엑스티엑스", False),
    ("XT", "엑스티", False),
    ("NVIDIA", "엔비디아", False),
    ("DLSS", "디엘에스에스", False),
    # CPU
    ("Ryzen 3", "라이젠 쓰리", False),
    ("Ryzen 5", "라이젠 파이브", False),
    ("Ryzen 7", "라이젠 세븐", False),
    ("Ryzen 9", "라이젠 나인", False),
    ("Ryzen", "라이젠", False),
    ("Threadripper", "스레드리퍼", False),
    ("Core Ultra 5", "코어 울트라 파이브", False),
    ("Core Ultra 7", "코어 울트라 세븐", False),
    ("Core Ultra 9", "코어 울트라 나인", False),
    ("Core Ultra", "코어 울트라", False),
    ("Core", "코어", False),
    ("i3", "아이쓰리", False),
    ("i5", "아이파이브", False),
    ("i7", "아이세븐", False),
    ("i9", "아이나인", False),
    ("X3D", "엑스쓰리디", False),
    ("Intel", "인텔", False),
    ("AMD", "에이엠디", False),
    # 메모리·저장장치
    ("GDDR6X", "지디디알 식스엑스", False),
    ("GDDR6", "지디디알 식스", False),
    ("GDDR7", "지디디알 세븐", False),
    ("DDR4", "디디알 포", False),
    ("DDR5", "디디알 파이브", False),
    ("NVMe", "엔브이엠이", False),
    ("M.2", "엠닷투", False),
    ("SSD", "에스에스디", False),
    ("HDD", "에이치디디", False),
    ("SATA", "사타", False),
    ("PCIe", "피씨아이이", False),
    ("Gen4", "젠 포", False),
    ("Gen5", "젠 파이브", False),
    # 보드·케이스·파워
    ("Micro-ATX", "마이크로 에이티엑스", False),
    ("mATX", "마이크로 에이티엑스", False),
    ("Mini-ITX", "미니 아이티엑스", False),
    ("ATX", "에이티엑스", False),
    ("ITX", "아이티엑스", False),
    ("80 PLUS", "팔십 플러스", False),
    ("Bronze", "브론즈", False),
    ("Gold", "골드", False),
    ("Platinum", "플래티넘", False),
    ("Titanium", "티타늄", False),
    # 일반 약어
    ("CPU", "씨피유", False),
    ("GPU", "지피유", False),
    ("VRAM", "브이램", False),
    ("RAM", "램", False),
    ("PSU", "파워", False),
    ("TDP", "티디피", False),
    ("AIO", "일체형 수랭", False),
    ("FHD", "에프에이치디", False),
    ("QHD", "큐에이치디", False),
    ("UHD", "유에이치디", False),
    ("4K", "포케이", False),
    ("OLED", "올레드", False),
    ("RGB", "알지비", False),
    ("HDMI", "에이치디엠아이", False),
    ("DisplayPort", "디스플레이포트", False),
    ("Wi-Fi", "와이파이", False),
    ("Bluetooth", "블루투스", False),
)


# 수 바로 뒤에 오는 하드웨어 단위. 긴 것과 짧은 것의 순서는 프론트가 길이로 맞춥니다.
_UNITS: tuple[tuple[str, str], ...] = (
    ("GB/s", "기가바이트 퍼 세컨드"),
    ("MB/s", "메가바이트 퍼 세컨드"),
    ("Gbps", "기가비피에스"),
    ("Mbps", "메가비피에스"),
    ("GbE", "기가비트 이더넷"),
    ("fps", "프레임"),
    ("RPM", "알피엠"),
    ("nm", "나노"),
)


def reading_dictionary() -> list[ReadingEntry]:
    names = [ReadingEntry(text=t, spoken=s, prefix=p) for t, s, p in _READINGS]
    return names + [ReadingEntry(text=t, spoken=s, unit=True) for t, s in _UNITS]


# 서버 받아쓰기(누르고 말하기)에 주는 용어 힌트. 상품 이름의 영문·숫자 표기를 맞추는 데 씁니다.
# 공급자 안내 길이 한도를 생각해 짧게 둡니다. 실제 상품 목록이 아니라 표기 예시입니다.
_TRANSCRIPTION_HINT = (
    "PC 부품 상담입니다. 표기 예: RTX 5070 Ti, RX 9070 XT, 라이젠 7 9800X3D, "
    "인텔 코어 i5-14600K, DDR5 32GB, NVMe SSD 1TB, 850W 파워, B650 메인보드, 쿨러, 케이스."
)


def transcription_hint() -> str:
    return _TRANSCRIPTION_HINT


# 받아쓴 글 교정에 주는 용어. 소리가 비슷한 말을 고를 후보입니다. 상품 목록이 아니라 상담에서 자주 나오는 말입니다.
_CORRECTION_WORDS = (
    "고성능, 저전력, 가성비, 게이밍, 사무용, 영상 편집, 렌더링, 방송, 코딩, 개발, 딥러닝, 인공지능, "
    "로컬 LLM, 클로드, 챗GPT, 스테이블 디퓨전, 배틀그라운드, 리그 오브 레전드, 발로란트, 오버워치, "
    "메인보드, 그래픽카드, 파워, 쿨러, 공랭, 수랭, 케이스, 모니터, 램, 메모리, 저장장치, "
    "견적, 예산, 조립, 업그레이드, 호환, 소음, 발열"
)


def correction_terms() -> str:
    names = ", ".join(f"{spoken}({text})" for text, spoken, _ in _READINGS if spoken != text)
    return f"{_CORRECTION_WORDS}, {names}"
