"""Stale-while-recompute reads for the lease panel's state
path (the workbench prime discipline, applied to the
panel's own hot read).
The panel's state reads shell out to bin/venue-lease,
"""

import threading
import time


class StateReads:
    """A per-key stale-while-recompute cache over an
    injected compute() -> (rc, result, err). Only
    successful builds (a dict result, the core call's own
    """

    def __init__(self, compute, refresh_after_s: float,
                 cold_wait_s: float = 30.0,
                 clock=time.monotonic, persister=None):
        self._compute = compute
        self._refresh_after_s = refresh_after_s
        self._cold_wait_s = cold_wait_s
        self._clock = clock
        self._persister = persister
        self._lock = threading.Lock()
        self._entries: dict = {}
        self._refreshing: set = set()
        self._cold_in_flight: dict = {}
        if persister is not None:
            self._prime(persister)

    def _prime(self, persister) -> None:
        """Seed the cache from the persisted builds (the
        panel-restart path): a persisted build
        is the last successful build the previous process
        """
        try:
            held = persister.load_all()
        except Exception:
            return
        stamp = self._clock() - self._refresh_after_s - 1.0
        for key, (rc, result, err) in held.items():
            if isinstance(result, dict):
                self._entries[key] = (rc, result, err, stamp)

    def read(self, key) -> tuple[int, dict | None, str]:
        """The (rc, result, err) for one state read: the
        cached build when one exists (served at once; a
        background refresh is kicked when the build is
        """
        entry = self._entry(key)
        if entry is not None:
            self._kick(key, entry)
            return entry[0], entry[1], entry[2]
        return self._cold_read(key)

    def _cold_read(self, key) -> tuple[int, dict | None, str]:
        """Join the key's cold compute (starting it when
        this reader is first): serve the build when it
        lands inside the wait; past the wait, answer the
        """
        with self._lock:
            event = self._cold_in_flight.get(key)
            if event is None:
                event = threading.Event()
                self._cold_in_flight[key] = event
                starter = True
            else:
                starter = False
        if starter:
            thread = threading.Thread(
                target=self._cold_compute, args=(key, event),
                name="venue-state-cold", daemon=True)
            thread.start()
        event.wait(self._cold_wait_s)
        entry = self._entry(key)
        if entry is not None:
            return entry[0], entry[1], entry[2]
        return 1, None, "state build has not landed yet " \
            "(cold compute in flight or failed; the " \
            "next read retries or serves its landing)"

    def _cold_compute(self, key, event) -> None:
        """One cold build, off the request path. A dict
        result stores exactly as a refresh landing does;
        a failure caches nothing. The in-flight marker
        """
        try:
            rc, result, err = self._compute(key)
            if isinstance(result, dict):
                self._store(key, rc, result, err)
        except Exception:
            pass
        finally:
            with self._lock:
                self._cold_in_flight.pop(key, None)
            event.set()

    def _entry(self, key):
        with self._lock:
            return self._entries.get(key)

    def _store(self, key, rc, result, err) -> None:
        with self._lock:
            self._entries[key] = (rc, result, err,
                                  self._clock())
        if self._persister is not None:
            # The landing persists behind the cache: a
            # failed persist loses only the restart
            # priming for this build, never the build.
            try:
                self._persister.save(key, rc, result, err)
            except Exception:
                pass

    def _kick(self, key, entry) -> None:
        with self._lock:
            if key in self._refreshing:
                return
            if self._clock() - entry[3] \
                    < self._refresh_after_s:
                return
            self._refreshing.add(key)
        thread = threading.Thread(
            target=self._refresh, args=(key,),
            name="venue-state-refresh", daemon=True)
        thread.start()

    def _refresh(self, key) -> None:
        """One background recompute. Contained: a failed
        or raising compute keeps the last good build and
        never surfaces in a read; the key always leaves
        """
        try:
            rc, result, err = self._compute(key)
            if isinstance(result, dict):
                self._store(key, rc, result, err)
        except Exception:
            pass
        finally:
            with self._lock:
                self._refreshing.discard(key)
