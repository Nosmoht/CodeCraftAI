from __future__ import annotations

import os
import asyncio

from temporalio.client import Client
from temporalio.worker import Worker

from .activities import complete_run, evaluate_policy, execute_step, mark_step, set_run_status
from .workflows import FabricRunWorkflow

TEMPORAL_ADDRESS = os.getenv("TEMPORAL_ADDRESS", "temporal:7233")
TEMPORAL_NAMESPACE = os.getenv("TEMPORAL_NAMESPACE", "default")
TEMPORAL_TASK_QUEUE = os.getenv("TEMPORAL_TASK_QUEUE", "fabric-task-queue")


async def main() -> None:
    client = None
    last_err: Exception | None = None
    for _ in range(30):
        try:
            client = await Client.connect(TEMPORAL_ADDRESS, namespace=TEMPORAL_NAMESPACE)
            break
        except Exception as exc:
            last_err = exc
            await asyncio.sleep(1)
    if client is None:
        raise RuntimeError(f"Temporal unavailable: {last_err}")
    worker = Worker(
        client,
        task_queue=TEMPORAL_TASK_QUEUE,
        workflows=[FabricRunWorkflow],
        activities=[
            evaluate_policy,
            set_run_status,
            mark_step,
            execute_step,
            complete_run,
        ],
    )
    await worker.run()


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
