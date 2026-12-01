from pathlib import Path


SAMPLE_DIR = Path(__file__).resolve().parents[2] / "sample_contracts"


def test_complete_upload_analyze_rate_limit_resume_qa_review_report_compare(test_env):
    client, db, ai, user = test_env

    # 1. Upload synthetic Service Agreement
    msa_bytes = (SAMPLE_DIR / "02_synthetic_service_agreement.txt").read_bytes()
    up_resp = client.post(
        "/api/v1/contracts/upload",
        files={"file": ("02_synthetic_service_agreement.txt", msa_bytes, "text/plain")},
        data={
            "title": "Synthetic MSA Test",
            "contract_type": "Master service agreement",
            "reviewing_party": "Customer",
            "tags": "synthetic,msa",
        },
    )
    assert up_resp.status_code == 200
    contract_id = up_resp.json()["contract"]["id"]

    # 2. Start analysis (executes initial 2 stages)
    start_resp = client.post(
        f"/api/v1/contracts/{contract_id}/analyze",
        json={
            "analysis_mode": "balanced",
            "consent_confirmed": True,
            "reviewing_party": "Customer",
        },
    )
    assert start_resp.status_code == 200
    job_id = start_resp.json()["job"]["id"]
    assert start_resp.json()["job"]["completed_stages"] == 2
    assert start_resp.json()["job"]["progress_percent"] == 20.0

    # 3. Simulate Groq 429 rate limit during next stage, verify persistence & resume
    ai.fail_next_with_rate_limit = True
    rl_resp = client.post(f"/api/v1/jobs/{job_id}/advance", json={"max_stages": 2})
    assert rl_resp.status_code == 200
    assert rl_resp.json()["job"]["status"] == "rate_limited"
    assert rl_resp.json()["job"]["completed_stages"] == 2

    # Resume and run remaining stages to completion
    res_resp = client.post(f"/api/v1/jobs/{job_id}/resume")
    assert res_resp.status_code == 200
    while res_resp.json()["job"]["status"] != "completed":
        res_resp = client.post(f"/api/v1/jobs/{job_id}/advance", json={"max_stages": 3})
        assert res_resp.status_code == 200
        assert res_resp.json()["job"]["status"] != "failed"

    assert res_resp.json()["job"]["progress_percent"] == 100.0

    # 4. Inspect full persisted analysis
    analysis = client.get(f"/api/v1/contracts/{contract_id}/analysis").json()
    assert analysis["run"]["status"] == "completed"
    assert len(analysis["clauses"]) >= 41
    assert len(analysis["risks"]) >= 1
    assert len(analysis["obligations"]) >= 1
    assert len(analysis["evidence_spans"]) >= 1
    assert analysis["run"]["risk_score"] is not None

    # 5. Grounded Q&A and Insufficient-Evidence abstention
    qa_ok = client.post(
        f"/api/v1/contracts/{contract_id}/chat",
        json={"question": "Can Customer terminate for convenience?", "consent_confirmed": True},
    )
    assert qa_ok.status_code == 200
    assert qa_ok.json()["insufficient_evidence"] is False
    assert len(qa_ok.json()["evidence"]) >= 1

    qa_unk = client.post(
        f"/api/v1/contracts/{contract_id}/chat",
        json={"question": "Does this contract mention cryptocurrency mining on Mars?", "consent_confirmed": True},
    )
    assert qa_unk.status_code == 200
    assert qa_unk.json()["insufficient_evidence"] is True
    assert "Insufficient contractual evidence" in qa_unk.json()["direct_answer"]

    # 6. Human Review decision
    first_risk_id = analysis["risks"][0]["id"]
    rev = client.post(
        f"/api/v1/findings/{first_risk_id}/review",
        json={"finding_type": "risk", "decision": "approved", "reviewer_notes": "Confirmed with legal lead."},
    )
    assert rev.status_code == 200

    # 7. Generate and download PDF, DOCX, CSV, JSON reports
    for fmt in ("pdf", "docx", "csv", "json"):
        rep = client.post(
            f"/api/v1/contracts/{contract_id}/reports",
            json={"report_type": "detailed_audit", "file_format": fmt},
        )
        assert rep.status_code == 200
        rep_id = rep.json()["report"]["id"]
        dl = client.get(f"/api/v1/reports/{rep_id}/download")
        assert dl.status_code == 200
        assert len(dl.content) > 100
        if fmt == "pdf":
            assert dl.content.startswith(b"%PDF-")

    # 8. Upload NDA & Compare two contracts
    nda_bytes = (SAMPLE_DIR / "01_synthetic_nda.txt").read_bytes()
    up_nda = client.post(
        "/api/v1/contracts/upload",
        files={"file": ("01_synthetic_nda.txt", nda_bytes, "text/plain")},
    )
    assert up_nda.status_code == 200
    nda_id = up_nda.json()["contract"]["id"]

    cmp_resp = client.post(
        "/api/v1/contracts/compare",
        json={"contract_a_id": contract_id, "contract_b_id": nda_id, "explain_with_ai": True, "consent_confirmed": True},
    )
    assert cmp_resp.status_code == 200
    assert cmp_resp.json()["summary_counts"]["removed"] + cmp_resp.json()["summary_counts"]["added"] > 0

    # 9. Dashboard & API Usage check
    dash = client.get("/api/v1/dashboard")
    assert dash.status_code == 200
    assert dash.json()["metrics"]["total_contracts"] == 2
    assert dash.json()["metrics"]["completed_analyses"] == 1
