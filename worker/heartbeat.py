from database import async_session
from delivery import clock
from leases import renew
from models import Worker
from sqlalchemy.dialects.postgresql import insert


async def heartbeat(worker_id, active, offline=False):
    snapshot = dict(active)
    if not offline:
        await renew(tuple(snapshot))
    values = {
        "current_job_id": next(iter(snapshot.values()), None),
        "status": "OFFLINE" if offline else ("BUSY" if snapshot else "IDLE"),
        "last_heartbeat": clock,
    }
    async with async_session.begin() as db:
        await db.execute(
            insert(Worker)
            .values(id=worker_id, **values)
            .on_conflict_do_update(index_elements=[Worker.id], set_=values)
        )
