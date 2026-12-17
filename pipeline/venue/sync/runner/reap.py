#!/usr/bin/env python3
"""The job-end process reap and the launch stamp wrapper
that carries it (build_launch_stamp): the wrapper is the
one code present at job end for every job form, so the
reap lives in its source, and the selection is kept as
source (REAP_SELECT_SOURCE) because the wrapper carries
it verbatim onto the session — the unit tests exec the
same source, so the tested selection is the shipped one.

Split from launch.py along the section's own seam (the
launch front end carried it as a marked section): this
leaf is pure — no package imports — so launch re-exports
its two public names (REAP_SELECT_SOURCE,
build_launch_stamp) for the consumers that bind them
from launch (execute, colab_actuate, the test suites'
stubs), and every stub-foundation load of launch resolves
this leaf through the package path unchanged.
"""

# --- The job-end process reap ----------------------------------------------
# A job's payload can leave processes behind on the session:
# a server an early leg starts for the job's own later legs
# is still holding its port after the payload exits, and the
# next run on the session inherits the collision (specimen:
# specimen-scenes-20261123T071153Z — the scenes
# server survived its job's cleanup and the port-after leg
# failed on the held port; a predecessor lane hit the same
# zombie-port class). The launch stamp wrapper
# (build_launch_stamp, below) therefore reaps at job end,
# scoped to the run: a process is the run's when its working
# directory or one of its open files sits under one of the
# run's own directories — the Step 5 upload dir
# (runs/<run_id>/) or the run's out dir — and nothing else
# is ever signalled. Conservative by construction: an
# inspection gap (cwd or fd table unreadable) is no
# evidence, and the payload's own group members the dir
# test cannot scope are left alive and named in the reap
# stamp the wrapper writes into the job's output. The
# selection is a pure function over a process-table
# snapshot, kept as source (REAP_SELECT_SOURCE) because the
# wrapper carries it verbatim onto the session; the unit
# tests exec the same source, so the tested selection is
# the shipped one.

REAP_GRACE_S = 3

REAP_SELECT_SOURCE = '''def _reap_select(procs, scope_dirs, own_pid, group_pid):
    """Choose the job-end reap's victims from a process-table
    snapshot: a process is the run's when its working
    directory or one of its open files sits under a scope
    dir (the run's own directories); the payload's other
    group members — the job's own processes the dir test
    cannot scope — are reported as unscoped, to be left
    alive and stamped by the caller. A process is signalled
    only on a positive scope match, never on a guess."""
    def _under(path):
        if not path:
            return False
        if path.endswith(" (deleted)"):
            path = path[: -len(" (deleted)")]
        return any(path == d or path.startswith(d + "/") for d in scope_dirs)
    reaped, left = [], []
    for proc in procs:
        pid = proc.get("pid")
        if pid is None or pid == own_pid:
            continue
        scoped = _under(proc.get("cwd")) or any(_under(t) for t in (proc.get("fds") or []))
        if scoped:
            reaped.append(pid)
        elif group_pid is not None and proc.get("pgid") == group_pid:
            left.append(pid)
    return sorted(reaped), sorted(left)
'''


RESULTS_PUSH_SOURCE = '''def _results_push(spec):
    """Push this run's declared outputs to the results
    branch on origin (the results-branch form): text
    outputs are relativized and, when the destination
    binds it, census-scanned against the provisioned
    denylist before anything lands (the transport cure,
    in the body below). The files
    land under <run_id>/ beside a result-manifest.json in
    the pull form's own manifest shape ({path, sha256,
    bytes} per file), as one commit on the branch tip. The
    commit is built without landing the branch's tree —
    the branch accumulates every run it serves, so the
    index is read from the fetched tip and only this run's
    blobs are written (hash-object), never a checkout of
    the accumulated results. A rejected push re-fetches
    and rebuilds, bounded; the verdict — ok, the commit,
    the files, or the failure's own text — is written to
    results-push.json in the out dir (or its sibling when
    the payload never made the dir), where the collector
    reads it. Nothing here raises and nothing here touches
    the payload's exit code: the push is the return leg,
    not the outcome."""
    import hashlib, json, os, pwd, shlex, shutil, subprocess, time
    verdict = {"ok": False, "branch": spec["branch"], "run_id": spec["run_id"], "at": time.time()}
    out_dir = spec["out_dir"]
    # The wrapper hands the out dir as its bare name
    # under the session root — this process's working
    # directory, the root the wrapper's own reap scope
    # joins the same name against — and the Python legs
    # below resolve it there; the git legs run with the
    # scratch dir as their working directory (-C work),
    # where the bare name does not resolve (proof fires
    # plant-github-key-highram-20261208T185801Z and
    # derivative-results-branch-proof-20261208T190453Z:
    # hash-object's fatal open on the bare path, with the
    # payload's outputs standing hashed in the verdict's
    # own files face). Resolve the name against the root
    # once, here, so every leg names the same directory.
    if not os.path.isabs(out_dir):
        out_dir = os.path.join(os.getcwd(), out_dir)
    def _write_verdict():
        try:
            target = os.path.join(out_dir, "results-push.json") if os.path.isdir(out_dir) else out_dir + ".results-push.json"
            with open(target, "w") as fh:
                json.dump(verdict, fh)
        except OSError:
            pass
    def _run(args, **kw):
        return subprocess.run(args, capture_output=True, text=True, timeout=1800, **kw)
    try:
        # Publish hygiene (the transport cure): a text
        # output is relativized before it is hashed or
        # pushed — the venue's absolute prefixes (the
        # session root, this run's out dir and run dir)
        # are replaced by a stable placeholder, so a log
        # that names its own paths publishes without the
        # venue's absolute run paths, which embed the
        # repo name the origin audit bans. The staged
        # bytes are what the manifest hashes and the
        # push carries; the payload's own files are
        # never rewritten. Binary outputs and text past
        # the staging bound ride verbatim.
        prefixes = sorted({out_dir, os.getcwd(), os.path.join(os.getcwd(), "runs", spec["run_id"])}, key=len, reverse=True)
        staged = {}
        files = []
        for name in spec["outputs"]:
            src = os.path.join(out_dir, name)
            if not os.path.isfile(src):
                continue
            size = os.path.getsize(src)
            data = None
            with open(src, "rb") as fh:
                head = fh.read(8192)
                if 0 not in head and size <= 67108864:
                    data = head + fh.read()
            if data is not None:
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    data = None
            if data is not None:
                for prefix in prefixes:
                    text = text.replace(prefix + "/", "<venue-workdir>/")
                    text = text.replace(prefix, "<venue-workdir>")
                effective = text.encode("utf-8")
                if effective != data:
                    staged[name] = effective
                digest = hashlib.sha256(effective)
                files.append({"path": name, "sha256": digest.hexdigest(), "bytes": len(effective)})
            else:
                digest = hashlib.sha256()
                with open(src, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                        digest.update(chunk)
                files.append({"path": name, "sha256": digest.hexdigest(), "bytes": size})
        verdict["files"] = files
        # The census backstop: when the run's
        # destination binds the denylist leg (the
        # claim-stamped spec carries the flag), the
        # staged outputs scan against the provisioned
        # lists as they stand on the session — the
        # planted file the env names, else the platform
        # state under either home a plant stands in on
        # the session: the session root (the job-level
        # plant) or the gated tree the payload cloned
        # (out_dir/work/tree — the branch-gate form's
        # plant, priced from the out dir this push
        # already resolved, never from this process's
        # cwd, which is the session root only by the
        # wrapper's geometry and names neither tree).
        # A hit refuses the push, naming the file and
        # the list, never the literal; a binding leg
        # with no list standing refuses too
        # (fail-closed, the workhorse form). The scan
        # reads the staged bytes (what would land) on
        # the gate matcher's substring+casefold
        # semantics.
        if spec.get("denylist_binds"):
            lists = []
            candidates = []
            named = os.environ.get("STARTER_DENYLIST_FILE")
            if named:
                candidates.append(("denylist.txt", named))
            state_dirs = [
                os.path.join(os.getcwd(), "pipeline", "platform", "state"),
                os.path.join(out_dir, "work", "tree", "pipeline", "platform", "state"),
            ]
            for state_dir in state_dirs:
                candidates.append(("denylist.txt", os.path.join(state_dir, "denylist.txt")))
                candidates.append(("denylist.repo.txt", os.path.join(state_dir, "denylist.repo.txt")))
            seen_paths = set()
            for label, path in candidates:
                if path in seen_paths:
                    continue
                seen_paths.add(path)
                try:
                    if os.path.isfile(path):
                        literals = [ln.strip() for ln in open(path, errors="replace").read().splitlines() if ln.strip() and not ln.strip().startswith("#")]
                        if literals:
                            lists.append((label, literals))
                except OSError:
                    continue
            if not lists:
                raise RuntimeError("results denylist: the destination binds the denylist leg but no provisioned list stands on the session (STARTER_DENYLIST_FILE, the session root's pipeline/platform/state, or the gated tree's) — the push does not land unscanned")
            def _scan_hit(name):
                if name in staged:
                    lines = staged[name].decode("latin-1").splitlines()
                    for label, literals in lists:
                        if any(lit.casefold() in line.casefold() for line in lines for lit in literals):
                            return label
                    return None
                maxlen = max(len(lit) for _label, literals in lists for lit in literals)
                carry = ""
                with open(os.path.join(out_dir, name), "rb") as fh:
                    while True:
                        chunk = fh.read(1024 * 1024)
                        if not chunk:
                            return None
                        buf = carry + chunk.decode("latin-1")
                        folded = buf.casefold()
                        for label, literals in lists:
                            if any(lit.casefold() in folded for lit in literals):
                                return label
                        carry = buf[-(maxlen - 1):] if maxlen > 1 else ""
            for entry in files:
                hit = _scan_hit(entry["path"])
                if hit is not None:
                    raise RuntimeError("results denylist: output %s carries a literal banned by the provisioned %s — the push does not land" % (entry["path"], hit))
        # The push carries its ssh wiring explicitly, in
        # the plant's own form (plant_github_key.sh), and
        # the pair is resolved from where the plant
        # actually stands on the session — never from this
        # process's ambient home or git config alone: the
        # ambient config falls back to a default known_hosts
        # carrying no pinned GitHub key and dies at host-key
        # verification (proof fire
        # derivative-results-branch-proof-20261208T163848Z),
        # and an expanduser-only resolution never asks where
        # the plant stands (proof fire
        # derivative-results-branch-proof-20261208T175652Z —
        # the wrapper resolved /root from its ambient env,
        # on a session whose plant stood in no home at all).
        # The plant's standing form is the record: it
        # installs the pair under its own exec context's
        # $HOME and writes that home's global git config —
        # core.sshCommand naming both paths — reading its
        # own writes back before it may report OK. So the
        # pair resolves, per candidate home, first from the
        # home's recorded config (the named paths govern,
        # and only the plant's own file names count), then
        # from the pair standing in the home's .ssh. The
        # candidates, in order: this process's home, the
        # process user's passwd home, then every other
        # passwd home — every home a plant could stand in,
        # never one hardcoded home. The env set once here
        # rides every git invocation below through the one
        # subprocess seam; a plant standing in no home fails
        # here, named, before any network step.
        def _candidate_homes():
            homes = []
            def _add(path):
                if path and path not in homes:
                    homes.append(path)
            try:
                _add(os.path.expanduser("~"))
            except Exception:
                pass
            try:
                _add(pwd.getpwuid(os.getuid()).pw_dir)
            except Exception:
                pass
            try:
                for entry in pwd.getpwall():
                    _add(entry.pw_dir)
            except Exception:
                pass
            return homes
        def _config_pair(home, verify=True):
            try:
                lines = open(os.path.join(home, ".gitconfig")).read().splitlines()
            except OSError:
                return None
            value = None
            for line in lines:
                if "=" not in line:
                    continue
                name, val = line.split("=", 1)
                if name.strip().lower() == "sshcommand":
                    value = val.strip()
            if not value:
                return None
            try:
                tokens = shlex.split(value)
            except ValueError:
                return None
            key_path = None
            hosts_path = None
            for index, token in enumerate(tokens):
                if token == "-i" and index + 1 < len(tokens):
                    key_path = tokens[index + 1]
                elif token.startswith("UserKnownHostsFile="):
                    hosts_path = token.split("=", 1)[1]
            if key_path is None or hosts_path is None:
                return None
            if os.path.basename(key_path) != "id_venue" or os.path.basename(hosts_path) != "known_hosts_venue":
                return None
            if verify and not (os.path.isfile(key_path) and os.path.isfile(hosts_path)):
                return None
            return key_path, hosts_path
        def _missing_hosts(home):
            forms = [(os.path.join(home, ".ssh", "id_venue"), os.path.join(home, ".ssh", "known_hosts_venue"))]
            recorded = _config_pair(home, verify=False)
            if recorded is not None:
                forms.append(recorded)
            for key_path, hosts_path in forms:
                if os.path.isfile(key_path) and not os.path.isfile(hosts_path):
                    return hosts_path
            return None
        homes = _candidate_homes()
        resolved = None
        for home in homes:
            resolved = _config_pair(home)
            if resolved is None:
                pair = (os.path.join(home, ".ssh", "id_venue"), os.path.join(home, ".ssh", "known_hosts_venue"))
                if os.path.isfile(pair[0]) and os.path.isfile(pair[1]):
                    resolved = pair
            if resolved is not None:
                break
        if resolved is None:
            missing = os.path.join(homes[0] if homes else "~", ".ssh", "id_venue")
            for home in homes:
                named = _missing_hosts(home)
                if named is not None:
                    missing = named
                    break
            raise RuntimeError("results push ssh wiring missing: %s does not stand on the session (the plant-github-key plant installs it)" % missing)
        key_path, hosts_path = resolved
        os.environ["GIT_SSH_COMMAND"] = "ssh -i %s -o IdentitiesOnly=yes -o UserKnownHostsFile=%s -o StrictHostKeyChecking=yes" % (key_path, hosts_path)
        manifest = json.dumps({"files": files}, indent=2).encode()
        work = os.path.join(os.getcwd(), "runs", spec["run_id"], "results-push")
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work)
        base = ["git", "-c", "user.name=venue-runner", "-c", "user.email=venue-runner@localhost", "-C", work]
        def _git(*args):
            r = _run(base + list(args))
            if r.returncode != 0:
                raise RuntimeError("git %s failed: %s" % (args[0], (r.stderr or "")[-200:]))
            return (r.stdout or "").strip()
        _git("init", "-q")
        _git("remote", "add", "origin", spec["clone_url"])
        error = None
        for _attempt in range(3):
            try:
                index = os.path.join(work, ".git", "index")
                if os.path.exists(index):
                    os.remove(index)
                parent = None
                probe = _run(base + ["ls-remote", "origin", "refs/heads/" + spec["branch"]])
                if probe.returncode != 0:
                    raise RuntimeError("ls-remote failed: %s" % (probe.stderr or "")[-200:])
                if probe.stdout.strip():
                    parent = probe.stdout.split()[0]
                    fetch = _run(base + ["fetch", "-q", "--filter=blob:none", "origin", spec["branch"]])
                    if fetch.returncode != 0:
                        fetch = _run(base + ["fetch", "-q", "origin", spec["branch"]])
                    if fetch.returncode != 0:
                        raise RuntimeError("fetch of the results branch failed: %s" % (fetch.stderr or "")[-200:])
                    _git("read-tree", "FETCH_HEAD")
                for entry in files:
                    if entry["path"] in staged:
                        staged_path = os.path.join(work, "staged-output")
                        with open(staged_path, "wb") as fh:
                            fh.write(staged[entry["path"]])
                        blob = _git("hash-object", "-w", staged_path)
                    else:
                        blob = _git("hash-object", "-w", os.path.join(out_dir, entry["path"]))
                    _git("update-index", "--add", "--cacheinfo", "100644,%s,%s/%s" % (blob, spec["run_id"], entry["path"]))
                manifest_path = os.path.join(work, "result-manifest.json")
                with open(manifest_path, "wb") as fh:
                    fh.write(manifest)
                blob = _git("hash-object", "-w", manifest_path)
                _git("update-index", "--add", "--cacheinfo", "100644,%s,%s/result-manifest.json" % (blob, spec["run_id"]))
                tree = _git("write-tree")
                commit_args = ["commit-tree", tree]
                if parent:
                    commit_args += ["-p", parent]
                commit_args += ["-m", "results " + spec["run_id"]]
                commit = _git(*commit_args)
                push = _run(base + ["push", "-q", "origin", "%s:refs/heads/%s" % (commit, spec["branch"])])
                if push.returncode != 0:
                    raise RuntimeError("push rejected: %s" % (push.stderr or "")[-200:])
                verdict["ok"] = True
                verdict["commit"] = commit
                error = None
                break
            except Exception as exc:
                error = str(exc)
        if error is not None:
            verdict["error"] = error
    except Exception as exc:
        verdict["error"] = "%s: %s" % (type(exc).__name__, exc)
    _write_verdict()
    return verdict
'''


def build_launch_stamp(remote_script: str, remote_out: str, job_args: str, run_id: str, results: "dict | None" = None) -> str:
    """The launch stamp wrapper's source: run the payload,
    reap the run's leaked processes (above), push the
    run's declared outputs to its results branch when the
    run carries one (RESULTS_PUSH_SOURCE), then write the
    exit-code stamp — in that order, so a terminal read of
    the stamp implies the reap already ran and the return
    leg was attempted. The wrapper is
    the one code present at job end for every job form (the
    payload script itself is the job, shell_job included),
    which is why the reap lives here and not in a payload
    harness. The reap is best-effort around the job's own
    verdict: its failure never changes the exit code, and
    its outcome is stamped in the job's output (reap.json in
    the out dir, or the wrapper's sibling <remote_out>.reap.json
    when the payload never made the dir)."""
    return (
        "import json, os, signal, subprocess, sys, time\n"
        + REAP_SELECT_SOURCE
        + "def _reap_driver():\n"
        + f"    scope = [os.path.join(os.getcwd(), 'runs', {run_id!r}), os.path.join(os.getcwd(), {remote_out!r})]\n"
        + "    procs = []\n"
        + "    for name in os.listdir('/proc'):\n"
        + "        if not name.isdigit():\n"
        + "            continue\n"
        + "        pid = int(name)\n"
        + "        cwd = None\n"
        + "        fds = None\n"
        + "        pgid = None\n"
        + "        try:\n"
        + "            cwd = os.readlink('/proc/%d/cwd' % pid)\n"
        + "        except OSError:\n"
        + "            pass\n"
        + "        try:\n"
        + "            fds = []\n"
        + "            for fd in os.listdir('/proc/%d/fd' % pid):\n"
        + "                try:\n"
        + "                    fds.append(os.readlink('/proc/%d/fd/%s' % (pid, fd)))\n"
        + "                except OSError:\n"
        + "                    pass\n"
        + "        except OSError:\n"
        + "            pass\n"
        + "        try:\n"
        + "            pgid = os.getpgid(pid)\n"
        + "        except OSError:\n"
        + "            pass\n"
        + "        procs.append({'pid': pid, 'cwd': cwd, 'fds': fds, 'pgid': pgid})\n"
        + "    try:\n"
        + "        group = os.getpgrp()\n"
        + "    except OSError:\n"
        + "        group = None\n"
        + "    reaped, left = _reap_select(procs, scope, os.getpid(), group)\n"
        + "    for pid in reaped:\n"
        + "        try:\n"
        + "            os.kill(pid, signal.SIGTERM)\n"
        + "        except OSError:\n"
        + "            pass\n"
        + f"    deadline = time.time() + {REAP_GRACE_S}\n"
        + "    survivors = [p for p in reaped if os.path.exists('/proc/%d' % p)]\n"
        + "    while survivors and time.time() < deadline:\n"
        + "        time.sleep(0.2)\n"
        + "        survivors = [p for p in reaped if os.path.exists('/proc/%d' % p)]\n"
        + "    killed = []\n"
        + "    for pid in survivors:\n"
        + "        try:\n"
        + "            os.kill(pid, signal.SIGKILL)\n"
        + "            killed.append(pid)\n"
        + "        except OSError:\n"
        + "            pass\n"
        + "    stamp = {'reaped': reaped, 'killed': killed, 'unscoped_left': left, 'at': time.time()}\n"
        + "    try:\n"
        + f"        out_dir = {remote_out!r}\n"
        + "        target = os.path.join(out_dir, 'reap.json') if os.path.isdir(out_dir) else out_dir + '.reap.json'\n"
        + "        with open(target, 'w') as fh:\n"
        + "            json.dump(stamp, fh)\n"
        + "    except OSError:\n"
        + "        pass\n"
        + f"rc = subprocess.run([sys.executable, {remote_script!r}, '--out', {remote_out!r}{job_args}]).returncode\n"
        + "try:\n"
        + "    _reap_driver()\n"
        + "except Exception:\n"
        + "    pass\n"
        + (
            RESULTS_PUSH_SOURCE
            + f"try:\n    _results_push({{**{results!r}, 'out_dir': {remote_out!r}, 'run_id': {run_id!r}}})\nexcept Exception:\n    pass\n"
            if results is not None
            else ""
        )
        + f"open({remote_out + '.exit-code'!r}, 'w').write(str(rc))\n"
    )
