"""funnel_grant specimens: the funnel route's enable act.

The script is the grant's only form: it reads the live
tailnet policy as HuJSON, verifies or inserts the
nodeAttrs funnel grant scoped to the venue host nodes,
writes only when absent, and verifies by read-back. The
specimens pin the HuJSON handling (comments and trailing
commas are the owner's text; strings are never touched),
the insertion forms, and the API walk against a fake
API: a standing grant is verify-only, a candidate that
fails validation is never written, and the write carries
the read's ETag.
"""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "adapters" / "local" / "funnel_grant.py"

NODES = ["node-a", "node-b"]

DEFAULT_POLICY = """{
  // The standing grants.
  "grants": [
    {"src": ["autogroup:member"], "dst": ["*"], "ip": ["*"]},
  ],
  "ssh": [
    {
      "action": "check",
      "src": ["autogroup:member"],
      "dst": ["autogroup:self"],
      "users": ["autogroup:nonroot"],
    },
  ],
  "note": "see https://example.com/policy for the house rules",
}
"""


def load_mod():
    spec = importlib.util.spec_from_file_location("funnel_grant_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- HuJSON handling ----------------------------------------------------


def test_parse_strips_comments_and_trailing_commas_but_keeps_strings():
    mod = load_mod()
    policy = mod.parse_policy(DEFAULT_POLICY)
    assert policy["note"] == "see https://example.com/policy for the house rules"
    assert policy["grants"][0]["dst"] == ["*"]
    assert "nodeAttrs" not in policy


def test_parse_block_comments_and_escaped_quotes():
    mod = load_mod()
    text = '{"a": /* a note */ "he said \\"hi\\" // not a comment",}'
    assert mod.parse_policy(text)["a"] == 'he said "hi" // not a comment'


# --- the grant check ------------------------------------------------------


def test_grant_stands_on_the_exact_scope():
    mod = load_mod()
    policy = {"nodeAttrs": [{"target": list(NODES), "attr": ["funnel"]}]}
    assert mod.grant_stands(policy, NODES)


def test_grant_stands_when_a_wider_target_covers_the_nodes():
    mod = load_mod()
    policy = {"nodeAttrs": [
        {"target": ["node-a", "node-b", "node-c"], "attr": ["funnel"]}]}
    assert mod.grant_stands(policy, NODES)


def test_grant_absent_without_the_attr_or_the_nodes():
    mod = load_mod()
    assert not mod.grant_stands({"nodeAttrs": [
        {"target": list(NODES), "attr": ["other"]}]}, NODES)
    assert not mod.grant_stands({"nodeAttrs": [
        {"target": ["node-a"], "attr": ["funnel"]}]}, NODES)
    assert not mod.grant_stands({}, NODES)


# --- insertion -------------------------------------------------------------


def test_insert_into_a_policy_without_nodeattrs_preserves_the_text():
    mod = load_mod()
    out = mod.insert_grant(DEFAULT_POLICY, NODES)
    assert mod.grant_stands(mod.parse_policy(out), NODES)
    # The owner's comments and text survive outside the
    # inserted block.
    assert "// The standing grants." in out
    assert "https://example.com/policy" in out
    parsed = mod.parse_policy(out)
    assert parsed["grants"] == mod.parse_policy(DEFAULT_POLICY)["grants"]


def test_insert_into_a_standing_nodeattrs_array_keeps_its_entries():
    mod = load_mod()
    text = ('{\n\t"nodeAttrs": [\n\t\t{"target": ["node-c"], '
            '"attr": ["other"]},\n\t],\n\t"grants": [],\n}\n')
    out = mod.insert_grant(text, NODES)
    parsed = mod.parse_policy(out)
    assert mod.grant_stands(parsed, NODES)
    assert {"target": ["node-c"], "attr": ["other"]} in parsed["nodeAttrs"]


def test_insert_into_an_empty_nodeattrs_array():
    mod = load_mod()
    out = mod.insert_grant('{"nodeAttrs": [], "grants": []}', NODES)
    assert mod.grant_stands(mod.parse_policy(out), NODES)


def test_insert_is_idempotent_by_construction():
    mod = load_mod()
    once = mod.insert_grant(DEFAULT_POLICY, NODES)
    # A second act reads the grant as standing and never
    # reaches insertion; the check is the idempotence.
    assert mod.grant_stands(mod.parse_policy(once), NODES)


# --- the API walk -----------------------------------------------------------


ADDRS = ["100.64.0.1", "100.64.0.2"]


class FakeAPI:
    def __init__(self, policy_text, validate=(200, ""), write_status=200):
        self.policy = policy_text
        self.validate = validate
        self.write_status = write_status
        self.calls = []

    def __call__(self, key, method, path, body=None, headers=None):
        self.calls.append((method, path, body, headers or {}))
        if method == "GET" and path.endswith("/devices"):
            devices = [{"name": "%s.example.ts.net" % name,
                        "hostname": name,
                        "addresses": [addr, "fd7a:115c:a1e0::1"]}
                       for name, addr in zip(NODES, ADDRS)]
            return 200, {}, json.dumps({"devices": devices})
        if method == "GET":
            # The API's own casing for the header is
            # "Etag": the read prices it case-insensitively.
            return 200, {"Etag": '"v1"'}, self.policy
        if path.endswith("/validate"):
            status, text = self.validate
            return status, {}, text
        if method == "POST":
            if self.write_status == 200:
                self.policy = body
            return self.write_status, {}, ""
        raise AssertionError("unexpected call %s %s" % (method, path))


def run_main(monkeypatch, tmp_path, mod, api, argv):
    monkeypatch.setattr(mod, "_api", api)
    monkeypatch.setattr(mod, "_STATE_PATH", tmp_path / "last.json")
    monkeypatch.setenv("TAILSCALE_API_KEY", "tskey-api-test")
    monkeypatch.setenv("FUNNEL_GRANT_NODES", ",".join(NODES))
    monkeypatch.setenv("TAILSCALE_API_PIN", str(tmp_path / "absent.env"))
    return mod.main(argv)


def test_check_on_a_standing_grant_only_reads(monkeypatch, tmp_path, capsys):
    mod = load_mod()
    standing = mod.insert_grant(DEFAULT_POLICY, ADDRS)
    api = FakeAPI(standing)
    assert run_main(monkeypatch, tmp_path, mod, api, ["--check"]) == 0
    assert [c[0] for c in api.calls] == ["GET", "GET"]
    assert json.loads(capsys.readouterr().out)["grant"] == "standing"


def test_check_on_an_absent_grant_writes_nothing(monkeypatch, tmp_path, capsys):
    mod = load_mod()
    api = FakeAPI(DEFAULT_POLICY)
    assert run_main(monkeypatch, tmp_path, mod, api, ["--check"]) == 2
    assert [c[0] for c in api.calls] == ["GET", "GET"]
    assert json.loads(capsys.readouterr().out)["grant"] == "absent"


def test_apply_writes_the_validated_candidate_under_the_reads_etag(
        monkeypatch, tmp_path, capsys):
    mod = load_mod()
    api = FakeAPI(DEFAULT_POLICY)
    assert run_main(monkeypatch, tmp_path, mod, api, ["--apply"]) == 0
    methods = [(c[0], c[1]) for c in api.calls]
    assert methods == [("GET", "/tailnet/-/devices"),
                       ("GET", "/tailnet/-/acl"),
                       ("POST", "/tailnet/-/acl/validate"),
                       ("POST", "/tailnet/-/acl"),
                       ("GET", "/tailnet/-/acl")]
    write = api.calls[3]
    assert write[3].get("If-Match") == '"v1"'
    # The write carries the resolved addresses, never
    # the node names the grammar refuses.
    assert mod.grant_stands(mod.parse_policy(write[2]), ADDRS)
    assert json.loads(capsys.readouterr().out)["grant"] == "applied"
    recorded = json.loads((tmp_path / "last.json").read_text())
    assert recorded["grant"] == "applied"


def test_a_failed_validation_is_never_written(monkeypatch, tmp_path, capsys):
    mod = load_mod()
    api = FakeAPI(DEFAULT_POLICY, validate=(400, '{"message": "bad policy"}'))
    assert run_main(monkeypatch, tmp_path, mod, api, ["--apply"]) == 3
    assert all(not (c[0] == "POST" and c[1].endswith("/acl"))
               for c in api.calls)
    verdict = json.loads(capsys.readouterr().out)
    assert verdict["grant"] == "error" and verdict["stage"] == "validate"


def test_a_conflict_on_write_is_named_not_retried(monkeypatch, tmp_path, capsys):
    mod = load_mod()
    api = FakeAPI(DEFAULT_POLICY, write_status=412)
    assert run_main(monkeypatch, tmp_path, mod, api, ["--apply"]) == 3
    verdict = json.loads(capsys.readouterr().out)
    assert verdict["stage"] == "conflict"


def test_an_unresolvable_node_is_a_named_error(monkeypatch, tmp_path, capsys):
    mod = load_mod()
    api = FakeAPI(DEFAULT_POLICY)
    monkeypatch.setattr(mod, "_api", api)
    monkeypatch.setattr(mod, "_STATE_PATH", tmp_path / "last.json")
    monkeypatch.setenv("TAILSCALE_API_KEY", "tskey-api-test")
    monkeypatch.setenv("FUNNEL_GRANT_NODES", "node-a,ghost-node")
    monkeypatch.setenv("TAILSCALE_API_PIN", str(tmp_path / "absent.env"))
    assert mod.main(["--apply"]) == 3
    verdict = json.loads(capsys.readouterr().out)
    assert verdict["grant"] == "error" and verdict["stage"] == "resolve"
    # Nothing was read from or written to the policy.
    assert all("acl" not in c[1] for c in api.calls)


def test_no_credential_is_unconfigured_and_calls_nothing(
        monkeypatch, tmp_path, capsys):
    mod = load_mod()
    api = FakeAPI(DEFAULT_POLICY)
    monkeypatch.setattr(mod, "_api", api)
    monkeypatch.setattr(mod, "_STATE_PATH", tmp_path / "last.json")
    monkeypatch.delenv("TAILSCALE_API_KEY", raising=False)
    monkeypatch.setenv("FUNNEL_GRANT_NODES", ",".join(NODES))
    monkeypatch.setenv("TAILSCALE_API_PIN", str(tmp_path / "absent.env"))
    assert mod.main(["--check"]) == 2
    assert api.calls == []
    assert json.loads(capsys.readouterr().out)["grant"] == "unconfigured"
