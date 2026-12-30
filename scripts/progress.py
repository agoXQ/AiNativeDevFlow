"""Local, opt-in progress protection. No approval or release decisions."""
import base64
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import uuid


def _digest(*parts):
    # Same canonical encoding as flow.digest, without depending on the launcher.
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def _tree(ws):
    return Path(ws.binding["path"])


def _state_file(ws):
    return ws.common/"devflow-progress"/ws.key/(str(ws.binding["generation"])+".json")


def _state(ws):
    path = _state_file(ws)
    ws.iso.ensure(path.resolve() == path, "unsafe progress journal")
    try:
        state = ws.iso.load(path)
        anchor = ws.iso.load(path.with_suffix(".started"))
    except (ValueError, OSError) as exc:
        raise ws.iso.Blocked("verify original progress journal before continuing") from exc
    if anchor is not None:
        ws.iso.ensure(state is not None and anchor.get("binding") == _digest(ws.binding),
                      "restore missing progress journal from trusted evidence")
    if state is not None:
        ws.iso.ensure(state.get("version") == 1 and state.get("binding") == _digest(ws.binding),
                      "verify progress journal and generation")
    return state or {}


def _identity(path):
    info = path.lstat()
    return [info.st_dev, info.st_ino]


def _reviewed(ws):
    review = ws.change/"review.md"
    if review.is_file() and not review.is_symlink():
        token = f"reviewed {ws.repo} {ws.binding['generation']} "
        for line in reversed(review.read_text().splitlines()):
            if line.startswith(token):
                parts = line[len(token):].split(maxsplit=2)
                if (len(parts) == 3 and re.fullmatch("[a-f0-9]{40}(?:[a-f0-9]{24})?", parts[0])
                        and re.fullmatch("[a-f0-9]{64}", parts[1])):
                    return parts[0]
    return None


def _stat(path):
    try:
        s = path.lstat()
    except FileNotFoundError:
        return None
    return [s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_ctime_ns, s.st_mtime_ns]


def _scan(ws):
    """Read separate layers. Never refresh the worktree index or follow file links."""
    root = _tree(ws)
    iso = ws.iso
    identity = _identity(root)
    iso.ensure(root.resolve() == root and root.is_dir(), "verify worktree")
    ref = "refs/heads/"+ws.binding["branch"]
    iso.ensure(iso.git(root, "symbolic-ref", "HEAD") == ref and
               Path(iso.git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")) == ws.common,
               "verify worktree branch and repository")

    def git(*args):
        return iso.raw(root, "--no-optional-locks", *args)

    head = git("rev-parse", "HEAD").decode().strip()
    staged, unstaged, untracked, ignored = set(), set(), set(), set()
    for line in git("status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all",
                    "--ignored=matching", "--ignore-submodules=none").split(b"\0"):
        if not line:
            continue
        name = os.fsdecode(line[3:])
        if line.startswith(b"??"):
            untracked.add(name)
        elif line.startswith(b"!!"):
            ignored.add(name)
        else:
            if line[0:1] != b" ":
                staged.add(name)
            if line[1:2] != b" ":
                unstaged.add(name)
    changed = staged | unstaged | untracked
    entries = git("ls-files", "-z", "--stage")
    index = {}
    unresolved = set()
    for line in entries.split(b"\0"):
        if line:
            header, name = line.split(b"\t", 1)
            mode, oid, stage = header.decode().split()
            if stage == "0":
                index[os.fsdecode(name)] = (mode, oid)
            else:
                unresolved.add(os.fsdecode(name))
    files = {p: _stat(root/p) for p in changed}
    observed = _digest(head, iso.sha(entries), files, sorted(ignored))
    iso.ensure(identity == _identity(root), "worktree changed while observing")
    return dict(head=head, staged=len(staged), unstaged=len(unstaged), untracked=len(untracked),
                ignored=ignored, changed=changed, index=index, unresolved=unresolved,
                identity=identity, observed=observed)


def _pending(state):
    event = state.get("event")
    return event and (event["phase"] != "complete" or
                      (event.get("gap") and not event.get("decision")))


def observation_digest(ws):
    """Fingerprint this pass only. Re-scan under the update lock before applying."""
    return _scan(ws)["observed"]


def status_details(ws):
    """Show only the local event and outstanding proof needed to resume."""
    if not ws.binding:
        return {}
    state = _state(ws)
    event = state.get("event")
    if not event or not _pending(state):
        return {}
    result = dict(event=event["id"], plan=event["plan"])
    if event["phase"] == "complete" and ws.observe() == "ready":
        if _identity(_tree(ws)) == event["identity"]:
            result["gap"] = event["gap"]
    return result


def guard(ws):
    state = _state(ws)
    ws.iso.ensure(not _pending(state), "verify progress: finish restore or acknowledge the current gap")
    if state.get("identity"):
        ws.iso.ensure(_identity(_tree(ws)) == state["identity"], "verify replaced worktree and progress")


def observe(ws):
    result = dict(state="unknown", head=None, reviewed=None, checkpoint=None, savedAt=None,
                  staged=None, unstaged=None, untracked=None, uncovered=[])
    if not ws.binding:
        return result
    try:
        state = _state(ws)
        result.update(reviewed=_reviewed(ws), checkpoint=state.get("checkpoint"),
                      savedAt=state.get("savedAt"))
        if _pending(state):
            result.update(state="pending", uncovered=state["event"].get("uncovered", []))
        if not _tree(ws).is_dir():
            return result
        if state.get("identity") and _identity(_tree(ws)) != state["identity"]:
            return dict(result, state="unknown", uncovered=["replaced"])
        scan = _scan(ws)
        result.update({k: scan[k] for k in ("head", "staged", "unstaged", "untracked")})
        if _pending(state):
            return result
        uncovered = []
        if scan["ignored"]:
            uncovered.append("ignored")
        if scan["unresolved"]:
            uncovered.append("conflict")
        if state.get("checkpoint"):
            _load_checkpoint(ws, state)
            if state.get("observed") != scan["observed"]:
                result.update(state="stale", uncovered=uncovered+["changed"])
            else:
                gaps = state["uncovered"]
                result.update(state="partial" if gaps else "protected", uncovered=gaps)
        else:
            result.update(state="unprotected" if scan["changed"] or uncovered else "clean",
                          uncovered=uncovered)
    except (OSError, ValueError, KeyError, TypeError, ws.iso.Blocked):
        result.update(state="unknown", uncovered=["unverified"])
    return result


# A positive path selection is required even for apparently benign input. This
# deny list catches common accidents; it cannot identify every business secret.
_PRIVATE = re.compile(r"(?i)(?:^|/)(?:\.env(?:\..*)?|\.ssh|\.aws|\.netrc|\.npmrc|"
                      r"id_(?:rsa|dsa|ed25519|ecdsa).*|[^/]*(?:secret|credential|password|"
                      r"access[_-]?token|private[_-]?key)[^/]*|[^/]+\.(?:p12|pfx|pem|key|keystore))(?:/|$)")
_SECRET = re.compile(rb"(?i)-----BEGIN [^-]*PRIVATE KEY-----|"
                     rb"(?:password|passwd|api[_-]?key|secret|token|authorization)[\"']?\s*[:=]\s*\S|"
                     rb"(?:gh[pousr]_|github_pat_|sk-(?:proj-)?|AKIA)[A-Za-z0-9_-]{12,}|"
                     rb"(?i:bearer\s+\S{6,}|https?://[^/\s]+:[^/\s]+@)")


def _valid_path(name):
    return (isinstance(name, str) and name and "\0" not in name and not Path(name).is_absolute()
            and all(part.casefold() not in ("", ".", "..", ".git") for part in name.split("/")))


def _checkpoint_dir(ws):
    key = _digest(str(ws.common), str(ws.change), ws.key)
    path = Path.home()/".devflow"/"progress"/key/str(ws.binding["generation"])
    ws.iso.ensure(path.resolve() == path and ws.path_risk(path) == "persistent" and
                  not ws.iso.inside_repository(path) and
                  not any(parent == path or parent in path.parents or path in parent.parents
                          for parent in [_tree(ws), ws.change.parents[2],
                                         *(root for root, _ in ws.registered)]),
                  "choose a private persistent checkpoint directory outside the repository")
    return path


def _private_folder(ws, path):
    ws.iso.ensure(path.resolve() == path, "unsafe private directory")
    path.mkdir(mode=0o700, exist_ok=True)
    s = path.lstat()
    ws.iso.ensure(stat.S_ISDIR(s.st_mode) and s.st_uid == os.getuid() and not s.st_mode & 0o077,
                  "check private directory permissions")


def _publish(ws, directory, document):
    directory.parents[2].mkdir(mode=0o700, exist_ok=True)
    for path in (directory.parents[1], directory.parent, directory):
        _private_folder(ws, path)
    checkpoint = _digest(document)
    target = directory/(checkpoint+".json")
    ws.iso.ensure(_checkpoint_dir(ws) == directory, "checkpoint destination changed")
    ws.iso.ensure(not target.exists(), "duplicate checkpoint, verify previous attempt")
    ws.iso.save(target, document)
    ws.iso.ensure(_digest(ws.iso.load(target)) == checkpoint, "checkpoint readback failed")
    return checkpoint


def _load_checkpoint(ws, state):
    digest = state.get("checkpoint")
    if digest is None:
        return None
    ok = ws.iso.ensure
    ok(isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest), "invalid checkpoint id")
    file = _checkpoint_dir(ws)/(digest+".json")
    try:
        info = file.lstat()
        ok(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
           "verify private checkpoint permissions")
        doc = ws.iso.load(file)
        ok(_digest(doc) == digest and doc["version"] == 1 and doc["binding"] == _digest(ws.binding)
           and all(doc[k] == ws.binding[k] for k in ("generation", "branch", "base"))
           and doc["uncovered"] == state["uncovered"] and doc["savedAt"] == state["savedAt"]
           and all(_valid_path(p) for p in doc["files"]), "verify checkpoint identity and integrity")
    except (ValueError, OSError, TypeError, KeyError) as exc:
        raise ws.iso.Blocked("missing or damaged progress checkpoint") from exc
    return doc


def _journal(ws, previous, **changes):
    path = _state_file(ws)
    for folder in (path.parent.parent, path.parent):
        _private_folder(ws, folder)
    # A detached journal must not make the next loss look like the first one.
    # Write this once, before any recovery may create a worktree.
    if not previous:
        ws.iso.save(path.with_suffix(".started"), dict(binding=_digest(ws.binding)))
    now = dict(previous, version=1, binding=_digest(ws.binding), **changes)
    ws.iso.save(path, now, previous or None)
    return now


def _file(path):
    """Read an ordinary file without following a link, preserving mode and bytes."""
    if path.resolve() != path:
        raise ValueError("unsafe file")
    state = _stat(path)
    if not state:
        return None
    if not stat.S_ISREG(state[2]) or path.lstat().st_nlink != 1:
        raise ValueError("unsupported file type")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
        data = f.read()
    if state != _stat(path):
        raise ValueError("changed file")
    return _layer(state[2] & 0o777, data)


def _layer(mode, data):
    return dict(mode=mode, length=len(data), digest=hashlib.sha256(data).hexdigest(),
                bytes=base64.b64encode(data).decode("ascii"))


def _bytes(layer):
    data = base64.b64decode(layer["bytes"], validate=True)
    if len(data) != layer["length"] or hashlib.sha256(data).hexdigest() != layer["digest"]:
        raise ValueError("corrupt file layer")
    return data


def _read_selection(ws, args, scan):
    if not args.input or args.input.resolve() != args.input.absolute() or not args.input.is_file():
        raise ValueError("provide a local selection document")
    selection = ws.iso.load(args.input)
    paths = selection.get("paths")
    if (set(selection) != {"version","paths"} or type(selection["version"]) is not int or
            selection["version"] != 1 or not isinstance(paths, list) or not all(map(_valid_path, paths))
            or len(paths) != len(set(paths))):
        raise ValueError("select unique relative paths")
    if not paths and (scan["changed"] or scan["ignored"]):
        raise ValueError("empty selection for modified worktree")
    gaps, files = set(), {}
    if scan["ignored"]:
        gaps.add("ignored")
    if scan["unresolved"]:
        gaps.add("conflict")
    if scan["changed"].difference(paths):
        gaps.add("unselected")
    for name in paths:
        if any(name == p or name.startswith(p.rstrip("/") + "/") for p in scan["ignored"]):
            gaps.add("ignored")
            continue
        if _PRIVATE.search(name):
            gaps.add("sensitive")
            continue
        entry = scan["index"].get(name)
        if (name not in scan["changed"] or name in scan["unresolved"]
                or (entry and entry[0] not in ("100644", "100755"))):
            gaps.add("unsupported")
            continue
        try:
            index = _layer(entry[0], ws.iso.raw(_tree(ws), "cat-file", "blob", entry[1])) if entry else None
            work = _file(_tree(ws)/name)
        except (ValueError, OSError):
            gaps.add("unsupported")
            continue
        if any(_SECRET.search(_bytes(part)) for part in (index, work) if part):
            gaps.add("sensitive")
            continue
        files[name] = dict(index=index, work=work)
    return files, sorted(gaps)


def _protect(ws, args):
    ws.verify()
    head = ws.iso.object_id(args.commit)
    old = _state(ws)
    scan = _scan(ws)
    ws.iso.ensure(scan["head"] == head, "HEAD changed, review pending edits")
    files, gaps = _read_selection(ws, args, scan)
    if not files and gaps:
        return dict(item=ws.item(), allowed=False, covered=0,
                    missing=["no eligible selected files ("+", ".join(gaps)+")"])
    timestamp = datetime.now(timezone.utc).isoformat()
    doc = dict(version=1, binding=_digest(ws.binding), head=head, branch=ws.binding["branch"],
               generation=args.generation, base=ws.binding["base"], savedAt=timestamp,
               files=files, uncovered=gaps, observed=scan["observed"])
    checkpoint = _publish(ws, _checkpoint_dir(ws), doc)
    _recheck(ws, ws.binding, head, scan["identity"])
    ws.iso.ensure(scan == _scan(ws), "progress changed, retry from a fresh observation")
    _journal(ws, old, checkpoint=checkpoint, savedAt=timestamp, identity=scan["identity"],
             uncovered=gaps, observed=scan["observed"])
    return dict(item=ws.item(), allowed=not gaps, covered=len(files),
                missing=["partial coverage: "+", ".join(gaps)] if gaps else [])


def _recheck(ws, binding, head, identity):
    ws.refresh()
    ws.iso.ensure(ws.binding == binding, "binding changed, recheck progress")
    ws.verify(primary=True, guard=False)
    ws.iso.ensure(_identity(_tree(ws)) == identity and ws.iso.git(_tree(ws), "rev-parse", "HEAD") == head,
                  "worktree or branch replaced, inspect progress")


def execute(ws, args):
    """Called under common, isolation and change locks after reading both sides."""
    if (not isinstance(args.generation, int) or args.generation <= 0
            or any(getattr(args, field, None) for field in ("base","path","seal","release","observed_base"))
            or (args.apply is not None and not re.fullmatch("[0-9a-f]{64}", args.apply))):
        raise ValueError("verify progress arguments")
    if args.action == "protect":
        if args.apply is not None or args.reason is not None or not args.input:
            raise ValueError("protect needs an explicit file selection")
        return _protect(ws, args)
    if args.input or args.commit or (args.reason is not None and not args.reason.strip()):
        raise ValueError("verify restore options")
    ws.iso.ensure(ws.root == ws.registered[0][0], "run recovery in the primary worktree")
    if args.reason:
        review = ws.change/"review.md"
        ws.iso.ensure(review.is_file() and not review.is_symlink() and args.reason in review.read_text(),
                      "record the specific decision before continuing")
    if args.action == "acknowledge":
        return _acknowledge(ws, args)
    if args.action == "restore":
        return _restore(ws, args)
    raise ValueError("unknown progress action")


def _same_source(ws, event, handoff=False):
    if handoff:
        ws.registered = ws.iso.trees(ws.root)
        ws.verify(primary=True, guard=False)
        ws.iso.ensure(_identity(_tree(ws)) == event["identity"] and
                      ws.iso.git(_tree(ws), "rev-parse", "HEAD") == event["head"],
                      "worktree or branch replaced, inspect handoff")
    else:
        _recheck(ws, event["binding"], event["head"], event["identity"])


def _start_layers(ws, event, files):
    scan = _scan(ws)
    ws.iso.ensure(scan["head"] == event["head"] and not scan["changed"] and not scan["ignored"],
                  "verify clean restored checkout before applying progress")
    before = {name: _digest(_file(_tree(ws)/name)) for name in files}
    return dict(event, phase="applying", before=before, identity=scan["identity"],
                index=_digest(scan["index"]))


def _apply_index(ws, scan, event, files):
    """Build the new stage-0 entries in a private index, then publish under Git's lock."""
    iso, root = ws.iso, _tree(ws)
    index = Path(iso.git(root, "rev-parse", "--path-format=absolute", "--git-path", "index"))
    iso.ensure(index.resolve() == index and index.is_relative_to(ws.common/"worktrees"),
               "verify worktree index before restoration")
    request = bytearray()
    expected = dict(scan["index"])

    def run(env, cmd, data):
        proc = subprocess.run(["git", "--no-replace-objects", "-C", root, *cmd], env=env,
                              input=data, capture_output=True)
        iso.ensure(proc.returncode == 0, "verify restored index")
        return proc.stdout

    for name, row in files.items():
        index_layer = row["index"]
        if index_layer:
            oid = run(iso.git_env(), ("hash-object","-w","--stdin"), _bytes(index_layer)).decode().strip()
            mode = index_layer["mode"]
            iso.ensure(mode in ("100644","100755"), "unsupported index mode")
            expected[name] = mode, oid
        else:
            mode, oid = "0", "0"*len(scan["head"])
            expected.pop(name, None)
        request.extend((mode+" "+oid+"\t").encode()+os.fsencode(name)+b"\0")
    if expected == scan["index"]:
        return
    iso.ensure(not scan["unresolved"] and event["index"] == _digest(scan["index"]),
               "concurrent index edits, verify restoration")
    lock = index.with_name("index.lock")
    try:
        stream = lock.open("xb")
    except FileExistsError as exc:
        raise iso.Blocked("worktree index is in use") from exc
    try:
        with stream, tempfile.TemporaryDirectory(dir=index.parent) as tmp:
            alternate = Path(tmp)/"index"
            env = dict(iso.git_env(), GIT_INDEX_FILE=str(alternate))
            run(env, ("read-tree", event["head"]), b"")
            run(env, ("update-index", "-z", "--index-info"), request)
            stream.write(alternate.read_bytes())
            stream.flush()
            os.fsync(stream.fileno())
            current = _scan(ws)
            iso.ensure(current["identity"] == event["identity"] and current["head"] == event["head"]
                       and not current["unresolved"] and current["index"] == scan["index"],
                       "concurrent change to destination index")
        os.replace(lock, index)
    except BaseException:
        lock.unlink(missing_ok=True)
        raise
    iso.ensure(expected == _scan(ws)["index"], "restored index verification failed")


def _apply_file(ws, event, name, row):
    """Recover one layer only over its recorded initial value, never through links."""
    iso, root = ws.iso, _tree(ws)
    desired = row["work"]
    current = _file(root/name)
    if current == desired:
        return
    iso.ensure(_digest(current) == event["before"][name], "concurrent worktree edit, verify progress")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(root, flags)
    try:
        s = os.fstat(parent)
        iso.ensure([s.st_dev, s.st_ino] == event["identity"], "worktree changed during recovery")
        *parts, leaf = name.split("/")
        for part in parts:
            try:
                os.mkdir(part, dir_fd=parent)
            except FileExistsError:
                pass
            child = os.open(part, flags, dir_fd=parent)
            os.close(parent)
            parent = child
        tmp = ".devflow-restore-"+uuid.uuid4().hex
        try:
            if desired:
                fd = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600, dir_fd=parent)
                with os.fdopen(fd, "wb") as out:
                    out.write(_bytes(desired))
                    out.flush()
                    os.fchmod(out.fileno(), desired["mode"] & 0o777)
                    os.fsync(out.fileno())
            info = os.fstat(parent)
            iso.ensure(_identity(root) == event["identity"] and
                       _identity((root/name).parent) == [info.st_dev, info.st_ino] and
                       _file(root/name) == current, "worktree changed before restore")
            if desired:
                os.replace(tmp, leaf, src_dir_fd=parent, dst_dir_fd=parent)
            else:
                os.unlink(leaf, dir_fd=parent)
        finally:
            try:
                os.unlink(tmp, dir_fd=parent)
            except FileNotFoundError:
                pass
    finally:
        os.close(parent)


def _apply_layers(ws, event, files, handoff=False):
    _same_source(ws, event, handoff)
    scan = _scan(ws)
    ok = ws.iso.ensure
    ok(not scan["unresolved"] and not scan["changed"].difference(files) and not scan["ignored"],
       "check additional edits before continuing")
    for name, row in files.items():
        current = _file(_tree(ws)/name)
        ok(current == row["work"] or _digest(current) == event["before"][name],
           "review concurrent worktree edits")
    _apply_index(ws, scan, event, files)
    for name, row in sorted(files.items()):
        _apply_file(ws, event, name, row)
    _same_source(ws, event, handoff)
    final = _scan(ws)
    ok(not final["unresolved"] and not final["changed"].difference(files) and not final["ignored"],
       "unexpected edits during restore")
    for name, row in files.items():
        entry = final["index"].get(name)
        saved = row["index"]
        ok((entry is None and saved is None) or
           (entry and saved and entry[0] == saved["mode"] and
            ws.iso.raw(_tree(ws), "cat-file", "blob", entry[1]) == _bytes(saved)),
           "verify restored index entries")
        ok(_file(_tree(ws)/name) == row["work"], "verify restored file contents")
    return final


def _source(ws, checkpoint):
    iso, binding = ws.iso, ws.binding
    ref = "refs/heads/"+binding["branch"]
    head = iso.object_id(iso.git(ws.root, "show-ref", "--hash", "--verify", ref))
    base = iso.object_id(binding["base"])
    iso.git(ws.root, "merge-base", "--is-ancestor", base, head)
    if checkpoint:
        iso.ensure(checkpoint["head"] == head, "verify checkpoint against original branch")
    else:
        diff = iso.raw(ws.root, "diff", "--no-ext-diff", "--no-textconv", "--binary",
                       "--full-index", base, head)
        iso.ensure(diff and _reviewed(ws) == head, "verify reviewed branch and original progress")
        iso.reviewed(ws, dict(commit=head, digest=iso.sha(diff)))
    return head


def _result(ws, event):
    state = _pending(dict(event=event))
    result = dict(item=ws.item(), plan=event["plan"], event=event["id"],
                  allowed=not state, missing=[])
    if state:
        result.update(gap=event["gap"], missing=["verify uncovered progress before resuming"])
    return result


def _restore(ws, args):
    ok, root = ws.iso.ensure, _tree(ws)
    state = _state(ws)
    last = state.get("event", {})
    doc = _load_checkpoint(ws, state)
    files = doc["files"] if doc else {}
    head = _source(ws, doc)
    risk = ws.path_risk(root)
    ok(risk in ("persistent", "recyclable"), "verify original path and cleanup policy")
    if risk == "recyclable":
        ok(args.reason, "record explicit selection of this cleanup-prone path before recovery")
    # Only the same operation can resume an existing intent. A second loss has
    # a different predecessor even with identical HEAD, binding and files.
    if last and args.apply == last["plan"] and last["phase"] == "complete":
        _same_source(ws, last)
        return _result(ws, last)
    if last and last["phase"] != "complete":
        event = last
        ok(event["head"] == head and event["binding"] == ws.binding and event["risk"] == risk
           and event["reason"] == args.reason, "verify interrupted recovery identity")
    else:
        ok(ws.observe() == "missing" and root.resolve() == root, "verify original path and registration")
        ok(not ws.iso.inside_repository(root), "cannot restore inside another repository")
        for folder, _ in ws.registered:
            ok(root not in folder.parents and folder not in root.parents, "overlapping worktree path")
        gaps = sorted(set(state.get("uncovered", [])) |
                      ({"after-checkpoint"} if doc else {"uncommitted-unknown"}))
        plan = _digest("restore", ws.binding, ws.effective, state.get("checkpoint"), head,
                       risk, args.reason, gaps, last.get("id"))
        event = dict(phase="adding", binding=ws.binding, head=head, plan=plan, uncovered=gaps,
                     risk=risk, reason=args.reason)
    if not args.apply:
        return dict(item=ws.item(), allowed=True, plan=event["plan"], head=head, covered=len(files),
                    event=event.get("id"), uncovered=event["uncovered"], dryRun=True)
    ok(args.apply == event["plan"], "restore plan expired, preview again")
    if not event.get("id"):
        event = dict(event, id=uuid.uuid4().hex)
        event["gap"] = _digest(event["id"], ws.binding, head, state.get("checkpoint"), event["uncovered"])
        state = _journal(ws, state, event=event)
    if event["phase"] == "adding":
        ws.refresh()
        ok(ws.binding == event["binding"] and ws.observe() == "missing" and not root.is_symlink()
           and not ws.iso.inside_repository(root)
           and head == _source(ws, doc), "inspect incomplete Git registration or occupied path")
        ws.iso.git(ws.root, "worktree", "add", str(root), ws.binding["branch"])
        ws.refresh()
        ok(ws.binding == event["binding"] and ws.observe() == "ready", "verify recovered Git registration")
        event = _start_layers(ws, event, files)
        state = _journal(ws, state, event=event, identity=event["identity"])
    ok(event["phase"] == "applying", "inspect invalid restore phase")
    scan = _apply_layers(ws, event, files)
    event = dict(event, phase="complete")
    _journal(ws, state, event=event, observed=scan["observed"])
    return _result(ws, event)


def _acknowledge(ws, args):
    if not args.apply or not args.reason:
        raise ValueError("provide the current gap and exact review decision")
    state = _state(ws)
    event = state.get("event")
    ws.iso.ensure(event and event["phase"] == "complete" and event["gap"] == args.apply,
                  "verify the outstanding recovery gap")
    _same_source(ws, event)
    if event.get("decision"):
        ws.iso.ensure(event["decision"] == args.reason, "verify existing decision")
    else:
        event = dict(event, decision=args.reason)
        _journal(ws, state, event=event)
    return _result(ws, event)


def handoff(ws, old_binding):
    """Move verified edits to a newly created checkout on the identical commit."""
    old = copy.copy(ws)
    old.binding = old_binding
    old.verify(primary=True)
    ok = ws.iso.ensure
    saved = _state(old)
    checkpoint = _load_checkpoint(old, saved)
    source = _scan(old)
    ok(checkpoint and not checkpoint["uncovered"] and saved["observed"] == source["observed"]
       and checkpoint["head"] == source["head"] == ws.binding["base"],
       "verify selected progress and target base before handoff")
    files = checkpoint["files"]
    state = _state(ws)
    plan = _digest("handoff", ws.binding, saved["checkpoint"], source["observed"])
    if state.get("event"):
        event = state["event"]
        ok(event["plan"] == plan, "verify earlier handoff")
        if event["phase"] == "complete":
            _same_source(ws, event, handoff=True)
            return
    else:
        event = _start_layers(ws, dict(binding=ws.binding, id=uuid.uuid4().hex, head=source["head"],
                                        plan=plan, uncovered=[]), files)
        state = _journal(ws, state, event=event, identity=event["identity"])
    target = _apply_layers(ws, event, files, handoff=True)
    ok(source == _scan(old), "source changed while transferring progress")
    _journal(ws, state, event=dict(event, phase="complete"), observed=target["observed"])
