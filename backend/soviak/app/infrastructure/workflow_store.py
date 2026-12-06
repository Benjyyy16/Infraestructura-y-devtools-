from __future__ import annotations

from threading import Lock
from uuid import UUID

from ..domain.runtime import WorkflowRecord


class WorkflowNotFound(KeyError):
    pass


class InMemoryWorkflowStore:
    """Local MVP store. Replace with transactional PostgreSQL persistence."""

    def __init__(self) -> None:
        self._workflows: dict[UUID, WorkflowRecord] = {}
        self._lock = Lock()

    def create(self, workflow: WorkflowRecord) -> WorkflowRecord:
        with self._lock:
            self._workflows[workflow.workflow_id] = workflow
            return workflow

    def get(self, workflow_id: UUID) -> WorkflowRecord:
        with self._lock:
            workflow = self._workflows.get(workflow_id)
            if workflow is None:
                raise WorkflowNotFound(str(workflow_id))
            return workflow

    def save(self, workflow: WorkflowRecord) -> WorkflowRecord:
        with self._lock:
            if workflow.workflow_id not in self._workflows:
                raise WorkflowNotFound(str(workflow.workflow_id))
            self._workflows[workflow.workflow_id] = workflow
            return workflow

    def list(self) -> tuple[WorkflowRecord, ...]:
        with self._lock:
            return tuple(self._workflows.values())

