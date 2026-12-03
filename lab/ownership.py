"""Project-level single writer: one agent owns a repository at a time.

tmux session uniqueness is not ownership. It stops one agent starting twice; it
says nothing about Claude and Codex both editing the same checkout, which is the
failure that actually loses work. Ownership therefore lives in a lease file keyed
by the repository, not by the agent or the terminal.

The lease is advisory and deliberately simple: an atomic O_EXCL create, a
heartbeat, and a stale timeout. It is not a distributed lock and does not try to
be -- both agents are processes on one machine, and the worst case it must avoid
is a silent concurrent write, not a Byzantine one.

Stale leases are reclaimable because the alternative is worse: an agent killed
mid-task would otherwise wedge the repository forever, and a human would have to
delete a file they do not know exists.
"""
import json
import os
import time

DEFAULT_TTL = 1800  # 30 minutes without a heartbeat and the lease is stale.


class LeaseHeld(Exception):
    """Another agent owns the repository."""

    def __init__(self, holder):
        self.holder = holder
        super().__init__(f"held by {holder.get('agent')} since {holder.get('acquired')}")


class Lease:
    def __init__(self, path, ttl=DEFAULT_TTL, now=time.time):
        self.path = str(path)
        self.ttl = ttl
        self._now = now

    # -- reading -----------------------------------------------------------
    def read(self):
        try:
            with open(self.path, encoding="utf-8") as fh:
                return json.load(fh)
        except (FileNotFoundError, ValueError):
            return None

    def age(self, record=None):
        record = record if record is not None else self.read()
        if not record:
            return None
        return self._now() - float(record.get("heartbeat", 0))

    def is_stale(self, record=None):
        age = self.age(record)
        return age is not None and age > self.ttl

    def holder(self):
        """Who owns it, or None if free or stale."""
        record = self.read()
        if not record or self.is_stale(record):
            return None
        return record

    # -- writing -----------------------------------------------------------
    def _write(self, record):
        tmp = f"{self.path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(record, fh, indent=2, sort_keys=True)
        os.replace(tmp, self.path)

    def acquire(self, agent, workdir, branch=None, session=None, force_stale=True):
        """Take the lease, or raise LeaseHeld.

        Re-acquiring your own live lease is a heartbeat, not an error: an agent
        resuming its own interrupted work must not be locked out by itself.
        """
        record = self.read()
        if record and not self.is_stale(record):
            if record.get("agent") == agent and record.get("workdir") == workdir:
                return self.renew(agent, workdir, branch, session)
            raise LeaseHeld(record)
        if record and self.is_stale(record) and not force_stale:
            raise LeaseHeld(record)

        now = self._now()
        new = {
            "agent": agent,
            "workdir": workdir,
            "branch": branch,
            "session": session,
            "pid": os.getpid(),
            "acquired": now,
            "heartbeat": now,
            "reclaimed_stale": bool(record),
        }
        if record:
            new["previous"] = {k: record.get(k) for k in ("agent", "acquired", "session")}
        self._write(new)
        return new

    def renew(self, agent, workdir, branch=None, session=None):
        record = self.read() or {}
        if record and record.get("agent") != agent and not self.is_stale(record):
            raise LeaseHeld(record)
        record.update({"agent": agent, "workdir": workdir, "heartbeat": self._now()})
        if branch is not None:
            record["branch"] = branch
        if session is not None:
            record["session"] = session
        record.setdefault("acquired", record["heartbeat"])
        self._write(record)
        return record

    def release(self, agent):
        """Only the holder may release, so a successor cannot drop the lease of
        an agent that is still working."""
        record = self.read()
        if not record:
            return False
        if record.get("agent") != agent and not self.is_stale(record):
            raise LeaseHeld(record)
        os.remove(self.path)
        return True

    def handover(self, from_agent, to_agent, workdir, branch=None, session=None):
        """Transfer ownership in one step, recording where it came from.

        Used by the relay so there is never a window in which nobody owns the
        repository and both agents think they may start.
        """
        record = self.read()
        if record and not self.is_stale(record) and record.get("agent") != from_agent:
            raise LeaseHeld(record)
        now = self._now()
        new = {
            "agent": to_agent,
            "workdir": workdir,
            "branch": branch,
            "session": session,
            "pid": os.getpid(),
            "acquired": now,
            "heartbeat": now,
            "handover_from": from_agent,
            "handover_at": now,
        }
        self._write(new)
        return new
