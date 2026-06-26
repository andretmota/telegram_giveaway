import asyncio
import random

# --- Fake DB replicating the real INSERT ... ON CONFLICT DO NOTHING semantics ---
class FakePool:
    def __init__(self):
        self.rows = {}  # user_id -> dict

    async def add(self, uid, username, first):
        new = uid not in self.rows
        if new:
            self.rows[uid] = {"user_id": uid, "username": username, "first_name": first}
        return new

    async def count(self):
        return len(self.rows)

    async def fetch(self):
        return list(self.rows.values())

    async def reset(self):
        self.rows.clear()


JOINED = {"member", "administrator", "creator"}

def is_member(status):
    return status in JOINED


async def main():
    pool = FakePool()

    # 1. membership gate
    assert is_member("member")
    assert is_member("administrator")
    assert not is_member("left")
    assert not is_member("kicked")
    print("PASS membership gate")

    # 2. dedup: same user entering twice
    assert await pool.add(101, "ana", "Ana") is True
    assert await pool.add(101, "ana", "Ana") is False
    assert await pool.count() == 1
    print("PASS dedup (one entry per user)")

    # 3. multiple distinct users
    await pool.add(102, "bob", "Bob")
    await pool.add(103, None, "Carlos")  # no username
    assert await pool.count() == 3
    print("PASS multi-user count")

    # 4. draw: winners are real participants, no dupes, count respected
    rows = await pool.fetch()
    random.seed(42)
    n = min(2, len(rows))
    winners = random.sample(rows, n)
    assert len(winners) == 2
    assert len({w["user_id"] for w in winners}) == 2
    for w in winners:
        assert w in rows
    handle = lambda w: f"@{w['username']}" if w["username"] else w["first_name"]
    print("PASS draw ->", [handle(w) for w in winners])

    # 5. draw with n larger than pool clamps
    n = min(99, len(rows))
    assert n == 3
    print("PASS draw clamp")

    # 6. reset
    await pool.reset()
    assert await pool.count() == 0
    print("PASS reset")

    print("\nALL TESTS PASSED")

asyncio.run(main())
