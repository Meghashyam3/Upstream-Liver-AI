"""Additive schema. Clinical records and existing artifacts remain readable."""

from datetime import datetime

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import deferred

from database import Base, engine


class Job(Base):
    __tablename__ = "analysis_jobs"
    id = Column(String, primary_key=True)
    patient_id = Column(Integer, ForeignKey("patients.id"), nullable=False)
    owner = Column(Integer, nullable=False, index=True)
    scan_id = Column(Integer, ForeignKey("scans.id"), unique=True)
    fingerprint = Column(String, unique=True)
    source = Column(String)
    name = Column(String)
    state = Column(String, default="queued")
    stage = Column(String, default="Waiting in queue")
    created = Column(DateTime, default=datetime.utcnow)
    started = Column(DateTime)
    updated = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    result = Column(JSON)
    model = Column(String)
    thumbnail = deferred(Column(String))
    study = Column(String)


class Revision(Base):
    __tablename__ = "mask_revisions"
    __table_args__ = (UniqueConstraint("scan_id", "number"),)
    id = Column(Integer, primary_key=True)
    scan_id = Column(Integer, ForeignKey("scans.id"))
    number = Column(Integer)
    author = Column(Integer)
    created = Column(DateTime, default=datetime.utcnow)
    notes = Column(String)
    status = Column(String)
    findings = Column(JSON)
    prefix = Column(String)


class Agreement(Base):
    __tablename__="review_agreement"
    revision=Column(Integer,ForeignKey("mask_revisions.id",ondelete="CASCADE"),primary_key=True)
    data=Column(JSON,nullable=False)


class Quality(Base):
    __tablename__="review_quality"
    revision=Column(Integer,ForeignKey("mask_revisions.id",ondelete="CASCADE"),primary_key=True)
    flags=Column(JSON)


class Draft(Base):
    __tablename__="decision_drafts"
    revision=Column(Integer,ForeignKey("mask_revisions.id",ondelete="CASCADE"),primary_key=True)
    decisions=Column(JSON)


class Annotation(Base):
    __tablename__ = "review_annotations"
    revision = Column(Integer, ForeignKey("mask_revisions.id", ondelete="CASCADE"), primary_key=True)
    data = Column(JSON)


class Audit(Base):
    __tablename__ = "workspace_events"
    id = Column(Integer, primary_key=True)
    actor = Column(Integer)
    event = Column(String)
    created = Column(DateTime, default=datetime.utcnow)


class ArchivedAt(Base):
    __tablename__ = "archive_timestamps"
    kind = Column(String,primary_key=True)
    target = Column(Integer,primary_key=True)
    created = Column(DateTime,nullable=False,default=datetime.utcnow)


class Archive(Base):
    __tablename__ = "workspace_archive"
    kind = Column(String, primary_key=True)
    target = Column(Integer, primary_key=True)
    owner = Column(Integer, nullable=False)


class Revoked(Base):
    __tablename__ = "revoked_sessions"
    token = Column(String, primary_key=True)
    expires = Column(DateTime, nullable=False)


ACTIVE = ("queued", "running", "cancelling")


def migrate():
    Base.metadata.create_all(
        engine, tables=[Agreement.__table__,ArchivedAt.__table__,Quality.__table__,Draft.__table__,Annotation.__table__,Job.__table__, Revision.__table__, Audit.__table__, Archive.__table__, Revoked.__table__]
    )
