import pytest
from httpx import AsyncClient
from app.services.rule_service import find_matching_rules, create_rule
from app.schemas.rule import RuleCreate

@pytest.mark.asyncio
async def test_create_rule_success(async_client: AsyncClient):
    response = await async_client.post("/rules", json={
        "keyword": "PRICE",
        "dm_message": "Here's the price list: $10, $20"
    })
    assert response.status_code == 201
    data = response.json()
    assert "rule_id" in data
    assert data["keyword"] == "PRICE"
    assert data["dm_message"] == "Here's the price list: $10, $20"

@pytest.mark.asyncio
async def test_create_rule_invalid(async_client: AsyncClient):
    response = await async_client.post("/rules", json={
        "keyword": "",
        "dm_message": "Test"
    })
    assert response.status_code == 422

@pytest.mark.asyncio
async def test_keyword_case_insensitivity_and_substring_matching(db_session):
    rule = await create_rule(db_session, RuleCreate(keyword="PRICE", dm_message="Price details"))

    # Test cases matching
    matches1 = await find_matching_rules(db_session, "PRICE please")
    assert len(matches1) == 1

    matches2 = await find_matching_rules(db_session, "price please")
    assert len(matches2) == 1

    matches3 = await find_matching_rules(db_session, "Can I get the price?")
    assert len(matches3) == 1

    matches4 = await find_matching_rules(db_session, "PRICE123")
    assert len(matches4) == 1

    matches5 = await find_matching_rules(db_session, "PriCe?")
    assert len(matches5) == 1

    # Non-matching
    matches_none = await find_matching_rules(db_session, "Hello world")
    assert len(matches_none) == 0
