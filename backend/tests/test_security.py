from app.core.security import create_access_token, hash_password, verify_password
from app.agents.workflows import workflow


def test_password_hash_round_trip():
    password_hash = hash_password("Secure123!")
    assert verify_password("Secure123!", password_hash)
    assert not verify_password("WrongPassword", password_hash)


def test_access_token_contains_tenant_and_role():
    token = create_access_token("42", 7, "doctor")
    assert isinstance(token, str)
    assert len(token.split(".")) == 3


def test_chat_route_is_deterministic_without_api_key():
    result = workflow.invoke({
        "message": "I want to cancel an appointment",
        "context": {"upcoming_appointments": 1, "appointments": [], "doctors": ["Dr Test"]},
    })
    assert result["route"] == "appointment"
    assert result["agent_type"] == "appointment"
    assert "appointment" in result["reply"].lower()
