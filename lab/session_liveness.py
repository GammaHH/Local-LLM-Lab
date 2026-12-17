"""Is a registered agent session still a possible writer? An inert decision.

No subprocess, no filesystem, no clock of its own: the caller passes in what it
observed, and everything unknown counts as live. Single-writer protection is
the default; the only ways out are

* ``released`` -- the session itself wrote a release marker at handover, the
  marker names this exact session, the bridge reports it idle, and its
  transcript has been silent since the release; any later turn voids the marker.
* ``stale`` -- the bridge still lists it, but the process behind it is verified
  gone and its transcript is quiet.

An idle peer on its own is NOT a way out: a Claude Desktop session keeps its
process resident after a turn and resumes the moment a person types, so "idle"
means "waiting for input", not "finished".
"""

QUIET_SECONDS = 300      # transcript silent this long before a release is honoured
SETTLE_SECONDS = 120     # turns up to this long after the marker are the handover's own
MARKER_MAX_AGE = 86400   # an old marker is never trusted


def classify(peer, marker, transcript_mtime, pid_alive, now):
    """-> (state, reason); state is "live", "released" or "stale".

    peer: {"agent", "state" (busy|idle|unknown), "session" or None}
    marker: parsed release marker or None
    transcript_mtime: float or None (None = could not be read)
    pid_alive: True, False or None (None = could not be determined)
    """
    state = peer.get("state")
    session = peer.get("session")
    quiet = transcript_mtime is not None and now - transcript_mtime >= QUIET_SECONDS

    if state == "busy":
        return "live", "running: the bridge reports it busy"
    if not session:
        return "live", "unbound: the peer names no session, so nothing can vouch for it"
    if pid_alive is False and quiet:
        return "stale", "registration only: its process is gone and its transcript is quiet"
    if state != "idle":
        return "live", "unknown: no busy/idle report, which counts as running"
    if not isinstance(marker, dict):
        return "live", "idle_unreleased: idle means waiting for input, not handed over"
    if marker.get("session") != session or marker.get("agent") != peer.get("agent"):
        return "live", "marker_mismatch: the release marker names a different session"
    released_at = marker.get("released_at")
    if not isinstance(released_at, (int, float)) or released_at > now \
            or now - released_at > MARKER_MAX_AGE:
        return "live", "marker_invalid: the release marker is missing a usable time"
    if transcript_mtime is None:
        return "live", "transcript_unreadable: cannot show it stayed silent"
    if transcript_mtime > released_at + SETTLE_SECONDS:
        return "live", "marker_voided: the session took turns after releasing"
    if not quiet:
        return "live", "settling: transcript changed within the last "\
            f"{QUIET_SECONDS}s"
    return "released", "released: marker names this session, bridge idle, transcript silent"
