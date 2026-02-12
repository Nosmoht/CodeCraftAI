from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from .activities import complete_run, evaluate_policy, execute_step, mark_step, set_run_status


@workflow.defn
class FabricRunWorkflow:
    def __init__(self) -> None:
        self.state: dict[str, Any] = {
            "status": "queued",
            "pending_step_index": None,
            "approval_reason": None,
            "approved_step_indexes": [],
            "error": None,
            "run_id": None,
        }
        self._approved: set[int] = set()

    @workflow.query
    def get_state(self) -> dict[str, Any]:
        return self.state

    @workflow.signal
    def approve_step(self, step_idx: int) -> None:
        self._approved.add(step_idx)
        self.state["approved_step_indexes"] = sorted(self._approved)

    @workflow.run
    async def run(self, run_id: str) -> dict[str, Any]:
        self.state["run_id"] = run_id
        self.state["status"] = "running"
        await workflow.execute_activity(
            set_run_status,
            args=[run_id, "running", None, None],
            start_to_close_timeout=timedelta(seconds=30),
        )

        run_snapshot = await workflow.execute_activity(
            set_run_status,
            args=[run_id, "running", None, None],
            start_to_close_timeout=timedelta(seconds=30),
        )
        steps = run_snapshot["steps"]
        last_test_output = ""

        for idx, step in enumerate(steps):
            if step.get("status") == "completed":
                continue

            policy = await workflow.execute_activity(
                evaluate_policy,
                args=[step],
                start_to_close_timeout=timedelta(seconds=30),
            )

            if policy.get("requires_approval") and idx not in self._approved:
                self.state["status"] = "awaiting_approval"
                self.state["pending_step_index"] = idx
                self.state["approval_reason"] = policy.get("reasons") or []
                await workflow.execute_activity(
                    set_run_status,
                    args=[run_id, "awaiting_approval", idx, self.state["approval_reason"]],
                    start_to_close_timeout=timedelta(seconds=30),
                )
                await workflow.wait_condition(lambda: idx in self._approved)
                self.state["status"] = "running"
                self.state["pending_step_index"] = None
                self.state["approval_reason"] = None
                await workflow.execute_activity(
                    set_run_status,
                    args=[run_id, "running", None, None],
                    start_to_close_timeout=timedelta(seconds=30),
                )

            result = await workflow.execute_activity(
                execute_step,
                args=[run_id, idx],
                start_to_close_timeout=timedelta(minutes=5),
            )

            if step.get("action_type") == "ci_run":
                last_test_output = result.get("output", "")

            if not result.get("ok", False):
                self.state["status"] = "failed"
                self.state["error"] = result.get("output", "step failed")
                await workflow.execute_activity(
                    mark_step,
                    args=[run_id, idx, "failed", self.state["error"], result.get("output", ""), result.get("metadata")],
                    start_to_close_timeout=timedelta(seconds=30),
                )
                return self.state

            await workflow.execute_activity(
                mark_step,
                args=[run_id, idx, "completed", None, result.get("output", ""), result.get("metadata")],
                start_to_close_timeout=timedelta(seconds=30),
            )

        self.state["status"] = "completed"
        await workflow.execute_activity(
            complete_run,
            args=[run_id, last_test_output],
            start_to_close_timeout=timedelta(seconds=30),
        )
        return self.state
