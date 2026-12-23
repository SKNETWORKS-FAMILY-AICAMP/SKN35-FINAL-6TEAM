import pytest

from app.companies import policy_consultation
from app.companies.policy_documents import PolicyDocument


@pytest.mark.parametrize(
    ("question", "topics"),
    [
        ("배송에 얼마나 걸려요?", ["delivery_time"]),
        ("택배비가 얼마나 나와요?", ["shipping_fee"]),
        ("방문 설치도 해주시나요?", ["installation_service"]),
        ("기본 배송비와 설치비 얼마예요?", ["shipping_fee", "installation_fee"]),
        ("배송 정책 알려주세요.", ["shipping_fee", "delivery_time"]),
        ("방문 설치 가능 여부와 설치비는요?", ["installation_fee", "installation_service"]),
        (
            "판매 정책 알려주세요.",
            ["shipping_fee", "delivery_time", "installation_fee", "installation_service"],
        ),
    ],
)
def test_answers_only_requested_topics_for_the_bound_seller(monkeypatch, question, topics):
    requested = []

    def load(domain, company_id, topic, *, root):
        assert (domain, company_id) == ("hardware", 17)
        requested.append(topic)
        return PolicyDocument(
            topic=topic,
            version=3,
            title=f"시험용 {topic}",
            text=f"가상 정책 {topic}",
            source_url=f"https://shop.example/{topic}",
        )

    monkeypatch.setattr(policy_consultation, "load_policy", load)
    reply = policy_consultation.answer_policy(question, domain="hardware", company_id=17)
    assert requested == topics
    assert reply["sources"] == [
        {"title": f"시험용 {topic} (v3)", "url": f"https://shop.example/{topic}"}
        for topic in topics
    ]
    assert reply["text"].splitlines() == [
        f"[{index}] 가상 정책 {topic}" for index, topic in enumerate(topics, 1)
    ]


def test_private_order_and_technical_questions_do_not_use_policy_documents(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("개별 주문·기술 상담에는 판매 정책을 조회할 수 없습니다.")

    monkeypatch.setattr(policy_consultation, "load_policy", unexpected)
    for text in ("어제 주문한 책상 배송은 언제 돼요?", "택배가 지금 어디쯤 왔나요?"):
        reply = policy_consultation.answer_policy(text, domain="interior", company_id=17)
        assert not reply["sources"] and "주문 내역" in reply["text"]
    for text in (
        "레일을 벽지에 설치할 수 있나요?",
        "보드 어디쯤 장착하나요?",
        "반품 배송비 얼마예요?",
    ):
        assert policy_consultation.answer_policy(text, domain="hardware", company_id=17) is None


@pytest.mark.parametrize("unavailable", [True, False])
def test_no_citation_for_unreadable_or_unpublished_policy(monkeypatch, unavailable):
    def load(domain, company_id, topic, *, root):
        assert (domain, company_id, topic) == ("interior", 42, "installation_fee")
        if unavailable:
            raise OSError("test storage unavailable")
        return None

    monkeypatch.setattr(policy_consultation, "load_policy", load)
    reply = policy_consultation.answer_policy("설치비는요?", domain="interior", company_id=42)
    assert not reply["sources"] and "판매처" in reply["text"]
