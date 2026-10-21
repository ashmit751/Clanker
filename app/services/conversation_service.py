"""
Conversation service — CRUD for conversations and messages.
"""
from datetime import datetime
from sqlalchemy.orm import Session
from app.models.conversation import Conversation, Message
from app.core.logging import get_logger

logger = get_logger(__name__)


class ConversationService:
    def create_conversation(self, db: Session, title: str = "New Conversation") -> Conversation:
        conv = Conversation(title=title)
        db.add(conv)
        db.commit()
        db.refresh(conv)
        logger.info(f"Created conversation {conv.id}: {conv.title}")
        return conv

    def get_conversation(self, db: Session, conversation_id: int) -> Conversation | None:
        return db.get(Conversation, conversation_id)

    def list_conversations(self, db: Session, limit: int = 50) -> list[Conversation]:
        from sqlalchemy import select
        stmt = (
            select(Conversation)
            .order_by(Conversation.is_pinned.desc(), Conversation.updated_at.desc())
            .limit(limit)
        )
        return list(db.scalars(stmt))

    def toggle_pin(self, db: Session, conversation_id: int, pinned: bool | None = None) -> Conversation | None:
        conv = db.get(Conversation, conversation_id)
        if conv:
            conv.is_pinned = (not conv.is_pinned) if pinned is None else pinned
            db.commit()
            db.refresh(conv)
            logger.info(f"Conversation {conversation_id} pinned state: {conv.is_pinned}")
        return conv

    def rename_conversation(self, db: Session, conversation_id: int, title: str) -> Conversation | None:
        conv = db.get(Conversation, conversation_id)
        if conv:
            conv.title = title
            conv.updated_at = datetime.utcnow()
            db.commit()
            db.refresh(conv)
        return conv

    def delete_conversation(self, db: Session, conversation_id: int) -> bool:
        conv = db.get(Conversation, conversation_id)
        if conv:
            db.delete(conv)
            db.commit()
            logger.info(f"Deleted conversation {conversation_id}")
            return True
        return False

    def add_message(
        self,
        db: Session,
        conversation_id: int,
        role: str,
        content: str,
        checkpoint_id: str | None = None,
    ) -> Message:
        msg = Message(conversation_id=conversation_id, role=role, content=content, checkpoint_id=checkpoint_id)
        db.add(msg)
        # Update conversation timestamp
        conv = db.get(Conversation, conversation_id)
        if conv:
            conv.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(msg)
        return msg

    def get_messages(self, db: Session, conversation_id: int) -> list[Message]:
        from sqlalchemy import select
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at)
        )
        return list(db.scalars(stmt))

    def clear_conversation(self, db: Session, conversation_id: int) -> bool:
        from sqlalchemy import delete
        db.execute(delete(Message).where(Message.conversation_id == conversation_id))
        conv = db.get(Conversation, conversation_id)
        if conv:
            conv.updated_at = datetime.utcnow()
        db.commit()
        return True

    def delete_message(self, db: Session, message_id: int) -> bool:
        msg = db.get(Message, message_id)
        if msg:
            db.delete(msg)
            db.commit()
            return True
        return False

    def delete_messages_after(self, db: Session, conversation_id: int, message_id: int) -> int:
        """Delete all messages in a conversation strictly after message_id."""
        from sqlalchemy import delete
        stmt = delete(Message).where(
            Message.conversation_id == conversation_id,
            Message.id > message_id,
        )
        res = db.execute(stmt)
        conv = db.get(Conversation, conversation_id)
        if conv:
            conv.updated_at = datetime.utcnow()
        db.commit()
        return res.rowcount

    def update_message(self, db: Session, message_id: int, content: str) -> Message | None:
        """Update content of a message and refresh conversation timestamp."""
        msg = db.get(Message, message_id)
        if msg:
            msg.content = content
            msg.created_at = datetime.utcnow()
            conv = db.get(Conversation, msg.conversation_id)
            if conv:
                conv.updated_at = datetime.utcnow()
            db.commit()
            db.refresh(msg)
        return msg

    def delete_last_assistant_message(self, db: Session, conversation_id: int) -> Message | None:
        """Delete the latest message if its role is assistant."""
        messages = self.get_messages(db, conversation_id)
        if messages and messages[-1].role == "assistant":
            last_msg = messages[-1]
            db.delete(last_msg)
            conv = db.get(Conversation, conversation_id)
            if conv:
                conv.updated_at = datetime.utcnow()
            db.commit()
            return last_msg
        return None


conversation_service = ConversationService()
