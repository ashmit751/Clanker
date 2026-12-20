"""
Conversation service — CRUD, editing, response versioning, and branching for conversations/messages.
"""
import json
import uuid
from datetime import datetime
from sqlalchemy import select, delete, func
from sqlalchemy.orm import Session
from app.models.conversation import Conversation, Message
from app.core.logging import get_logger

logger = get_logger(__name__)


class ConversationService:
    def create_conversation(
        self,
        db: Session,
        title: str = "New Conversation",
        *,
        parent_conversation_id: int | None = None,
        branch_from_message_id: int | None = None,
        runtime_epoch: int = 0,
    ) -> Conversation:
        conv = Conversation(
            title=title,
            parent_conversation_id=parent_conversation_id,
            branch_from_message_id=branch_from_message_id,
            runtime_epoch=runtime_epoch,
            seeded_epoch=0,
            session_uid=uuid.uuid4().hex[:12],
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)
        logger.info(f"Created conversation {conv.id}: {conv.title}")
        return conv

    def get_conversation(self, db: Session, conversation_id: int) -> Conversation | None:
        return db.get(Conversation, conversation_id)

    def list_conversations(self, db: Session, limit: int = 50) -> list[Conversation]:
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
        msg = Message(
            conversation_id=conversation_id,
            role=role,
            content=content,
            checkpoint_id=checkpoint_id,
            versions_json=None,
            active_version=0,
        )
        db.add(msg)
        conv = db.get(Conversation, conversation_id)
        if conv:
            conv.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(msg)
        return msg

    def get_messages(self, db: Session, conversation_id: int) -> list[Message]:
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.id.asc())
        )
        return list(db.scalars(stmt))

    def clear_conversation(self, db: Session, conversation_id: int) -> bool:
        db.execute(delete(Message).where(Message.conversation_id == conversation_id))
        conv = db.get(Conversation, conversation_id)
        if conv:
            conv.runtime_epoch = int(getattr(conv, "runtime_epoch", 0) or 0) + 1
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
        """Update content of a message while preserving its original created_at/order."""
        msg = db.get(Message, message_id)
        if msg:
            msg.content = content
            conv = db.get(Conversation, msg.conversation_id)
            if conv:
                conv.updated_at = datetime.utcnow()
            db.commit()
            db.refresh(msg)
        return msg

    def bump_runtime_epoch(self, db: Session, conversation_id: int) -> int:
        """Increment runtime_epoch so Harness starts a clean session after edit/retry."""
        conv = db.get(Conversation, conversation_id)
        if not conv:
            return 0
        conv.runtime_epoch = int(getattr(conv, "runtime_epoch", 0) or 0) + 1
        conv.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(conv)
        return conv.runtime_epoch

    def mark_epoch_seeded(self, db: Session, conversation_id: int, epoch: int) -> None:
        """Record that preceding history has already been seeded into DSH for this epoch."""
        conv = db.get(Conversation, conversation_id)
        if not conv:
            return
        conv.seeded_epoch = epoch
        db.commit()

    def ensure_session_uid(self, db: Session, conversation_id: int) -> str:
        """Ensure legacy conversations have a globally unique DSH session UID."""
        conv = db.get(Conversation, conversation_id)
        if not conv:
            return uuid.uuid4().hex[:12]
        if not getattr(conv, "session_uid", None):
            conv.session_uid = uuid.uuid4().hex[:12]
            db.commit()
            db.refresh(conv)
        return conv.session_uid

    @staticmethod
    def get_message_versions(msg: Message) -> list[str]:
        raw = getattr(msg, "versions_json", None)
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list) and parsed:
                    return [str(v) for v in parsed]
            except (json.JSONDecodeError, TypeError):
                pass
        return [msg.content]

    def record_message_version(self, db: Session, message_id: int, new_content: str) -> Message | None:
        """
        Append a regenerated assistant response as a new version on the SAME message row.
        Never duplicates rows and preserves prior versions for < prev / next > navigation.
        """
        msg = db.get(Message, message_id)
        if not msg:
            return None
        versions = self.get_message_versions(msg)
        if not versions:
            versions = [msg.content]
        versions.append(new_content)
        msg.versions_json = json.dumps(versions, ensure_ascii=False)
        msg.active_version = len(versions) - 1
        msg.content = new_content
        conv = db.get(Conversation, msg.conversation_id)
        if conv:
            conv.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(msg)
        return msg

    def switch_message_version(self, db: Session, message_id: int, version_index: int) -> Message | None:
        """Switch the active version displayed for a multi-version assistant message."""
        msg = db.get(Message, message_id)
        if not msg:
            return None
        versions = self.get_message_versions(msg)
        if version_index < 0 or version_index >= len(versions):
            raise ValueError(f"Version index {version_index} out of range (0..{len(versions) - 1})")
        msg.active_version = version_index
        msg.content = versions[version_index]
        conv = db.get(Conversation, msg.conversation_id)
        if conv:
            conv.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(msg)
        return msg

    def count_branches(self, db: Session, conversation_id: int) -> int:
        stmt = select(func.count(Conversation.id)).where(
            Conversation.parent_conversation_id == conversation_id
        )
        return int(db.scalar(stmt) or 0)

    def branch_conversation(
        self,
        db: Session,
        conversation_id: int,
        message_id: int,
        title: str | None = None,
    ) -> tuple[Conversation, list[Message]]:
        """
        Create a new independent Conversation containing copies of all messages
        up to and including `message_id`. The parent conversation is never modified.
        """
        parent = db.get(Conversation, conversation_id)
        if not parent:
            raise ValueError("Source conversation not found")

        target_msg = db.get(Message, message_id)
        if not target_msg or target_msg.conversation_id != conversation_id:
            raise ValueError("Target branch message not found in conversation")

        # Count existing branches to generate a clear, unique title
        existing_count = self.count_branches(db, conversation_id)
        base_title = (title or "").strip()
        if not base_title:
            clean_parent = parent.title.split(" (Branch", 1)[0].strip() or "Conversation"
            suffix = f"Branch {existing_count + 1}" if existing_count > 0 else "Branch"
            base_title = f"{clean_parent[:210]} ({suffix})"

        branch = Conversation(
            title=base_title,
            parent_conversation_id=parent.id,
            branch_from_message_id=target_msg.id,
            runtime_epoch=1,  # Fresh Harness session seeded ONCE from copied history
            seeded_epoch=0,
            session_uid=uuid.uuid4().hex[:12],
        )
        db.add(branch)
        db.flush()  # Assign branch.id without committing partially

        source_msgs = list(
            db.scalars(
                select(Message)
                .where(
                    Message.conversation_id == conversation_id,
                    Message.id <= target_msg.id,
                )
                .order_by(Message.id.asc())
            )
        )

        copied_msgs: list[Message] = []
        for src in source_msgs:
            copy = Message(
                conversation_id=branch.id,
                role=src.role,
                content=src.content,
                checkpoint_id=src.checkpoint_id,
                versions_json=None,
                active_version=0,
                created_at=src.created_at,
            )
            db.add(copy)
            copied_msgs.append(copy)

        db.commit()
        db.refresh(branch)
        for m in copied_msgs:
            db.refresh(m)

        logger.info(
            f"Branched conversation {parent.id} at message {target_msg.id} -> new branch {branch.id} ({len(copied_msgs)} msgs)"
        )
        return branch, copied_msgs

    def get_branch_info(self, db: Session, conversation_id: int) -> dict:
        """Return parent + child + sibling branch relationships for a conversation."""
        conv = db.get(Conversation, conversation_id)
        if not conv:
            return {"active_id": conversation_id, "parent": None, "branch_from_message_id": None, "branches": [], "siblings": []}

        parent_obj = None
        siblings: list[dict] = []
        if conv.parent_conversation_id:
            p = db.get(Conversation, conv.parent_conversation_id)
            if p:
                parent_obj = {"id": p.id, "title": p.title}
                sib_rows = list(
                    db.scalars(
                        select(Conversation)
                        .where(Conversation.parent_conversation_id == p.id)
                        .order_by(Conversation.id.asc())
                    )
                )
                siblings = [
                    {
                        "id": s.id,
                        "title": s.title,
                        "branch_from_message_id": s.branch_from_message_id,
                        "updated_at": s.updated_at.isoformat(),
                    }
                    for s in sib_rows
                ]

        child_rows = list(
            db.scalars(
                select(Conversation)
                .where(Conversation.parent_conversation_id == conv.id)
                .order_by(Conversation.id.asc())
            )
        )
        children = [
            {
                "id": ch.id,
                "title": ch.title,
                "branch_from_message_id": ch.branch_from_message_id,
                "updated_at": ch.updated_at.isoformat(),
            }
            for ch in child_rows
        ]
        return {
            "active_id": conv.id,
            "parent": parent_obj,
            "branch_from_message_id": conv.branch_from_message_id,
            "branches": children,
            "siblings": siblings,
        }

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
