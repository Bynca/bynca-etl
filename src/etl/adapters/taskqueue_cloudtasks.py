from google.cloud import tasks_v2
from google.protobuf import duration_pb2

from etl.runs.models import TaskPayload


class TaskQueueCloudTasks:
    """Crea un task HTTP con token OIDC sulla coda del flusso (`etl-<flow>`).

    I caricamenti di tutti i flussi usano una coda sola: il database ne riceve uno alla volta.
    """

    def __init__(
        self,
        project: str,
        region: str,
        invoker_sa: str,
        dispatch_deadline_s: int = 1200,
        client: tasks_v2.CloudTasksClient | None = None,
    ) -> None:
        self._client = client or tasks_v2.CloudTasksClient()
        self._project, self._region = project, region
        self._invoker_sa = invoker_sa
        self._deadline = duration_pb2.Duration(seconds=dispatch_deadline_s)

    def enqueue(self, payload: TaskPayload, target_base_url: str | None = None) -> None:
        if not target_base_url:
            raise ValueError("target_base_url obbligatorio per Cloud Tasks")
        url = f"{target_base_url.rstrip('/')}/tasks/{payload.tipo}"
        task = tasks_v2.Task(
            http_request=tasks_v2.HttpRequest(
                http_method=tasks_v2.HttpMethod.POST,
                url=url,
                headers={"Content-Type": "application/json"},
                body=payload.model_dump_json().encode(),
                oidc_token=tasks_v2.OidcToken(
                    service_account_email=self._invoker_sa,
                    audience=target_base_url.rstrip("/"),
                ),
            ),
            dispatch_deadline=self._deadline,
        )
        queue = "etl-load" if payload.flow.endswith("-load") else f"etl-{payload.flow}"
        parent = self._client.queue_path(self._project, self._region, queue)
        self._client.create_task(parent=parent, task=task)
