import json

import pytest

from etl.adapters.taskqueue_cloudtasks import TaskQueueCloudTasks
from etl.runs.models import TaskPayload


class FakeClient:
    def __init__(self) -> None:
        self.created = []

    def queue_path(self, project, region, queue):
        return f"projects/{project}/locations/{region}/queues/{queue}"

    def create_task(self, parent, task):
        self.created.append((parent, task))


def test_creates_http_task_with_oidc_on_flow_queue():
    client = FakeClient()
    queue = TaskQueueCloudTasks("prj", "europe-west1", "tasks@prj.iam", client=client)
    payload = TaskPayload(run_key="main@2026-12-09T10:15:00+00:00", flow="main")
    queue.enqueue(payload, "https://svc.run.app/")

    parent, task = client.created[0]
    assert parent == "projects/prj/locations/europe-west1/queues/etl-main"
    assert task.http_request.url == "https://svc.run.app/tasks/main"
    assert task.http_request.oidc_token.service_account_email == "tasks@prj.iam"
    assert task.http_request.oidc_token.audience == "https://svc.run.app"
    assert json.loads(task.http_request.body)["run_key"] == payload.run_key
    assert task.dispatch_deadline.total_seconds() == 1200


def test_requires_target_url():
    queue = TaskQueueCloudTasks("prj", "europe-west1", "sa", client=FakeClient())
    with pytest.raises(ValueError):
        queue.enqueue(TaskPayload(run_key="k", flow="main"))


def test_all_loads_share_one_queue():
    client = FakeClient()
    queue = TaskQueueCloudTasks("prj", "europe-west1", "sa", client=client)
    for flow in ("prezzi", "prezzi-load", "comunicati-load"):
        queue.enqueue(TaskPayload(run_key="k", flow=flow, tipo=flow), "https://svc")
    assert [parent.rsplit("/", 1)[1] for parent, _ in client.created] == [
        "etl-prezzi",
        "etl-load",
        "etl-load",
    ]
