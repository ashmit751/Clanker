"""
Scheduled and Published Content Record Model.
Stores persistent queue items for social media posts, approvals,
execution status, and platform response records.
"""
from datetime import datetime
from sqlalchemy import String, Text, DateTime, Integer, Boolean
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class ScheduledPost(Base):
    """
    Persistent task queue and publication history for social media posts.
    Enforces explicit user approval before any publishing or scheduling.
    """
    __tablename__ = "scheduled_posts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    draft_id: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    channel_id: Mapped[str] = mapped_column(String(100), nullable=False)
    channel_name: Mapped[str] = mapped_column(String(255), nullable=False)
    platform: Mapped[str] = mapped_column(String(50), nullable=False)  # youtube_shorts | instagram_reels | both

    # Media details
    media_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    media_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    media_size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    media_hash: Mapped[str] = mapped_column(String(64), default="")  # SHA-256 for duplicate post prevention

    # Content
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    caption: Mapped[str] = mapped_column(Text, nullable=False)
    hashtags: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")

    # Status: draft | pending_approval | approved | scheduled | running | completed | failed | cancelled
    status: Mapped[str] = mapped_column(String(50), default="draft", index=True)

    # Security & Confirmation
    approved_by_user: Mapped[bool] = mapped_column(Boolean, default=False)
    approved_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)

    # Timing (Asia/Kolkata timezone reference)
    scheduled_time: Mapped[datetime] = mapped_column(DateTime, nullable=True, index=True)
    executed_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)

    # Execution & Retries
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, default=3)
    error_message: Mapped[str] = mapped_column(Text, default="")

    # Platform Results
    platform_post_id: Mapped[str] = mapped_column(String(255), default="")
    platform_post_url: Mapped[str] = mapped_column(String(1000), default="")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
