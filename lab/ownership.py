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
import contextlib
import json
import os
import threading
import time

LOCK_WAIT = 10.0     # seconds to wait for the lock before giving up (fail closed)
LOCK_STALE = 30.0    # a lock file this old belongs to a process that died
DEFAULT_TTL = 1800  # 30 minutes without a heartbeat and the lease is stale.


class LeaseHeld(Exception):
    """Another agent owns the repository."""

    def __init__(self, holder):
        self.holder = holder
        super().__init__(f"held by {holder.get('agent')} since {holder.get('acquired')}")


class LeaseBusy(Exception):
    """The lease could not be examined because its lock never freed. Callers
    treat this as "held": never as permission."""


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
    @contextlib.contextmanager
    def _locked(self):
        """Serialise read-check-write. The lock is an O_EXCL file, created and
        removed by whoever holds it, so two acquirers can never both pass the
        check and both write (the race the plain read/replace sequence had)."""
        lock = f"{self.path}.lock"
        deadline = time.time() + LOCK_WAIT
        while True:
            try:
                fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                break
            except (FileExistsError, PermissionError):
                try:
                    if time.time() - os.path.getmtime(lock) > LOCK_STALE:
                        os.remove(lock)
                        continue
                except OSError:
                    continue
                if time.time() > deadline:
                    raise LeaseBusy(f"{lock} stayed locked for {LOCK_WAIT}s")
                time.sleep(0.01)
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                os.remove(lock)

    @staticmethod
    def _owns(record, agent, workdir, session):
        """Same agent, same checkout and not a DIFFERENT session. A record with
        no session is a legacy or just-launched lease and may be adopted; one
        that names a session belongs to that session only, even to the same
        agent -- two Claude sessions are two writers."""
        if record.get("agent") != agent:
            return False
        if workdir is not None and record.get("workdir") != workdir:
            return False
        held = record.get("session")
        return held is None or held == session

    def _write(self, record):
        tmp = f"{self.path}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(record, fh, indent=2, sort_keys=True)
        os.replace(tmp, self.path)

    def acquire(self, agent, workdir, branch=None, session=None, force_stale=True):
        """Take the lease, or raise LeaseHeld.

        Re-acquiring your own live lease is a heartbeat, not an error: an agent
        resuming its own interrupted work must not be locked out by itself.
        """
        with self._locked():
            return self._acquire(agent, workdir, branch, session, force_stale)

    def _acquire(self, agent, workdir, branch, session, force_stale):
        record = self.read()
        if record and not self.is_stale(record):
            if self._owns(record, agent, workdir, session):
                return self._renew(agent, workdir, branch, session)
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
        with self._locked():
            return self._renew(agent, workdir, branch, session)

    def _renew(self, agent, workdir, branch=None, session=None):
        record = self.read() or {}
        if record and not self.is_stale(record) \
                and not self._owns(record, agent, None, session):
            raise LeaseHeld(record)
        record.update({"agent": agent, "workdir": workdir, "heartbeat": self._now()})
        if branch is not None:
            record["branch"] = branch
        if session is not None:
            record["session"] = session
        record.setdefault("acquired", record["heartbeat"])
        self._write(record)
        return record

    def release(self, agent, session=None):
        """Only the holder may release, so a successor cannot drop the lease of
        an agent that is still working -- and a second session of the same agent
        cannot drop the first one's."""
        with self._locked():
            record = self.read()
            if not record:
                return False
            if not self.is_stale(record) and not self._owns(record, agent, None, session):
                raise LeaseHeld(record)
            os.remove(self.path)
            return True

    def handover(self, from_agent, to_agent, workdir, branch=None, session=None,
                 from_session=None):
        """Transfer ownership in one step, recording where it came from.

        Used by the relay so there is never a window in which nobody owns the
        repository and both agents think they may start.
        """
        with self._locked():
            return self._handover(from_agent, to_agent, workdir, branch, session,
                                  from_session)

    def _handover(self, from_agent, to_agent, workdir, branch, session, from_session):
        record = self.read()
        if record and not self.is_stale(record):
            # With no session named the caller is "the departing agent"; naming
            # one makes the transfer session-exact.
            ok = (record.get("agent") == from_agent if from_session is None
                  else self._owns(record, from_agent, None, from_session))
            if not ok:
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
