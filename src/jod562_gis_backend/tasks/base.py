import abc
import logging
from typing import Any

logger = logging.getLogger(__name__)


class BaseTask(abc.ABC):
    """Abstract base class for asynchronous background tasks and workers."""

    name: str = "base_task"

    @abc.abstractmethod
    async def run(self, **kwargs: Any) -> Any:
        """Execute the asynchronous background job."""
        raise NotImplementedError
