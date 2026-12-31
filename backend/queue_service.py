from datetime import UTC, datetime

from config import get_settings

settings = get_settings()

# Priority Weights
PRIORITY_WEIGHTS = {
    "HIGH": 100.0,
    "NORMAL": 50.0,
    "LOW": 20.0,
}

# Aging rate: 1.0 point bonus per second waited
# A LOW job (20) waiting 30 seconds reaches 50 (competing with a fresh NORMAL job)
# A LOW job (20) waiting 80 seconds reaches 100 (competing with a fresh HIGH job)
# A LOW job (20) waiting >80 seconds outranks any newly arriving HIGH job, preventing starvation
AGING_RATE_PER_SECOND = settings.aging_rate

QUEUE_KEY = settings.namespace + ":ready"
DELAY_KEY = settings.namespace + ":delayed"
CHANNEL = settings.namespace + ":job_updates"


def member(job_id):
    # ZPOPMAX breaks ties in descending byte order. Earlier serial IDs win.
    return f"{9999999999 - job_id:010d}"


def job_number(value):
    number = 9999999999 - int(value)
    if not 0 < number <= 2147483647 or member(number) != value:
        raise ValueError("Unknown queue member")
    return number


def get_priority_weight(priority: str) -> float:
    return PRIORITY_WEIGHTS.get(priority.upper(), 50.0)


def calculate_ranking_score(priority: str, created_at: datetime) -> float:
    """
    Calculate the static Redis Sorted Set score that preserves dynamic priority aging.

    Mathematical proof:
    effective_score(t) = priority_weight + AGING_RATE * (t - created_at)
                       = [priority_weight - AGING_RATE * created_at] + AGING_RATE * t
    Since (AGING_RATE * t) is identical for all jobs at any evaluation time t,
    ranking_score = priority_weight - AGING_RATE * created_at_timestamp.

    Jobs are popped in descending order (ZPOPMAX).
    """
    weight = get_priority_weight(priority)
    ts = (
        created_at if created_at.tzinfo else created_at.replace(tzinfo=UTC)
    ).timestamp()
    return weight - (AGING_RATE_PER_SECOND * ts)


def calculate_effective_score(
    priority: str, created_at: datetime, current_time: datetime | None = None
) -> float:
    """
    Calculate the actual human-readable effective score at current_time.
    Useful for observability, debugging, and UI inspection.
    """
    now = current_time or datetime.now(UTC).replace(tzinfo=None)
    wait_seconds = max(0.0, (now - created_at).total_seconds())
    weight = get_priority_weight(priority)
    return weight + (AGING_RATE_PER_SECOND * wait_seconds)


async def enqueue_job(client, job_id, priority, created_at):
    score = calculate_ranking_score(priority, created_at)
    await client.zadd(QUEUE_KEY, {member(job_id): score})
    return score


async def dequeue_job(client):
    items = await client.zpopmax(QUEUE_KEY)
    if items:
        raw, score = items[0]
        try:
            return job_number(raw), score
        except ValueError:
            return None
    return None
