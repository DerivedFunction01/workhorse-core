"""Local forwarder credential agility (tunnel transport cure).
The defect class: the runtime proxy issues a fresh credential
per shell and issued credentials die at unpredictable times, so
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FWD = ROOT / "adapters" / "local" / "local_compute_fwd.py"

URL_A = "http://a:a@proxy.invalid"
URL_B = "http://b:b@proxy.invalid"
URL_C = "http://c:c@proxy.invalid"

OK = b"HTTP/1.1 200 OK\r\n\r\n"
REFUSED = b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n"


class FakeSocket:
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


def load_fwd(monkeypatch, tmp_path, launch_url, pin_url=None, funnel=None, target="10.0.0.9", address=None):
    pin = tmp_path / "pin.env"
    if pin_url is not None:
        pin.write_text(f"HTTPS_PROXY={pin_url}\n")
    argv = ["local_compute_fwd.py", target, "22", str(pin)]
    if funnel is not None:
        fpin = tmp_path / "funnel.env"
        fpin.write_text(funnel)
        argv += ["2222", str(fpin)]
    if address is not None:
        argv += ["2222", "", address]
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setenv("HTTPS_PROXY", launch_url)
    spec = importlib.util.spec_from_file_location("local_compute_fwd_under_test", FWD)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, pin


def script_proxy(monkeypatch, mod, sockets):
    queue = list(sockets)
    monkeypatch.setattr(mod.socket, "create_connection", lambda addr, timeout=0: queue.pop(0))


def test_leftover_bytes_past_connect_headers_reach_the_caller(monkeypatch, tmp_path):
    mod, _pin = load_fwd(monkeypatch, tmp_path, URL_A)
    script_proxy(monkeypatch, mod, [FakeSocket([OK + b"SSH-2.0-banner"])])
    sock, leftover = mod._try_connect(URL_A)
    assert leftover == b"SSH-2.0-banner"
    assert not sock.closed


def test_refused_credential_falls_through_to_the_pin(monkeypatch, tmp_path):
    mod, _pin = load_fwd(monkeypatch, tmp_path, URL_A, pin_url=URL_B)
    refused, good = FakeSocket([REFUSED]), FakeSocket([OK])
    script_proxy(monkeypatch, mod, [refused, good])
    sock, leftover = mod.connect_remote()
    assert sock is good
    assert refused.closed
    assert mod._last_good[0] == URL_B


def test_refreshed_pin_is_reread_without_reload(monkeypatch, tmp_path):
    mod, pin = load_fwd(monkeypatch, tmp_path, URL_A, pin_url=URL_B)
    script_proxy(monkeypatch, mod, [FakeSocket([REFUSED]), FakeSocket([REFUSED])])
    assert mod.connect_remote() is None
    pin.write_text(f"HTTPS_PROXY={URL_C}\n")
    good = FakeSocket([OK])
    script_proxy(monkeypatch, mod, [FakeSocket([REFUSED]), good])
    sock, _leftover = mod.connect_remote()
    assert sock is good
    assert mod._last_good[0] == URL_C


def test_all_candidates_dead_returns_none(monkeypatch, tmp_path):
    mod, _pin = load_fwd(monkeypatch, tmp_path, URL_A, pin_url=URL_B)
    script_proxy(monkeypatch, mod, [FakeSocket([REFUSED]), FakeSocket([REFUSED])])
    assert mod.connect_remote() is None


def test_pin_path_argv_wins_over_env(monkeypatch, tmp_path):
    other = tmp_path / "other.env"
    other.write_text(f"HTTPS_PROXY={URL_C}\n")
    monkeypatch.setenv("LOCAL_FWD_PIN", str(other))
    mod, pin = load_fwd(monkeypatch, tmp_path, URL_A, pin_url=URL_B)
    assert mod.PIN == pin
    assert mod._pin_url() == URL_B


def test_name_leg_failure_walks_to_the_address_leg(monkeypatch, tmp_path):
    mod, _pin = load_fwd(monkeypatch, tmp_path, URL_A, pin_url=URL_B,
                         target="venue-node", address="10.0.0.9")
    refused1, refused2, ok = FakeSocket([REFUSED]), FakeSocket([REFUSED]), FakeSocket([OK])
    script_proxy(monkeypatch, mod, [refused1, refused2, ok])
    sock, _leftover = mod.connect_remote()
    assert sock is ok
    assert refused1.sent.startswith(b"CONNECT venue-node:22")
    assert refused2.sent.startswith(b"CONNECT venue-node:22")
    assert ok.sent.startswith(b"CONNECT 10.0.0.9:22")
    snap = mod._state_snapshot()
    assert snap["carried_leg"] == "10.0.0.9"
    assert snap["legs"]["venue-node"]["failures"] == 2
    assert snap["legs"]["10.0.0.9"]["last_outcome"] == "established"


def test_address_leg_equal_to_the_name_is_one_leg(monkeypatch, tmp_path):
    mod, _pin = load_fwd(monkeypatch, tmp_path, URL_A,
                         target="venue-node", address="venue-node")
    assert mod.TARGETS == [("venue-node", 22)]


# --- the declared argv surface (BT11) -------------------------------


def test_declaration_dummy_battery_matches(monkeypatch, tmp_path):
    mod, _pin = load_fwd(monkeypatch, tmp_path, URL_A)
    cases = mod._argv.dummy(mod.DECLARATION)
    assert cases and all(c["matched"] for c in cases)


def test_parse_only_launch_forms(monkeypatch, tmp_path):
    mod, _pin = load_fwd(monkeypatch, tmp_path, URL_A)
    full = mod._argv.parse_only(mod.DECLARATION, ["10.0.0.9", "22", "/pins/a.env", "2222"])
    assert full["ok"]
    assert full["result"]["positionals"] == {
        "target": "10.0.0.9",
        "port": "22",
        "pin": "/pins/a.env",
        "listen_port": "2222",
        "funnel_pin": None,
        "address": None,
    }
    short = mod._argv.parse_only(mod.DECLARATION, ["10.0.0.9", "22", "/pins/a.env"])
    assert short["ok"]
    assert short["result"]["positionals"]["listen_port"] is None
    assert short["result"]["positionals"]["funnel_pin"] is None
    with_funnel = mod._argv.parse_only(
        mod.DECLARATION,
        ["10.0.0.9", "22", "/pins/a.env", "2222", "/pins/funnel.env"])
    assert with_funnel["ok"]
    assert with_funnel["result"]["positionals"]["funnel_pin"] == "/pins/funnel.env"
    with_address = mod._argv.parse_only(
        mod.DECLARATION,
        ["venue-node", "22", "/pins/a.env", "2222", "", "10.0.0.9"])
    assert with_address["ok"]
    assert with_address["result"]["positionals"]["target"] == "venue-node"
    assert with_address["result"]["positionals"]["address"] == "10.0.0.9"
    for bad in (
        [],
        ["10.0.0.9"],
        ["10.0.0.9", "22"],
        ["10.0.0.9", "22", "/pins/a.env", "2222", "/pins/funnel.env", "10.0.0.9", "extra"],
    ):
        out = mod._argv.parse_only(mod.DECLARATION, bad)
        assert not out["ok"] and out["exit_code"] == 2


def test_truncated_argv_is_a_loud_refusal(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "argv", ["local_compute_fwd.py", "10.0.0.9"])
    monkeypatch.setenv("HTTPS_PROXY", URL_A)
    spec = importlib.util.spec_from_file_location("local_compute_fwd_truncated", FWD)
    mod = importlib.util.module_from_spec(spec)
    with pytest.raises(SystemExit) as caught:
        spec.loader.exec_module(mod)
    assert caught.value.code == 2


# --- the state surface -----------------------------------------------


def _state_path(pin):
    return Path(str(pin) + ".state.json")


def _read_state(pin):
    return json.loads(_state_path(pin).read_text())


def test_state_file_records_outcomes_per_source_without_credentials(monkeypatch, tmp_path):
    mod, pin = load_fwd(monkeypatch, tmp_path, URL_A, pin_url=URL_B)
    refused, good = FakeSocket([REFUSED]), FakeSocket([OK])
    script_proxy(monkeypatch, mod, [refused, good])
    sock, _leftover = mod.connect_remote()
    assert sock is good
    state = _read_state(pin)
    assert state["target"] == "10.0.0.9:22"
    assert state["started_at"]
    # last_good starts as the launch credential, so it owns
    # the first attempt; the pin owns the second.
    assert state["sources"]["last_good"]["last_outcome"] == "proxy-407"
    assert state["sources"]["last_good"]["attempts"] == 1
    assert state["sources"]["last_good"]["failures"] == 1
    assert state["sources"]["launch"]["attempts"] == 0
    assert state["sources"]["pin_file"]["last_outcome"] == "established"
    assert state["sources"]["pin_file"]["attempts"] == 1
    assert state["sources"]["pin_file"]["failures"] == 0
    assert state["last_outcome"] == "established"
    assert state["consecutive_failures"] == 0
    assert state["failing_since"] is None
    assert state["previous_instance"] is None
    raw = _state_path(pin).read_text()
    for secret in (URL_A, URL_B, "a:a", "b:b"):
        assert secret not in raw


def test_state_file_all_failing_opens_a_streak(monkeypatch, tmp_path):
    mod, pin = load_fwd(monkeypatch, tmp_path, URL_A, pin_url=URL_B)
    script_proxy(monkeypatch, mod, [FakeSocket([REFUSED]), FakeSocket([REFUSED])])
    assert mod.connect_remote() is None
    state = _read_state(pin)
    assert state["last_outcome"] == "failed"
    assert state["consecutive_failures"] == 1
    assert state["failing_since"] is not None
    script_proxy(monkeypatch, mod, [FakeSocket([REFUSED]), FakeSocket([REFUSED])])
    assert mod.connect_remote() is None
    state = _read_state(pin)
    assert state["consecutive_failures"] == 2
    # A later success closes the streak.
    script_proxy(monkeypatch, mod, [FakeSocket([OK])])
    assert mod.connect_remote() is not None
    state = _read_state(pin)
    assert state["last_outcome"] == "established"
    assert state["consecutive_failures"] == 0
    assert state["failing_since"] is None


def test_state_handover_preserves_the_previous_instance(monkeypatch, tmp_path):
    """An instance death reads as a started_at reset whose
    predecessor left clean outcomes: the successor's fresh
    """
    mod, pin = load_fwd(monkeypatch, tmp_path, URL_A, pin_url=URL_B)
    script_proxy(monkeypatch, mod, [FakeSocket([REFUSED]), FakeSocket([OK])])
    assert mod.connect_remote() is not None
    before = _read_state(pin)
    # Stamp a fixed earlier start so the successor is
    # unambiguously a different instance.
    before["started_at"] = "2000-01-01T00:00:00+00:00"
    _state_path(pin).write_text(json.dumps(before))
    mod2, _pin2 = load_fwd(monkeypatch, tmp_path, URL_A, pin_url=URL_B)
    mod2._init_state()
    state = _read_state(pin)
    prev = state["previous_instance"]
    assert prev["previous_started_at"] == "2000-01-01T00:00:00+00:00"
    assert prev["last_outcome"] == "established"
    assert prev["attempts"] == 2
    assert prev["failures"] == 1
    assert state["started_at"] != "2000-01-01T00:00:00+00:00"
    assert state["sources"]["last_good"]["attempts"] == 0
    assert state["consecutive_failures"] == 0


# --- the funnel route -------------------------------------------------
# The second route's specimens: the proxy tailnet route

FUNNEL_PIN = "FUNNEL_HOST=funnel.invalid\nFUNNEL_PORT=10000\n"
URL_G = "http://a:a@proxy.invalid:3128"
URL_H = "http://b:b@proxy.invalid:3128"


def test_funnel_route_carries_the_connection_the_tailnet_route_drops(
        monkeypatch, tmp_path):
    mod, pin = load_fwd(monkeypatch, tmp_path, URL_G, pin_url=URL_H,
                        funnel=FUNNEL_PIN)
    monkeypatch.setattr(mod, "_wrap_tls", lambda sock, host: sock)
    tailnet_a, tailnet_b = FakeSocket([REFUSED]), FakeSocket([REFUSED])
    funnel_sock = FakeSocket([OK])
    script_proxy(monkeypatch, mod, [tailnet_a, tailnet_b, funnel_sock])
    sock, leftover = mod.connect_remote()
    assert sock is funnel_sock
    assert leftover == b""
    # The funnel CONNECT names the endpoint, on the
    # candidate's own (general-route) port.
    assert b"CONNECT funnel.invalid:10000" in funnel_sock.sent
    state = _read_state(pin)
    assert state["funnel"]["endpoint"] == "funnel.invalid:10000"
    assert state["funnel"]["attempts"] == 1
    assert state["funnel"]["failures"] == 0
    assert state["funnel"]["last_outcome"] == "established"
    assert state["last_outcome"] == "established"


def test_funnel_route_tries_each_candidate_before_giving_up(
        monkeypatch, tmp_path):
    mod, pin = load_fwd(monkeypatch, tmp_path, URL_G, pin_url=URL_H,
                        funnel=FUNNEL_PIN)
    monkeypatch.setattr(mod, "_wrap_tls", lambda sock, host: sock)
    script_proxy(monkeypatch, mod, [
        FakeSocket([REFUSED]), FakeSocket([REFUSED]),
        FakeSocket([REFUSED]), FakeSocket([OK]),
    ])
    sock, _leftover = mod.connect_remote()
    assert sock is not None
    state = _read_state(pin)
    assert state["funnel"]["attempts"] == 2
    assert state["funnel"]["failures"] == 1
    assert state["funnel"]["last_outcome"] == "established"


def test_funnel_attempt_rewrites_a_tailnet_port_candidate_to_the_general_port(
        monkeypatch, tmp_path):
    # The standing candidates carry the tailnet port
    # (the pin's form); the funnel attempt must dial the
    url_t = "http://a:a@proxy.invalid:3130"
    url_u = "http://b:b@proxy.invalid:3130"
    mod, pin = load_fwd(monkeypatch, tmp_path, url_t, pin_url=url_u,
                        funnel=FUNNEL_PIN)
    monkeypatch.setattr(mod, "_wrap_tls", lambda sock, host: sock)
    dialed = []
    queue = [FakeSocket([REFUSED]), FakeSocket([REFUSED]),
             FakeSocket([REFUSED]), FakeSocket([OK])]

    def record(addr, timeout=0):
        dialed.append(addr)
        return queue.pop(0)

    monkeypatch.setattr(mod.socket, "create_connection", record)
    sock, _leftover = mod.connect_remote()
    assert sock is not None
    # Two primary attempts on the tailnet port, then the
    # funnel attempts on the general port.
    assert dialed[0][1] == 3130 and dialed[1][1] == 3130
    assert dialed[2][1] == 3128 and dialed[3][1] == 3128


def test_no_funnel_pin_leaves_the_standing_behavior_untouched(
        monkeypatch, tmp_path):
    mod, pin = load_fwd(monkeypatch, tmp_path, URL_A, pin_url=URL_B)
    script_proxy(monkeypatch, mod, [FakeSocket([REFUSED]), FakeSocket([REFUSED])])
    assert mod.connect_remote() is None
    state = _read_state(pin)
    assert state["funnel"]["endpoint"] is None
    assert state["funnel"]["attempts"] == 0


def test_funnel_pin_without_an_endpoint_stands_no_route(
        monkeypatch, tmp_path):
    mod, pin = load_fwd(monkeypatch, tmp_path, URL_A, pin_url=URL_B,
                        funnel="FUNNEL_HOST=\n")
    script_proxy(monkeypatch, mod, [FakeSocket([REFUSED]), FakeSocket([REFUSED])])
    assert mod.connect_remote() is None
    state = _read_state(pin)
    assert state["funnel"]["attempts"] == 0
