from fastapi.testclient import TestClient

from embkb.api import app


def test_can_diagnostics_distinguishes_code_from_measurements_and_updates_the_plan():
    client = TestClient(app)
    endpoint = "/api/rag/can/diagnose"
    first = client.post(endpoint, json={"text": (
        "hcan.Init.Prescaler = 9;\nhcan.Init.TimeSeg1 = CAN_BS1_6TQ;\nCAN->MSR = 0x1;\n"
        "CAN_RF0R=0x0\nCAN_RF1R=0x0\n环回通过"
    )})
    assert first.status_code == 200
    summary = first.json()
    assert set(summary["observations"]) == {"prescaler", "bs1", "fifo0", "fifo1", "loopback"}
    assert summary["observations"]["prescaler"]["origin"] == "configured"
    assert any("CANRX" in step["text"] for step in summary["next_steps"])
    updated = client.post(endpoint, json={"text": "CAN_RF1R=0x2\nCAN_IER=0x0", "observations": summary["observations"]}).json()
    assert updated["observations"]["fifo1"]["value"] == 2
    assert updated["observations"]["fifo0"]["value"] == 0
    assert any("FMPIE1" in step["text"] for step in updated["next_steps"])
    assert not any("CANRX" in step["text"] for step in updated["next_steps"])
    assert all(item["citations"] for item in updated["next_steps"])


def test_can_diagnostics_decodes_mode_and_bitrate_readback():
    result = TestClient(app).post("/api/rag/can/diagnose", json={"text": (
        "CAN_BTR=0x00050008\nPCLK1 = 36 MHz\n目标波特率 = 250 kbit/s\nCAN_FMR=0x1\nCAN_MSR=0x1"
    )}).json()
    reasons = "\n".join(item["text"] for item in result["candidates"])
    assert "500000 bit/s" in reasons and "250000 bit/s" in reasons
    assert "CAN_FMR.FINIT=1" in reasons
    assert "CAN_MSR" in reasons
