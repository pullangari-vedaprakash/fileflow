from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable

from models import ProcessingResult
from schemas import Parameters


class BaseProcessor(ABC):
    """
    Common abstraction for file processors.
    """

    @abstractmethod
    async def process(
        self,
        file_bytes: bytes,
        operations: list[str],
        job_id: int,
        options: Parameters,
        progress_callback: Callable[[float], Awaitable[None]] | None = None,
    ) -> list[ProcessingResult]:
        """
        Process the input file bytes for specified operations.
        Returns a list of ProcessingResult objects to be persisted.
        """
