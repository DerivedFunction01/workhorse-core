"""Lease UI frontend contract reads: the panel's static
assets (app.js, orphans.js, poll.js, index.html, deploy.sh)
asserted from disk. The live-server specimens that boot
ui/server.py against the stub lease CLI live in probes/."""

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent


def test_frontend_renders_specs_and_cost_unconfirmed():
    js = (REPO / "ui" / "static" / "app.js").read_text()
    assert "specs" in js  # picker is rendered from state.specs
    assert "Cost unconfirmed" in js  # null-rate rendering path
    assert "label" in js  # spec rows and card titles render the label
    html = (REPO / "ui" / "static" / "index.html").read_text()
    assert 'id="burst-specs"' in html  # two-tier burst spec picker
    assert 'id="shape-specs"' in html  # normal-lease spec picker
    # the full duration picker from the mockup: presets to 3d + custom
    assert 'data-hours="72"' in html
    assert 'id="normal-custom"' in html
    assert 'id="grant-custom"' in html


def test_frontend_renders_envelope():
    js = (REPO / "ui" / "static" / "app.js").read_text()
    assert "envelope" in js  # grant card renders the served envelope block
    assert "Envelope leases" in js
    assert "Envelope caps (at grant)" in js
    assert "envelope-lease-released" in js  # in the logs vocabulary (closed)


def test_frontend_has_budget_cap_editor():
    js = (REPO / "ui" / "static" / "app.js").read_text()
    assert "/api/config/budget" in js
    assert "Edit caps" in js


def test_frontend_renders_access_list():
    js = (REPO / "ui" / "static" / "app.js").read_text()
    html = (REPO / "ui" / "static" / "index.html").read_text()
    assert 'id="access-list"' in html
    assert "renderAccess" in js and "/api/access/release" in js
    assert "data-access-release" in js


def test_frontend_names_a_suspect_channel():
    """The lease card's chip names a suspect channel beside the
    record's state — rendered from the served verdict only."""
    js = (REPO / "ui" / "static" / "app.js").read_text()
    assert "Channel suspect" in js
    assert 'entry.channel.verdict === "suspect"' in js


def test_frontend_polls_listeners_and_renders_them():
    """app.js polls the listeners portion and the lease card
    renders the served census fields; poll.js merges the
    portion into S and re-renders leases when it lands."""
    js = (REPO / "ui" / "static" / "app.js").read_text()
    assert "/api/state/listeners" in js
    assert "listenerLines" in js
    for field in ("port", "pid", "cwd", "suspect"):
        assert field in js, field
    poll = (REPO / "ui" / "static" / "poll.js").read_text()
    assert '"listeners"' in poll


def test_frontend_renders_orphans_and_posts_adoptions():
    """orphans.js renders only the served census fields (derived
    deadline with its source and stale flag, conflicts, evidenced
    or candidate shape, creator caller, in-flight jobs, handover
    flag) and posts the adoption to the panel endpoint, carrying
    the picked shape for a class-ambiguous orphan."""
    js = (REPO / "ui" / "static" / "orphans.js").read_text()
    assert "renderOrphans" in js
    assert "/api/lease/adopt" in js
    for field in ("derived_deadline", "deadline_source", "deadline_stale_possible", "conflicts", "shape_candidates", "shape_evidenced", "creator_caller", "jobs_in_flight", "jobs_in_flight_entries", "handover_pending"):
        assert field in js, field
    assert "adopt-shape-ambiguous" in js  # refusal text reads the verdict


def test_frontend_orphan_jobs_expander_and_headline():
    """The orphan card's jobs truth: the count renders as a
    number from the served field, the kinded entries render
    only inside the keyed-state expander (never interpolated
    as a raw list), and a past-deadline headline is the
    deadline time with a past-deadline chip — carrying no
    data-countdown attribute for the ticker to overwrite."""
    js = (REPO / "ui" / "static" / "orphans.js").read_text()
    assert "orphanJobsOpen" in js  # open state keyed per session, outside the render
    assert "orphanJobsHTML" in js and "jobRowsHTML" in js
    assert "jobs_in_flight_entries" in js
    assert "past deadline" in js
    # The past branch builds the big line without data-countdown;
    # the future branch keeps it for the ticker.
    assert 'past\n      ? `<p class="big num">${esc(fmtTime(dl))}<span class="chip warn">past deadline</span></p>`' in js
    assert '`<p class="big num" data-countdown="${esc(dl)}">${esc(countdownText(dl))}</p>`' in js


def test_frontend_shorten_picker_beside_extend():
    """The lease cards carry a Shorten toggle beside Extend; the
    picker posts hours or an absolute deadline to the shorten
    endpoint through the verdict-returning helper and surfaces
    the core's refusal actions."""
    js = (REPO / "ui" / "static" / "app.js").read_text()
    assert "/api/lease/shorten" in js
    assert "apiResult" in js
    assert "data-stoggle" in js and "data-sapply" in js
    for action in ("shorten-not-earlier", "shorten-deadline-past", "shorten-standing-managed"):
        assert action in js, action


def test_frontend_busy_labels_are_keyed_per_picker():
    """An in-flight extend or shorten paints its busy label only
    on the picker it was submitted from: the label map is keyed
    by the extend key / the shorten session key, each picker
    renders the label only for its own key, and each apply
    handler sets and clears its own key around the call — one
    session's action never shows progress on another's card."""
    js = (REPO / "ui" / "static" / "app.js").read_text()
    assert "const actBusy = {}" in js
    assert "actBusy[extKey(kind, key)]" in js
    assert "actBusy[`shorten:${session}`]" in js
    assert 'actBusy[k] = "Extending…"' in js
    assert 'actBusy[k] = "Shortening…"' in js


def test_deploy_syncs_the_orphans_module():
    """deploy.sh's client file list is the artifact's source set:
    a static file it does not name never reaches the published
    page, and check would flag the deployed copy as drift."""
    deploy = (REPO / "ui" / "deploy.sh").read_text()
    assert "orphans.js" in deploy
