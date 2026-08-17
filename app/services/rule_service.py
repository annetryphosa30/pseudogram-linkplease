from typing import List
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.rule import Rule
from app.schemas.rule import RuleCreate, RuleResponse
from app.utils.logger import logger

async def create_rule(db: AsyncSession, rule_in: RuleCreate) -> Rule:
    rule = Rule(
        keyword=rule_in.keyword.strip(),
        dm_message=rule_in.dm_message.strip()
    )
    db.add(rule)
    await db.commit()
    await db.refresh(rule)
    logger.log("info", f"Rule created with ID {rule.id}", rule_id=rule.id, keyword=rule.keyword)
    return rule

async def get_all_rules(db: AsyncSession) -> List[Rule]:
    result = await db.execute(select(Rule))
    return list(result.scalars().all())

async def find_matching_rules(db: AsyncSession, text: str) -> List[Rule]:
    if not text:
        return []
    text_lower = text.lower()
    all_rules = await get_all_rules(db)
    matching = [rule for rule in all_rules if rule.keyword.lower() in text_lower]
    return matching
