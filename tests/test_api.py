import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_root_returns_service_info():
    r = client.get("/")
    assert r.status_code == 200
    body = r.json()
    assert body["service"] == "eval-service-gcp"
    assert body["version"] == "0.1.0"
    assert body["builtin_cases"] == 15
    assert "/evaluate" in body["endpoints"]


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_evaluate_builtin_set():
    r = client.post("/evaluate", json={})
    assert r.status_code == 200
    body = r.json()
    assert body["summary"]["total"] == 15
    # 13 good sample answers pass; the 2 deliberately weak ones fail.
    assert body["summary"]["passed"] == 13
    assert body["summary"]["failed"] == 2
    assert body["summary"]["pass_rate"] == round(13 / 15, 4)
    assert body["summary"]["threshold"] == 0.8
    assert body["summary"]["verdict"] == "pass"
    # Per-case scores are in range and the weak cases really failed.
    failed_ids = {res["id"] for res in body["results"] if not res["passed"]}
    assert failed_ids == {"bks-14", "bks-15"}
    for res in body["results"]:
        assert set(res["scores"]) == {"groundedness", "relevance", "accuracy"}
        assert all(0 <= v <= 2 for v in res["scores"].values())
        assert res["total"] == sum(res["scores"].values())


def test_evaluate_custom_items_good_answer_passes():
    r = client.post(
        "/evaluate",
        json={
            "items": [
                {
                    "question": "How much is shipping to Canada?",
                    "answer": "Shipping to Canada is $6.99 and takes 5-8 business days.",
                    "expected": "Shipping to Canada costs $6.99 and takes 5-8 business days.",
                }
            ]
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["summary"]["total"] == 1
    assert body["summary"]["passed"] == 1
    assert body["summary"]["verdict"] == "pass"
    assert body["results"][0]["id"] is None


def test_evaluate_custom_items_bad_answer_fails():
    r = client.post(
        "/evaluate",
        json={
            "items": [
                {
                    "question": "What is the price of 'The Midnight Bakery' paperback?",
                    "answer": "It is a great book and everyone loves it.",
                    "expected": "The paperback of 'The Midnight Bakery' costs $14.99.",
                }
            ]
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["summary"]["passed"] == 0
    assert body["summary"]["verdict"] == "fail"
    assert body["results"][0]["total"] <= 1


def test_threshold_logic():
    # 1 good + 1 bad = 50% pass rate. Default threshold 0.8 -> fail.
    payload = {
        "items": [
            {
                "question": "Can I gift-wrap my order?",
                "answer": "Yes, we offer gift wrapping for $3.50 per order.",
                "expected": "Yes, gift wrapping is available for $3.50 per order.",
            },
            {
                "question": "Can I pick up my order in store?",
                "answer": "Our store is open every day.",
                "expected": "Yes, in-store pickup is available at our Portland location with 2 hours notice.",
            },
        ]
    }
    r = client.post("/evaluate", json=payload)
    assert r.status_code == 200
    assert r.json()["summary"]["pass_rate"] == 0.5
    assert r.json()["summary"]["verdict"] == "fail"

    # Same payload with a 0.5 threshold -> pass.
    r = client.post("/evaluate", json={**payload, "threshold": 0.5})
    assert r.status_code == 200
    assert r.json()["summary"]["threshold"] == 0.5
    assert r.json()["summary"]["verdict"] == "pass"


def test_evaluate_empty_answer_scores_zero():
    r = client.post(
        "/evaluate",
        json={
            "items": [
                {
                    "question": "Do you sell ebooks?",
                    "answer": "",
                    "expected": "Yes, most titles are available as ebooks in EPUB and PDF formats.",
                }
            ]
        },
    )
    assert r.status_code == 200
    res = r.json()["results"][0]
    assert res["scores"] == {"groundedness": 0, "relevance": 0, "accuracy": 0}
    assert res["passed"] is False


def test_evaluate_rejects_bad_threshold():
    r = client.post("/evaluate", json={"threshold": 1.5})
    assert r.status_code == 422


def test_evaluate_without_body_runs_builtin_set():
    response = client.post("/evaluate")
    assert response.status_code == 200
    assert response.json()["summary"]["total"] == 15


@pytest.mark.parametrize("threshold", [-0.01, 1.01, "0.8", True, None])
def test_threshold_requires_number_in_closed_unit_interval(threshold):
    assert client.post("/evaluate", json={"threshold": threshold}).status_code == 422


@pytest.mark.parametrize("threshold", [0, 1])
def test_threshold_endpoints_are_inclusive(threshold):
    response = client.post("/evaluate", json={"threshold": threshold})
    assert response.status_code == 200
    assert response.json()["summary"]["verdict"] == ("pass" if threshold == 0 else "fail")


def test_threshold_compares_unrounded_pass_rate():
    response = client.post("/evaluate", json={"threshold": 0.8667})
    assert response.status_code == 200
    assert response.json()["summary"]["pass_rate"] == 0.8667
    assert response.json()["summary"]["verdict"] == "fail"


@pytest.mark.parametrize("payload", [
    {"itmes": []},
    {"items": [{"question": "Shipping cost?", "answer": "Free"}]},
    {"items": [{"question": " ", "answer": "Free", "expected": "Free"}]},
    {"items": [{"question": "Shipping cost?", "answer": "Free", "expected": " "}]},
    {"items": [{"question": "Shipping cost?", "answer": "Free", "expected": "Free", "extra": 1}]},
])
def test_invalid_custom_evaluation_does_not_silently_run(payload):
    assert client.post("/evaluate", json=payload).status_code == 422


@pytest.mark.parametrize("threshold", ["-0.1", "1.1", "nan", "inf", "invalid"])
def test_invalid_environment_threshold_prevents_startup(threshold):
    result = subprocess.run(
        [sys.executable, "-c", "import app.main"],
        env={**os.environ, "EVAL_PASS_RATE_THRESHOLD": threshold},
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_nonfinite_json_threshold_returns_validation_error(value):
    response = TestClient(app, raise_server_exceptions=False).post(
        "/evaluate", content='{"threshold": ' + value + '}',
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "threshold"]


def test_echoes_and_wrong_numbers_fail_the_api_gate():
    from app.eval_set import BUILTIN_CASES

    items = [
        {"question": case["question"], "expected": case["gold"], "answer": case["question"]}
        for case in BUILTIN_CASES
    ]
    items.append({"question": "Return window?", "expected": "Return within 30 days.",
                  "answer": "Return within 300 days."})
    body = client.post("/evaluate", json={"items": items}).json()
    assert body["summary"]["passed"] == 0
    assert body["summary"]["verdict"] == "fail"
