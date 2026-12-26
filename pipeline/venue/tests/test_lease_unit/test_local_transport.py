"""Local forwarder transport revival (tunnel transport cure).

The defect class: the runtime proxy's credentials are issued
per shell and die at unpredictable times, so a forwarder can
hold only dead credentials while its process and port stay
up — the old port-shaped ensure read that as healthy forever,
and dispatches reset at the SSH handshake. The specimens pin
the cure's bounds against fakes: the pin restocks from the
caller's own credential under the stocking rule (an empty
value never lands, a CONNECT-refused 407 value never lands,
an established value lands, and an inconclusive verification
lands because an unreachable proxy is not proof of death),
and ensure treats port-up/banner-down as a revival
judgment, not a verdict: refresh first, then the
serialized, state-licensed judgment in transport_revival
— a kill only when the forwarder's own state record shows
failure sustained across the window on every source, and
never from one caller's banner reads — while a target
without forwarder fields keeps the plain port-shaped
behaviour the older specimens pin.
"""

import os
import stat
import threading
from pathlib import Path

from unit_harness import lease, repo  # noqa: F401

CAND = "http://new:new@proxy.invalid"
STALE = "http://old:old@proxy.invalid"


def _fwd_target(pin):
    return {
        "host": "127.0.0.1",
        "port": 2222,
        "user": "agent",
        "start": ["/bin/true"],
        "fwd_pin": str(pin),
        "fwd_dest": ["10.0.0.9", 22],
    }


def _tailnet_target(pin):
    target = _fwd_target(pin)
    target["fwd_dest"] = ["198.51.100.9", 22]
    target["overlay_network"] = "198.51.100.0/24"
    return target


def test_refresh_writes_a_verified_candidate_and_keeps_other_lines(repo, tmp_path, monkeypatch):
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    pin.write_text(f"OTHER=1\nHTTPS_PROXY={STALE}\n")
    monkeypatch.setattr(lv, "_connect_verdict", lambda url, dest: "established" if url == CAND else "refused")
    assert lv.refresh_pin(_fwd_target(pin), env={"HTTPS_PROXY": CAND}) is True
    text = pin.read_text()
    assert f"HTTPS_PROXY={CAND}" in text
    assert "OTHER=1" in text
    assert STALE not in text
    assert stat.S_IMODE(os.stat(pin).st_mode) == 0o600


def test_refresh_never_overwrites_with_an_empty_value(repo, tmp_path, monkeypatch):
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")

    def no_verdict(url, dest):
        raise AssertionError("an empty candidate was verified")

    monkeypatch.setattr(lv, "_connect_verdict", no_verdict)
    assert lv.refresh_pin(_fwd_target(pin), env={"HTTPS_PROXY": ""}) is False
    assert lv.refresh_pin(_fwd_target(pin), env={}) is False
    assert pin.read_text() == f"HTTPS_PROXY={STALE}\n"


def test_refresh_never_overwrites_with_a_refused_candidate(repo, tmp_path, monkeypatch):
    """A 407 is a definite dead credential: never stocked,
    however fresh the shell that carries it."""
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")
    monkeypatch.setattr(lv, "_connect_verdict", lambda url, dest: "refused")
    assert lv.refresh_pin(_fwd_target(pin), env={"HTTPS_PROXY": CAND}) is False
    assert pin.read_text() == f"HTTPS_PROXY={STALE}\n"


def test_refresh_inconclusive_never_displaces_a_credentialed_pin(repo, tmp_path, monkeypatch):
    """An inconclusive verification is not proof of
    death — of either credential. Displacement of a
    credentialed pin requires an established verdict:
    an unproven candidate cannot unseat a credential
    that may still be live once the route answers
    (the outage form, where every verdict
    reads inconclusive while the leg is down)."""
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")
    monkeypatch.setattr(lv, "_connect_verdict", lambda url, dest: "inconclusive")
    assert lv.refresh_pin(_fwd_target(pin), env={"HTTPS_PROXY": CAND}) is False
    assert pin.read_text() == f"HTTPS_PROXY={STALE}\n"


def test_refresh_peer_established_stocks_when_the_target_route_is_closed(repo, tmp_path, monkeypatch):
    """An inconclusive verdict on the target's own route
    prices the route, not the credential: established on
    a peer destination proves the credential and stocks,
    so a rotated pin heals while one leg is closed."""
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")
    peer = ("10.0.0.10", 22)
    monkeypatch.setattr(
        lv, "_connect_verdict",
        lambda url, dest: "established" if dest == peer else "inconclusive")
    assert lv.refresh_pin(_fwd_target(pin), env={"HTTPS_PROXY": CAND}, peer_dests=(peer,)) is True
    assert pin.read_text() == f"HTTPS_PROXY={CAND}\n"


def test_refresh_peer_refused_refuses_when_the_target_route_is_closed(repo, tmp_path, monkeypatch):
    """A 407 on any peer is the definite death: the
    candidate never stocks, whatever the target's own
    closed route could not say."""
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")
    peer = ("10.0.0.10", 22)
    monkeypatch.setattr(
        lv, "_connect_verdict",
        lambda url, dest: "refused" if dest == peer else "inconclusive")
    assert lv.refresh_pin(_fwd_target(pin), env={"HTTPS_PROXY": CAND}, peer_dests=(peer,)) is False
    assert pin.read_text() == f"HTTPS_PROXY={STALE}\n"


def test_refresh_all_peers_inconclusive_keeps_the_standing_rule(repo, tmp_path, monkeypatch):
    """Peers that cannot judge either way change nothing:
    an unproven candidate still cannot displace a
    credentialed pin."""
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")
    monkeypatch.setattr(lv, "_connect_verdict", lambda url, dest: "inconclusive")
    assert lv.refresh_pin(
        _fwd_target(pin), env={"HTTPS_PROXY": CAND},
        peer_dests=(("10.0.0.10", 22), ("10.0.0.11", 22))) is False
    assert pin.read_text() == f"HTTPS_PROXY={STALE}\n"


def test_refresh_inconclusive_stocks_over_a_credentialless_pin(repo, tmp_path, monkeypatch):
    """The poisoned pin's recovery path: where the
    standing pin carries no credential, an inconclusive
    credentialed candidate still stocks — nothing
    credentialed stands to lose."""
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    pin.write_text("HTTPS_PROXY=http://proxy.invalid:3130\n")
    monkeypatch.setattr(lv, "_connect_verdict", lambda url, dest: "inconclusive")
    assert lv.refresh_pin(_fwd_target(pin), env={"HTTPS_PROXY": CAND}) is True
    assert pin.read_text() == f"HTTPS_PROXY={CAND}\n"


def test_refresh_refuses_a_credentialless_candidate_outright(repo, tmp_path, monkeypatch):
    """A candidate with no userinfo is not a credential:
    refused before any verdict is consulted, and the
    credentialed pin's bytes stand untouched — the
    specimen, where a credential-less shell's
    refresh stocked a 43-byte bare proxy URL over a
    credentialed pin mid-outage."""
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")

    def no_verdict(url, dest):
        raise AssertionError("a credential-less candidate was verified")

    monkeypatch.setattr(lv, "_connect_verdict", no_verdict)
    assert lv.refresh_pin(_fwd_target(pin), env={"HTTPS_PROXY": "http://proxy.invalid:3130"}) is False
    assert pin.read_text() == f"HTTPS_PROXY={STALE}\n"


def test_refresh_transforms_a_tailnet_candidate_to_the_route_port(repo, tmp_path, monkeypatch):
    """A tailnet target offered the caller's verbatim
    general-egress value stocks the tailnet route port: the
    credential is the caller's, the port is the route's, and
    the verdict judges the transformed value."""
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")
    offered = "http://new:new@proxy.invalid:3128"
    routed = "http://new:new@proxy.invalid:3130"
    seen = []
    monkeypatch.setattr(lv, "_connect_verdict", lambda url, dest: seen.append(url) or "established")
    assert lv.refresh_pin(_tailnet_target(pin), env={"HTTPS_PROXY": offered}) is True
    assert seen == [routed]
    assert pin.read_text() == f"HTTPS_PROXY={routed}\n"


def test_refresh_stocks_a_public_route_candidate_verbatim(repo, tmp_path, monkeypatch):
    """A non-tailnet destination has no route transform: the
    caller's value, port included, stocks as offered."""
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")
    offered = "http://new:new@proxy.invalid:3128"
    monkeypatch.setattr(lv, "_connect_verdict", lambda url, dest: "established")
    assert lv.refresh_pin(_fwd_target(pin), env={"HTTPS_PROXY": offered}) is True
    assert pin.read_text() == f"HTTPS_PROXY={offered}\n"


def test_refresh_noops_when_the_pin_already_holds_the_candidate(repo, tmp_path, monkeypatch):
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={CAND}\n")

    def no_verdict(url, dest):
        raise AssertionError("a stocked pin was re-verified")

    monkeypatch.setattr(lv, "_connect_verdict", no_verdict)
    assert lv.refresh_pin(_fwd_target(pin), env={"HTTPS_PROXY": CAND}) is True


class _FakeSock:
    def __init__(self, chunks):
        self._chunks = list(chunks)
        self.sent = b""
        self.closed = False

    def sendall(self, data):
        self.sent += data

    def recv(self, _n):
        return self._chunks.pop(0) if self._chunks else b""

    def close(self):
        self.closed = True


def _script_proxy(monkeypatch, lv, chunks):
    monkeypatch.setattr(lv.socket, "create_connection", lambda addr, timeout=0: _FakeSock(chunks))


def test_connect_verdict_classifies_the_proxy_answers(repo, monkeypatch):
    lv = lease.local_venue
    dest = ("10.0.0.9", 22)
    _script_proxy(monkeypatch, lv, [b"HTTP/1.1 200 OK\r\n\r\n"])
    assert lv._connect_verdict(CAND, dest) == "established"
    assert lv._connect_verifies(CAND, dest) is True
    _script_proxy(monkeypatch, lv, [b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n"])
    assert lv._connect_verdict(CAND, dest) == "refused"
    assert lv._connect_verifies(CAND, dest) is False
    _script_proxy(monkeypatch, lv, [b"HTTP/1.1 502 Bad Gateway\r\n\r\n"])
    assert lv._connect_verdict(CAND, dest) == "inconclusive"
    _script_proxy(monkeypatch, lv, [])
    assert lv._connect_verdict(CAND, dest) == "inconclusive"


def test_connect_verdict_network_error_and_credentialless_are_inconclusive(repo, monkeypatch):
    lv = lease.local_venue
    dest = ("10.0.0.9", 22)

    def dead(addr, timeout=0):
        raise OSError("proxy unreachable")

    monkeypatch.setattr(lv.socket, "create_connection", dead)
    assert lv._connect_verdict(CAND, dest) == "inconclusive"

    def no_dial(addr, timeout=0):
        raise AssertionError("a credentialless value was dialed")

    monkeypatch.setattr(lv.socket, "create_connection", no_dial)
    assert lv._connect_verdict("http://proxy.invalid", dest) == "inconclusive"
    assert lv._connect_verdict("", dest) == "inconclusive"


def test_refresh_is_inert_without_forwarder_fields(repo, tmp_path):
    lv = lease.local_venue
    target = {"host": "127.0.0.1", "port": 2222, "user": "agent"}
    assert lv.refresh_pin(target, env={"HTTPS_PROXY": CAND}) is False


def test_listen_inodes_picks_only_the_listen_entry_on_the_port(repo):
    lv = lease.local_venue
    text = (
        "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
        "   0: 0100007F:08AE 00000000:0000 0A 00000000:00000000 00:00000000 00000000  1000   0 424242 1 0000000000000000 100 0 0 10 0\n"
        "   1: 0100007F:08AE 00000000:0000 01 00000000:00000000 00:00000000 00000000  1000   0 515151 1 0000000000000000 100 0 0 10 0\n"
        "   2: 0100007F:1F90 00000000:0000 0A 00000000:00000000 00:00000000 00000000  1000   0 636363 1 0000000000000000 100 0 0 10 0\n"
    )
    assert lv._listen_inodes(2222, text) == {"424242"}


def test_kill_forwarders_terms_only_the_marked_listener(repo, monkeypatch):
    lv = lease.local_venue
    target = {"host": "127.0.0.1", "port": 2222, "user": "agent"}
    killed = []
    monkeypatch.setattr(lv.transport_revival, "_listener_pid", lambda t: 777)
    monkeypatch.setattr(lv.os, "kill", lambda pid, sig: killed.append(pid))
    monkeypatch.setattr(lv.transport_revival, "_proc_cmdline", lambda pid: b"python3 local_compute_fwd.py 10.0.0.9 22")
    assert lv._kill_forwarders(target) == 1
    assert killed == [777]
    # A listener that is not the forwarder is never killed.
    monkeypatch.setattr(lv.transport_revival, "_proc_cmdline", lambda pid: b"sshd: listener")
    assert lv._kill_forwarders(target) == 0
    # No listener at all: nothing to kill.
    monkeypatch.setattr(lv.transport_revival, "_listener_pid", lambda t: None)
    monkeypatch.setattr(lv.transport_revival, "_proc_cmdline", lambda pid: b"python3 local_compute_fwd.py 10.0.0.9 22")
    assert lv._kill_forwarders(target) == 0
    assert killed == [777]


def _write_state(pin, *, started_age_s, failing_age_s, last_outcome, sources):
    import json
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    state = {
        "started_at": (now - timedelta(seconds=started_age_s)).isoformat(),
        "failing_since": (
            (now - timedelta(seconds=failing_age_s)).isoformat()
            if failing_age_s is not None else None),
        "last_outcome": last_outcome,
        "sources": {
            name: {"last_outcome": outcome, "attempts": attempts,
                   "failures": attempts if outcome not in (None, "established") else 0,
                   "last_at": now.isoformat()}
            for name, (outcome, attempts) in sources.items()
        },
    }
    Path(str(pin) + ".state.json").write_text(json.dumps(state))


def _licensed_state(pin):
    _write_state(
        pin, started_age_s=3600, failing_age_s=3600,
        last_outcome="connect-error",
        sources={"last_good": ("connect-error", 40),
                 "launch": ("proxy-407", 3),
                 "pin_file": ("proxy-407", 12)})


def test_ensure_revives_a_stale_forwarder(repo, tmp_path, monkeypatch):
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    target = _fwd_target(pin)
    _licensed_state(pin)
    monkeypatch.setattr(lv, "refresh_pin", lambda t, env=None: True)
    monkeypatch.setattr(lv, "_port_answers", lambda t: True)
    banners = iter([False, False, False, True])
    monkeypatch.setattr(lv, "_tunnel_banner_ok", lambda t: next(banners))
    killed, launched = [], []
    monkeypatch.setattr(lv, "_kill_forwarders", lambda t: killed.append(t) or 1)
    monkeypatch.setattr(lv, "_launch_start", lambda t: launched.append(t) or True)
    assert lv.ensure_transport(target) is True
    assert killed == [target]
    assert launched == [target]


def test_ensure_storm_over_a_slow_tunnel_kills_nothing(repo, tmp_path, monkeypatch):
    """The revival-storm specimen: the state record shows a
    recent established outcome (the tunnel is slow, not
    dead), every caller's banner read fails — and no
    caller kills or relaunches anything."""
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    target = _fwd_target(pin)
    _write_state(
        pin, started_age_s=3600, failing_age_s=None,
        last_outcome="established",
        sources={"last_good": ("established", 90),
                 "launch": (None, 0),
                 "pin_file": ("proxy-407", 4)})
    monkeypatch.setattr(lv, "refresh_pin", lambda t, env=None: True)
    monkeypatch.setattr(lv, "_port_answers", lambda t: True)
    monkeypatch.setattr(lv, "_tunnel_banner_ok", lambda t: False)
    killed, launched = [], []
    monkeypatch.setattr(lv, "_kill_forwarders", lambda t: killed.append(t) or 1)
    monkeypatch.setattr(lv, "_launch_start", lambda t: launched.append(t) or True)
    results = []
    threads = [threading.Thread(target=lambda: results.append(lv.ensure_transport(target)))
               for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == [False] * 6
    assert killed == []
    assert launched == []


def test_ensure_young_failure_window_heals_without_relaunch(repo, tmp_path, monkeypatch):
    """Every source failing but the failure younger than
    the revival window: the restock this ensure just made
    gets its window to take effect — no kill, no relaunch,
    the verdict is the banner as it stands."""
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    target = _fwd_target(pin)
    _write_state(
        pin, started_age_s=3600, failing_age_s=10,
        last_outcome="connect-error",
        sources={"last_good": ("connect-error", 40),
                 "launch": ("proxy-407", 3),
                 "pin_file": ("proxy-407", 12)})
    monkeypatch.setattr(lv, "refresh_pin", lambda t, env=None: True)
    monkeypatch.setattr(lv, "_port_answers", lambda t: True)
    monkeypatch.setattr(lv, "_tunnel_banner_ok", lambda t: False)

    def no_kill(t):
        raise AssertionError("an unlicensed forwarder was killed")

    def no_launch(t):
        raise AssertionError("an unlicensed forwarder was relaunched")

    monkeypatch.setattr(lv, "_kill_forwarders", no_kill)
    monkeypatch.setattr(lv, "_launch_start", no_launch)
    assert lv.ensure_transport(target) is False


def test_ensure_dead_across_the_window_revives_exactly_once(repo, tmp_path, monkeypatch):
    """Dead on every source across the whole window, under
    concurrent callers: exactly one kill and one relaunch,
    serialized by the revival lock — the waiters take the
    healed outcome."""
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    target = _fwd_target(pin)
    _licensed_state(pin)
    healed = {"up": False}
    monkeypatch.setattr(lv, "refresh_pin", lambda t, env=None: True)
    monkeypatch.setattr(lv, "_port_answers", lambda t: True)
    monkeypatch.setattr(lv, "_tunnel_banner_ok", lambda t: healed["up"])
    killed, launched = [], []

    def launch(t):
        launched.append(t)
        healed["up"] = True
        return True

    monkeypatch.setattr(lv, "_kill_forwarders", lambda t: killed.append(t) or 1)
    monkeypatch.setattr(lv, "_launch_start", launch)
    results = []
    threads = [threading.Thread(target=lambda: results.append(lv.ensure_transport(target)))
               for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == [True] * 6
    assert len(killed) == 1
    assert len(launched) == 1


def test_ensure_leaves_a_healthy_forwarder_alone(repo, tmp_path, monkeypatch):
    lv = lease.local_venue
    target = _fwd_target(tmp_path / "pin.env")
    monkeypatch.setattr(lv, "refresh_pin", lambda t, env=None: True)
    monkeypatch.setattr(lv, "_port_answers", lambda t: True)
    monkeypatch.setattr(lv, "_tunnel_banner_ok", lambda t: True)

    def no_kill(t):
        raise AssertionError("a healthy forwarder was killed")

    def no_launch(t):
        raise AssertionError("a healthy forwarder was relaunched")

    monkeypatch.setattr(lv, "_kill_forwarders", no_kill)
    monkeypatch.setattr(lv, "_launch_start", no_launch)
    assert lv.ensure_transport(target) is True


def test_ssh_args_bounds_split_by_what_the_read_carries():
    """The shared argv's default connect bound stays the
    short one; a verdict read names the wide bound and the
    argv carries exactly it."""
    lv = lease.local_venue
    target = {"port": 2222, "identity_file": "/k",
              "user": "agent", "host": "127.0.0.1"}
    default = lv.ssh_args(Path("/repo"), target)
    assert f"ConnectTimeout={lv.CONNECT_TIMEOUT_S}" in default
    verdict = lv.ssh_args(
        Path("/repo"), target,
        connect_timeout=lv.VERDICT_CONNECT_TIMEOUT_S)
    assert f"ConnectTimeout={lv.VERDICT_CONNECT_TIMEOUT_S}" in verdict
    assert f"ConnectTimeout={lv.CONNECT_TIMEOUT_S}" not in verdict


def test_ssh_probe_rides_the_verdict_bound(monkeypatch):
    """The probe's False is believed as the venue's state,
    so the probe itself rides the verdict bound with a
    total budget past it — never the short bound that
    reads a slow banner as a dead venue."""
    lv = lease.local_venue
    seen = {}

    class _Proc:
        returncode = 0

    def fake_run(args, **kwargs):
        seen["args"] = args
        seen["timeout"] = kwargs.get("timeout")
        return _Proc()

    monkeypatch.setattr(lv.subprocess, "run", fake_run)
    target = {"port": 2222, "identity_file": "/k",
              "user": "agent", "host": "127.0.0.1"}
    assert lv._ssh_probe(Path("/repo"), target) is True
    assert f"ConnectTimeout={lv.VERDICT_CONNECT_TIMEOUT_S}" in seen["args"]
    assert seen["timeout"] > lv.VERDICT_CONNECT_TIMEOUT_S


CAND_PORTED = "http://new:new@proxy.invalid:3128"


def _route_pricing():
    import importlib

    return importlib.import_module("lease.lifecycle.route_pricing")


def test_refresh_public_control_established_stocks_when_the_tailnet_leg_is_closed(repo, tmp_path, monkeypatch):
    """Every tailnet verdict inconclusive — the leg itself
    down, peers included — the public control judges the
    credential on the general route: established there
    proves the credential and stocks it, so a pin rotated
    mid-outage heals before the leg returns."""
    lv = lease.local_venue
    rp = _route_pricing()
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")

    def fake(url, dest, port=None):
        if dest == rp.PUBLIC_CONTROL_DEST and port == 3128:
            return "established"
        return "inconclusive"

    monkeypatch.setattr(lv, "_connect_verdict", fake)
    assert lv.refresh_pin(_fwd_target(pin), env={"HTTPS_PROXY": CAND_PORTED}) is True
    assert pin.read_text() == f"HTTPS_PROXY={CAND_PORTED}\n"


def test_refresh_public_control_refused_refuses(repo, tmp_path, monkeypatch):
    """A 407 on the general route is the definite death,
    as on any route: the candidate never stocks."""
    lv = lease.local_venue
    rp = _route_pricing()
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")

    def fake(url, dest, port=None):
        if dest == rp.PUBLIC_CONTROL_DEST:
            return "refused"
        return "inconclusive"

    monkeypatch.setattr(lv, "_connect_verdict", fake)
    assert lv.refresh_pin(_fwd_target(pin), env={"HTTPS_PROXY": CAND_PORTED}) is False
    assert pin.read_text() == f"HTTPS_PROXY={STALE}\n"


def test_refresh_public_control_inconclusive_keeps_the_standing_rule(repo, tmp_path, monkeypatch):
    """A public control that cannot judge changes nothing:
    an unproven candidate still cannot displace a
    credentialed pin."""
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")
    monkeypatch.setattr(lv, "_connect_verdict", lambda url, dest, port=None: "inconclusive")
    assert lv.refresh_pin(_fwd_target(pin), env={"HTTPS_PROXY": CAND_PORTED}) is False
    assert pin.read_text() == f"HTTPS_PROXY={STALE}\n"


def _classify_setup(tmp_path, monkeypatch, verdicts, public="inconclusive", banner=False):
    lv = lease.local_venue
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")
    monkeypatch.setattr(lv, "_tunnel_banner_ok", lambda target: banner)
    monkeypatch.setattr(
        lv, "_connect_verdict",
        lambda url, dest, port=None: verdicts.get(dest, "inconclusive"))
    rp = _route_pricing()
    monkeypatch.setattr(rp, "public_control_verdict", lambda candidate: public)
    return rp, _fwd_target(pin)


def test_classify_banner_ok_is_ok(repo, tmp_path, monkeypatch):
    rp, target = _classify_setup(tmp_path, monkeypatch, {}, banner=True)
    assert rp.classify_route(target, env={}) == "ok"


def test_classify_refused_on_the_destination_is_credential_refused(repo, tmp_path, monkeypatch):
    rp, target = _classify_setup(tmp_path, monkeypatch, {("10.0.0.9", 22): "refused"})
    assert rp.classify_route(target, env={}) == "credential-refused"


def test_classify_established_connect_with_a_dark_banner_is_destination_closed(repo, tmp_path, monkeypatch):
    rp, target = _classify_setup(tmp_path, monkeypatch, {("10.0.0.9", 22): "established"})
    assert rp.classify_route(target, env={}) == "destination-closed"


def test_classify_peer_established_is_destination_closed(repo, tmp_path, monkeypatch):
    peer = ("10.0.0.10", 22)
    rp, target = _classify_setup(tmp_path, monkeypatch, {peer: "established"})
    assert rp.classify_route(target, peer_dests=(peer,), env={}) == "destination-closed"


def test_classify_all_tailnet_closed_with_the_general_route_up_is_the_proxy_leg(repo, tmp_path, monkeypatch):
    rp, target = _classify_setup(tmp_path, monkeypatch, {}, public="established")
    assert rp.classify_route(target, env={}) == "proxy-tailnet-leg"


def test_classify_nothing_priced_is_unknown(repo, tmp_path, monkeypatch):
    rp, target = _classify_setup(tmp_path, monkeypatch, {})
    assert rp.classify_route(target, env={}) == "unknown"


def test_classify_a_target_without_a_forwarder_destination_is_unknown(repo, tmp_path, monkeypatch):
    rp, _ = _classify_setup(tmp_path, monkeypatch, {})
    assert rp.classify_route({"host": "127.0.0.1", "port": 2222}, env={}) == "unknown"


STALE_TAILNET = "http://old:old@proxy.invalid:3130"


def test_public_control_prices_the_general_port_for_a_tailnet_form_candidate(repo, monkeypatch):
    """The pin stores only the tailnet-rewritten form; a
    caller holding just that form (the scheduler's shells
    carry no offered value) still prices the credential:
    the tailnet form is re-priced on the general port."""
    lv = lease.local_venue
    rp = _route_pricing()

    def fake(url, dest, port=None):
        if dest == rp.PUBLIC_CONTROL_DEST and port == rp._PROXY_GENERAL_PORT:
            return "established"
        return "inconclusive"

    monkeypatch.setattr(lv, "_connect_verdict", fake)
    assert rp.public_control_verdict(STALE_TAILNET) == "established"


def test_public_control_a_general_route_refusal_is_the_definite_death(repo, monkeypatch):
    lv = lease.local_venue
    rp = _route_pricing()

    def fake(url, dest, port=None):
        if dest == rp.PUBLIC_CONTROL_DEST and port == rp._PROXY_GENERAL_PORT:
            return "refused"
        return "inconclusive"

    monkeypatch.setattr(lv, "_connect_verdict", fake)
    assert rp.public_control_verdict(STALE_TAILNET) == "refused"


# --- the funnel leg ---------------------------------------------------
# The second route's pricing: the endpoint comes from the
# target's funnel pin (instance state), the credentials
# are priced in their general form, and the verdicts are
# the leg's own — an unconfigured target is a
# configuration fact, never a fault.


def _funnel_target(tmp_path, pin, funnel_text="FUNNEL_HOST=funnel.invalid\nFUNNEL_PORT=10000\n"):
    fpin = tmp_path / "funnel.env"
    fpin.write_text(funnel_text)
    target = _fwd_target(pin)
    target["funnel_pin"] = str(fpin)
    return target


def test_funnel_endpoint_parses_the_pin(repo, tmp_path):
    rp = _route_pricing()
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")
    target = _funnel_target(tmp_path, pin)
    assert rp.funnel_endpoint(target) == ("funnel.invalid", 10000)


def test_funnel_verdict_unconfigured_without_a_funnel_pin(repo, tmp_path):
    rp = _route_pricing()
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")
    assert rp.funnel_verdict(_fwd_target(pin), env={}) == "unconfigured"


def test_funnel_verdict_unconfigured_when_the_pin_names_no_endpoint(repo, tmp_path):
    rp = _route_pricing()
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")
    target = _funnel_target(tmp_path, pin, funnel_text="FUNNEL_HOST=\n")
    assert rp.funnel_verdict(target, env={}) == "unconfigured"


def test_funnel_verdict_established_prices_the_offered_credential(repo, tmp_path, monkeypatch):
    rp = _route_pricing()
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")
    seen = []

    def fake(candidate, endpoint):
        seen.append(candidate)
        return "established"

    monkeypatch.setattr(rp, "_funnel_once", fake)
    target = _funnel_target(tmp_path, pin)
    assert rp.funnel_verdict(target, env={"HTTPS_PROXY": CAND_PORTED}) == "established"
    assert seen[0] == CAND_PORTED


def test_funnel_verdict_prices_the_pin_in_its_general_form(repo, tmp_path, monkeypatch):
    """The pin stores the tailnet-rewritten form (port
    3130), which silently closes public destinations: a
    caller with no offered credential (the scheduler's
    shells) still prices the funnel leg, on the general
    port's rewrite of the pin's value."""
    rp = _route_pricing()
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE_TAILNET}\n")
    seen = []

    def fake(candidate, endpoint):
        seen.append(candidate)
        return "established"

    monkeypatch.setattr(rp, "_funnel_once", fake)
    target = _funnel_target(tmp_path, pin)
    assert rp.funnel_verdict(target, env={}) == "established"
    assert seen and all(":3128" in c for c in seen)


def test_funnel_verdict_refused_only_when_every_candidate_is_refused(repo, tmp_path, monkeypatch):
    rp = _route_pricing()
    pin = tmp_path / "pin.env"
    pin.write_text(f"HTTPS_PROXY={STALE}\n")
    target = _funnel_target(tmp_path, pin)
    monkeypatch.setattr(rp, "_funnel_once", lambda candidate, endpoint: "refused")
    assert rp.funnel_verdict(target, env={"HTTPS_PROXY": CAND_PORTED}) == "refused"
    monkeypatch.setattr(rp, "_funnel_once", lambda candidate, endpoint: "inconclusive")
    assert rp.funnel_verdict(target, env={"HTTPS_PROXY": CAND_PORTED}) == "inconclusive"
