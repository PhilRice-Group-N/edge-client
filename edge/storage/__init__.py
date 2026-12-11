"""Durable local persistence for captured image pairs."""

from edge.storage.database import create_engine, create_session_factory

__all__ = ["create_engine", "create_session_factory"]
