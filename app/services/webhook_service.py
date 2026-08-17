from typing import Dict, Any, Tuple
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.event import Event
from app.models.delivery import Delivery, DeliveryStatus
from app.models.blocked_duplicate import BlockedDuplicate
from app.models.deleted_comment import DeletedComment
from app.services.rule_service import find_matching_rules
from app.utils.logger import logger

async def process_webhook_event(db: AsyncSession, payload: Dict[str, Any]) -> Tuple[bool, str]:
    """
    Ingests, validates, deduplicates, and processes inbound webhook events.
    Returns: (success: bool, status_message: str)
    """
    event_id = payload.get("event_id")
    event_type = payload.get("event_type")
    data = payload.get("data", {})

    if not event_id or not event_type:
        return False, "Missing event_id or event_type"

    # 1. Deduplicate Webhook Event at DB Level
    existing_event = (await db.execute(select(Event).where(Event.event_id == event_id))).scalar()
    if existing_event:
        logger.log("info", "Duplicate webhook event skipped", event_id=event_id)
        return True, "Duplicate event skipped"

    event = Event(
        event_id=event_id,
        event_type=event_type,
        payload=payload
    )
    db.add(event)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        logger.log("info", "Duplicate webhook event skipped", event_id=event_id)
        return True, "Duplicate event skipped"

    # 2. Process based on event_type
    if event_type == "comment.deleted":
        comment_id = data.get("comment_id")
        if comment_id:
            existing_tombstone = (await db.execute(select(DeletedComment).where(DeletedComment.comment_id == comment_id))).scalar()
            if not existing_tombstone:
                tombstone = DeletedComment(comment_id=comment_id)
                db.add(tombstone)
                try:
                    await db.commit()
                except IntegrityError:
                    await db.rollback()

            await db.execute(
                update(Delivery)
                .where(
                    Delivery.comment_id == comment_id,
                    Delivery.status.in_([DeliveryStatus.PENDING, DeliveryStatus.RETRY_WAIT])
                )
                .values(status=DeliveryStatus.CANCELLED)
            )
            await db.commit()
            logger.log("info", "Processed comment.deleted event", comment_id=comment_id, event_id=event_id)

    elif event_type == "comment.created":
        comment_id = data.get("comment_id")
        text = data.get("text", "")
        author_data = data.get("from", {})
        user_id = author_data.get("user_id") if isinstance(author_data, dict) else None

        if comment_id and user_id and text:
            # Check out-of-order deletion tombstone
            deleted_check = await db.execute(
                select(DeletedComment).where(DeletedComment.comment_id == comment_id)
            )
            if deleted_check.scalar():
                logger.log("info", "Comment was already deleted before created event arrived", comment_id=comment_id)
                return True, "Comment deleted prior to creation"

            # Find matching rules
            matching_rules = await find_matching_rules(db, text)
            rule_pairs = [(str(rule.id), str(rule.dm_message)) for rule in matching_rules]

            for rule_id, dm_message in rule_pairs:
                # Check if (rule_id, user_id) delivery already exists
                existing_delivery = (await db.execute(
                    select(Delivery).where(Delivery.rule_id == rule_id, Delivery.user_id == user_id)
                )).scalar()

                if existing_delivery:
                    blocked = BlockedDuplicate(
                        event_id=event_id,
                        comment_id=comment_id,
                        rule_id=rule_id,
                        user_id=user_id,
                        blocked_reason="RULE_USER_ALREADY_EXISTS"
                    )
                    db.add(blocked)
                    await db.commit()
                    logger.log("info", "Blocked duplicate DM attempt", rule_id=rule_id, user_id=user_id, comment_id=comment_id)
                else:
                    idempotency_key = f"dm_{rule_id}_{user_id}"
                    delivery = Delivery(
                        rule_id=rule_id,
                        user_id=user_id,
                        comment_id=comment_id,
                        event_id=event_id,
                        idempotency_key=idempotency_key,
                        message=dm_message,
                        status=DeliveryStatus.PENDING
                    )
                    db.add(delivery)
                    try:
                        await db.commit()
                        logger.log("info", "Queued DM delivery", rule_id=rule_id, user_id=user_id, comment_id=comment_id)
                    except IntegrityError:
                        await db.rollback()
                        blocked = BlockedDuplicate(
                            event_id=event_id,
                            comment_id=comment_id,
                            rule_id=rule_id,
                            user_id=user_id,
                            blocked_reason="RULE_USER_ALREADY_EXISTS"
                        )
                        db.add(blocked)
                        await db.commit()
                        logger.log("info", "Blocked duplicate DM attempt", rule_id=rule_id, user_id=user_id, comment_id=comment_id)

    return True, "Event accepted"
