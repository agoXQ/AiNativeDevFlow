"""Change-local Git worktrees and release evidence. Never run project commands."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unicodedata
from functools import lru_cache


@lru_cache(maxsize=1)
def progress_module():
    if __package__ or "scripts.devflow" in sys.modules:
        from scripts import progress
    else:
        import progress
    return progress


class Blocked(Exception):
    pass


def ensure(condition, message):
    if not condition:
        raise Blocked(message)


def arguments(parser):
    parser.add_argument("--seal", action="store_true")
    parser.add_argument("--base")
    parser.add_argument("--path", type=Path)
    parser.add_argument("--generation", type=int)
    parser.add_argument("--reason")
    parser.add_argument("--commit")
    parser.add_argument("--observed-base")


def git_env():
    return {k: v for k, v in os.environ.items() if k not in
            ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")}


def raw(root, *args):
    result = subprocess.run(["git", "--no-replace-objects", "-C", root, *args],
                            capture_output=True, env=git_env())
    ensure(result.returncode == 0, f"{root}: check git {args[0]} and repository state")
    return result.stdout


def git(root, *args):
    return raw(root, *args).decode().rstrip("\n")


def object_id(value):
    if not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", value or ""):
        raise ValueError("full object ID required")
    return value


def unique(items):
    if len(dict(items)) != len(items):
        raise ValueError("duplicate fields")
    return dict(items)


def load(file, default=None):
    ensure(not file.is_symlink(), f"unsafe link {file}")
    if not file.exists():
        return default
    data = json.loads(file.read_bytes(), object_pairs_hook=unique)
    if not isinstance(data, dict):
        raise ValueError("invalid evidence")
    return data


def save(file, data, previous=None):
    with tempfile.NamedTemporaryFile(dir=file.parent, delete=False) as tmp:
        tmp.write(json.dumps(data, ensure_ascii=False, indent=2).encode()+b"\n")
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        ensure(load(file) == previous, f"{file}: concurrent change, inspect journal")
        os.replace(tmp.name, file)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


@contextmanager
def lock(directory):
    # Advisory locks on directory descriptors release even after process death.
    import fcntl
    fd = os.open(directory, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Blocked(f"{directory}: busy, retry later") from None
        yield
    finally:
        os.close(fd)


def trees(root):
    result = []
    for entry in raw(root, "worktree", "list", "--porcelain", "-z").split(b"\0\0"):
        if entry:
            fields = dict(line.decode().partition(" ")[::2] for line in entry.split(b"\0"))
            result.append((Path(fields["worktree"]), fields.get("branch")))
    return result


def paths_overlap(left, right):
    # samefile cannot compare missing tails. Reserve case and Unicode aliases
    # before Git creates any component, including during first use of a root.
    return all(unicodedata.normalize("NFD", a.casefold()) ==
               unicodedata.normalize("NFD", b.casefold())
               for a, b in zip(left.parts, right.parts))


def destination(path, registered):
    if not path or not path.is_absolute() or ".." in path.parts:
        raise ValueError("provide a new absolute path")
    path = path.absolute()
    ensure(path == path.resolve() and not path.is_symlink() and not path.exists(),
           f"{path}: choose a new path without links")
    for folder, _ in registered:
        ensure(not paths_overlap(path, folder), f"{path}: overlaps {folder}")
    return path


def path_risk(path):
    """Check resolved ancestors, including platform aliases on case-insensitive disks."""
    if not path.is_absolute() or ".." in path.parts or path != path.resolve():
        return "unknown"
    roots = [Path.home()/".codex/worktrees", Path(tempfile.gettempdir()),
             Path("/tmp"), Path("/var/tmp")]
    if os.getenv("CODEX_HOME"):
        roots.append(Path(os.environ["CODEX_HOME"])/"worktrees")
    roots.extend(Path(os.environ[k]) for k in ("TEMP", "TMP", "TMPDIR") if os.getenv(k))
    extra = os.getenv("DEVFLOW_RECYCLE_ROOTS")
    if extra:
        roots.extend(Path(p) for p in extra.split(os.pathsep))
    for base in roots:
        if not base.is_absolute():
            return "unknown"
        resolved = base.resolve()
        if paths_overlap(path, resolved):
            return "recyclable"
        if resolved.exists() and any(p.exists() and p.samefile(resolved)
                                     for p in (path, *path.parents)):
            return "recyclable"
    return "persistent"


def directory_id(path):
    info = path.lstat()
    return info.st_dev, info.st_ino


def inside_repository(path):
    for folder in (path, *path.parents):
        dot = folder/".git"
        if dot.is_symlink() or dot.exists():
            return True
        if (folder/"HEAD").is_file() and (folder/"objects").is_dir() and (folder/"refs").is_dir():
            return True
    return False


class Workspace:
    path_risk = staticmethod(path_risk)

    def __init__(self, args, root, *, archived=None):
        self.iso = sys.modules[__name__]
        self.effective = getattr(args, "effective", None)
        self.binding = None
        key = args.change
        if not re.fullmatch("[a-z0-9][a-z0-9-]*", key or ""):
            raise ValueError("invalid change")
        self.key, self.root = key, root
        self.change = archived or (args.change_root or root).resolve() / "openspec/changes" / key
        ensure(self.change.resolve() == self.change and self.change.is_dir(),
               f"{self.change}: specify original --change-root")
        ensure(Path(git(root, "rev-parse", "--show-toplevel")) == root, "use worktree root")
        self.common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        self.store = self.common / "devflow-isolation"
        ensure(not self.store.is_symlink(), f"unsafe index {self.store}")
        self.index = self.store / (key+".json")
        self.intent = self.store / (key+".pending")
        self.file = self.change / "isolation.json"
        self.registered = trees(root)
        self.repo = self.registered[0][0].name

    def read(self):
        ensure(not self.intent.exists(), f"{self.intent}: reconcile interrupted transaction")
        self.old = load(self.file)
        data = self.old if self.old is not None else dict(version=1, change=self.key, repos={})
        ensure(data.get("version") == 1 and data.get("change") == self.key and
               isinstance(data.get("repos"), dict), f"review {self.file}")
        self.data = json.loads(json.dumps(data))
        self.record = self.data["repos"].setdefault(self.repo, dict(history=[], exports=[], attempts=[]))
        if not isinstance(self.record, dict) or not all(
                isinstance(self.record.get(k), list) and all(isinstance(x, dict) for x in self.record[k])
                for k in ("history", "exports", "attempts")):
            raise ValueError("check isolation record")
        history = self.record["history"]
        self.binding = history[-1] if history else None
        self.pointer = load(self.index)
        ensure(self.binding == self.pointer and (not history or self.binding),
               f"{self.file}: reconcile with {self.index}")
        if self.binding:
            ensure(self.binding["change"] == self.key and self.binding["repo"] == self.repo and
                   self.binding["branch"] == f"codex/{self.key}-{len(history)}" and
                   self.binding["common"] == str(self.common) and
                   self.binding["changeRoot"] == str(self.change) and
                   self.binding["generation"] == len(history), f"{self.file}: binding mismatch")

    def refresh(self):
        self.registered = trees(self.root)
        self.read()

    def observe(self):
        if self.intent.exists():
            return "pending"
        if not self.binding:
            return "unbound"
        path = Path(self.binding["path"])
        branch = "refs/heads/"+self.binding["branch"]
        if path.resolve() != path or not path.is_absolute():
            return "conflict"
        if not path.exists() and not any(p == path or ref == branch for p, ref in self.registered):
            return "missing"
        try:
            self.verify(primary=True, guard=False)
        except (Blocked, OSError):
            return "conflict"
        return "ready"

    def item(self, state=None):
        state = state or self.observe()
        b = self.binding or {}
        risk = self.path_risk(Path(b["path"])) if b.get("path") else "none"
        progress = progress_module().observe(self) if state in ("ready","missing","unbound") else dict(
            state="unknown", head=None, reviewed=None, savedAt=None, checkpoint=None,
            staged=None, unstaged=None, untracked=None, uncovered=["unverified"])
        blocked = state in ("conflict","pending")
        return dict(change=self.key, repo=self.repo, generation=b.get("generation"),
                    workspace=state, progress=progress, effective=self.effective,
                    risk=risk, basis=[], disposition="blocked" if blocked else
                    "restore" if state=="missing" else "retain",
                    next="review" if blocked else "restore" if state=="missing" else
                    "acknowledge" if progress["state"]=="pending" else "start" if not b else "inspect")

    def verify(self, primary=False, guard=True):
        b = self.binding
        ensure(b, f"{self.key}: no binding, verify original workspace")
        path = Path(b["path"])
        ref = "refs/heads/"+b["branch"]
        matches = [row for row in self.registered if row[0] == path or row[1] == ref]
        ensure(matches == [(path, ref)] and path.resolve() == path and path.is_dir(),
               f"{path}: restore original worktree and branch {ref}")
        ensure(self.root == path or (primary and self.root == self.registered[0][0]),
               f"switch to {path}")
        ensure(Path(git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")) == self.common
               and git(path, "symbolic-ref", "HEAD") == ref and
               git(path, "rev-parse", "--show-toplevel") == str(path), f"{path}: wrong repository")
        git(path, "merge-base", "--is-ancestor", object_id(b["base"]), "HEAD")
        if guard:
            progress_module().guard(self)
        return b

    def handoff_pending(self):
        b = self.binding or {}
        if not b.get("handoff"):
            return False
        path = Path(b["path"])
        if not path.is_dir():
            return True
        head = git(path, "rev-parse", "HEAD")
        diff = raw(path, "diff", "--no-ext-diff", "--no-textconv", "--binary",
                   "--full-index", b["base"], head)
        prefix = (f"reviewed {self.repo} {b['generation']} {head} {sha(diff)} "
                  f"handoff {b['handoff']} ")
        review = self.change/"review.md"
        return not (diff and review.is_file() and not review.is_symlink() and
                    any(line.startswith(prefix) and line[len(prefix):].strip()
                        for line in review.read_text().splitlines()))

    def require_handoff(self):
        ensure(not self.handoff_pending(), "verify untransferred edits in the previous workspace")

    def observe_identity(self):
        self.verify(primary=True)
        path = Path(self.binding["path"])
        return (dict(self.binding), directory_id(path), git(path, "rev-parse", "HEAD"))

    def recheck(self, identity):
        self.refresh()
        ensure(self.observe_identity() == identity, "worktree or HEAD changed during operation")

    def default_path(self, generation):
        token = sha(json.dumps([str(self.change), str(self.common), self.key, generation]).encode())
        return Path.home()/".devflow/worktrees"/token[:24]/self.repo

    def create(self, args):
        base = object_id(args.base)
        if not args.path:
            generation = args.generation + 1 if args.action == "replace" and args.generation else 1
            args.path = self.default_path(generation)
        if args.action == "replace":
            ensure(self.binding and args.reason and args.reason.strip() and
                   args.reason in (self.change/"review.md").read_text(), "record migration decision")
            if args.generation == self.binding["generation"]:
                self.verify(primary=True)
                self.require_handoff()
                return self.add(args, base)
            ensure(args.generation == self.binding["generation"]-1 and
                   self.binding.get("reason") == args.reason, "stale generation")
        if self.binding:
            ensure(str(args.path) == self.binding["path"] and base == self.binding["base"],
                   "different request, check workspace status")
            return self.verify(primary=True)
        return self.add(args, base)

    def new_path(self, requested, persistent=False):
        reserved = list(self.registered)
        reserved.append((self.change.parents[2], None))
        for index in self.store.glob("*.json"):
            b = load(index)
            file = Path(b["changeRoot"])/"isolation.json"
            data = load(file)
            ensure(data, f"{file}: finish archive release or restore evidence")
            record = data["repos"][self.repo]
            ensure(record["history"][-1] == b, f"reconcile {index}")
            reserved.extend((Path(run["path"]), None)
                            for run in record["exports"] + record["history"])
        for pattern in ("devflow-runs/*.json", "devflow-releases/*/plans/*.json",
                        "devflow-releases/*/runs/*.json"):
            for file in self.common.glob(pattern):
                ensure(file.resolve() == file, "verify runtime records")
                reserved.append((Path(load(file)["path"]), None))
        path = destination(requested, reserved)
        if persistent:
            ensure(path_risk(path) == "persistent" and not inside_repository(path),
                   f"{path}: choose a persistent directory outside repositories and cleanup roots")
        return path

    def add(self, args, base):
        ensure(self.root == self.registered[0][0], "create worktrees from the primary root")
        path = self.new_path(args.path, persistent=True)
        ensure(git(self.root, "rev-parse", "--verify", base+"^{commit}") == base, "invalid base")
        generation = len(self.record["history"])+1
        branch = f"codex/{self.key}-{generation}"
        ensure(not git(self.root, "branch", "--list", branch), f"branch occupied: {branch}")
        binding = dict(repo=self.repo, change=self.key, generation=generation, base=base,
                       path=str(path), branch=branch, common=str(self.common), changeRoot=str(self.change))
        if getattr(args, "selection", None):
            binding["selection"] = args.selection
        if args.action == "replace":
            binding["reason"] = args.reason
        transfer = source = None
        if self.binding:
            observed = progress_module().observe(self)
            source = progress_module().observation_digest(self)
            if observed["state"] == "protected" and observed["head"] == base:
                transfer = observed["checkpoint"]
            elif observed["state"] != "clean":
                # A new checkout cannot prove transfer of a dirty index or working files.
                binding["handoff"] = digest_record([self.binding, source])
        original = self.old
        expected = json.loads(json.dumps(self.data))
        expected["repos"][self.repo]["history"].append(binding)
        intent = dict(version=2, binding=binding, previous=self.pointer, action=args.action,
                      before=digest_record(original), after=digest_record(expected),
                      transfer=transfer, source=source, identity=None)
        save(self.intent, intent)
        ensure(path_risk(path) == "persistent" and not path.exists(),
               "workspace location changed before creation")
        git(self.root, "worktree", "add", "-b", branch, str(path), base)
        created = dict(intent, identity=list(directory_id(path)))
        save(self.intent, created, intent)
        return self.resume_create(args)

    def resume_create(self, args):
        """Finish only the original creation. No new branch or destructive repair on retry."""
        op = load(self.intent)
        ensure(op and op.get("version") == 2 and op.get("identity") and
               op.get("action") == args.action, "inspect the interrupted workspace transaction")
        binding, old = op["binding"], op["previous"]
        path, gen = Path(binding["path"]), binding["generation"]
        ensure(self.root == self.registered[0][0] and self.change == Path(binding["changeRoot"])
               and binding["common"] == str(self.common) and binding["repo"] == self.repo
               and binding["change"] == self.key and binding["branch"] == f"codex/{self.key}-{gen}"
               and binding["base"] == object_id(args.base)
               and path == (args.path or self.default_path(gen))
               and binding.get("selection") == getattr(args, "selection", None)
               and path_risk(path) == "persistent" and path.is_dir()
               and op["identity"] == list(directory_id(path)), "verify original create request and directory")
        if args.action == "replace":
            ensure(old and gen == old["generation"] + 1 and args.generation == gen-1
                   and args.reason == binding["reason"] and args.reason in (self.change/"review.md").read_text(),
                   "verify previous generation and replacement decision")
        else:
            ensure(gen == 1 and old is None, "verify first generation")
        self.registered = trees(self.root)
        current = load(self.file)
        pointer = load(self.index)
        ensure(digest_record(current) in (op["before"], op["after"]) and pointer in (old, binding),
               "workspace evidence changed, reconcile the original operation")
        self.binding = binding
        self.verify(primary=True, guard=False)
        ensure(git(path, "rev-parse", "HEAD") == binding["base"], "creation HEAD changed")
        if old:
            self.binding = old
            self.verify(primary=True)
            ensure(progress_module().observation_digest(self) == op["source"],
                   "original progress changed, verify transfer")
            if op["transfer"]:
                ensure(progress_module().observe(self)["checkpoint"] == op["transfer"],
                       "progress selection changed")
            self.binding = binding
        if op["transfer"]:
            progress_module().handoff(self, old)
        ensure(path_risk(path) == "persistent" and list(directory_id(path)) == op["identity"],
               "verify retention at the final location")
        if digest_record(current) == op["before"]:
            after = json.loads(json.dumps(current)) if current else dict(version=1, change=self.key, repos={})
            record = after["repos"].setdefault(self.repo, dict(history=[], exports=[], attempts=[]))
            record["history"].append(binding)
            ensure(digest_record(after) == op["after"], "verify planned history")
            save(self.file, after, current)
        if pointer != binding:
            save(self.index, binding, old)
        ensure(load(self.index) == binding and digest_record(load(self.file)) == op["after"]
               and load(self.intent) == op, "verify completed registration")
        self.intent.unlink()
        return binding


def digest_record(data):
    return sha(json.dumps(data, sort_keys=True).encode())


def _status(ws):
    try:
        ws.refresh()
    except Blocked as exc:
        return dict(allowed=False, missing=[str(exc)],
                    item=ws.item("pending" if ws.intent.exists() else "conflict"))
    item = ws.item()
    result = dict(ws.binding or {}, item=item, runs=run_status(ws))
    try:
        result.update(progress_module().status_details(ws))
        ws.verify(primary=True)
        if ws.handoff_pending():
            item["next"] = "verify-handoff"
            item["progress"]["state"] = "pending"
            item["progress"]["uncovered"].append("previous-generation")
    except Blocked as exc:
        result.update(allowed=False, missing=[str(exc)])
    return result


def execute(args, root):
    if args.command == "workspace" and args.action == "release":
        return release(args, root)
    ws = Workspace(args, root)
    if args.command == "workspace" and args.action == "status":
        return _status(ws)
    if args.command == "workspace" and args.action in ("protect", "restore", "acknowledge"):
        ensure(ws.store.is_dir(), "verify workspace binding")
        with lock(ws.common), lock(ws.store), lock(ws.change):
            ws.refresh()
            ensure(ws.binding and ws.binding["generation"] == args.generation,
                   "verify current workspace generation")
            return progress_module().execute(ws, args)
    if args.command == "workspace" and args.action in ("start", "replace"):
        ensure(root == ws.registered[0][0], "create worktrees from the primary root")
        if (args.action == "start" and (args.generation is not None or args.reason is not None)
                or args.action == "replace" and not args.generation):
            raise ValueError("verify workspace creation options")
        with lock(ws.common):
            ws.store.mkdir(exist_ok=True)
            with lock(ws.store), lock(ws.change):
                if ws.intent.exists():
                    ws.resume_create(args)
                else:
                    ws.refresh()
                    ws.create(args)
                return _status(ws)
    if args.command == "candidate":
        ws.read()
        c = candidate(ws)
        if args.action == "inspect":
            return c
        if args.action == "export":
            ensure(c["commit"] == args.commit, "candidate changed")
            reviewed(ws, c)
            return export(ws, c, args.path)
    raise ValueError("unknown action")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def candidate(ws):
    b = ws.verify()
    root = ws.root
    ensure(not raw(root, "status", "--porcelain=v1", "-z", "--untracked-files=all",
                   "--ignore-submodules=none"), f"{root}: review uncommitted changes")
    head = git(root, "rev-parse", "HEAD")
    base = b["base"]
    commits = git(root, "rev-list", base+".."+head).splitlines()
    ensure(commits, "no changes since base")
    for index in ws.store.glob("*.json"):
        if index == ws.index:
            continue
        other = load(index)
        ref = "refs/heads/"+other["branch"]
        foreign = git(root, "rev-list", ref, "--not", base, object_id(other["base"]))
        ensure(not set(commits).intersection(foreign.splitlines()), f"shared commits with {index}")
    ensure(not git(root, "rev-list", "--merges", base+".."+head), "review merge and replay selected changes")
    diff = raw(root, "diff", "--no-ext-diff", "--no-textconv", "--binary", "--full-index", base, head)
    ensure(diff, "empty candidate")
    return dict(binding=b, commit=head, tree=git(root, "rev-parse", head+"^{tree}"),
                commits=commits, digest=sha(diff), diff=diff.decode(errors="replace"))


def reviewed(ws, c):
    ws.require_handoff()
    token = f"reviewed {ws.repo} {ws.binding['generation']} {c['commit']} {c['digest']} "
    ensure(any(line.startswith(token) and line[len(token):].strip()
               for line in (ws.change/"review.md").read_text().splitlines()),
           "record source review: "+token+"<basis>")


def tree_entries(root, tree):
    entries = []
    for row in raw(root, "ls-tree", "-rz", tree).split(b"\0"):
        if not row:
            continue
        header, name = row.split(b"\t", 1)
        mode, kind, oid = header.split()
        relative = Path(name.decode())
        ensure(kind == b"blob" and mode in (b"100644", b"100755") and not relative.is_absolute()
               and not any(x.casefold() in (".git", "..") for x in relative.parts),
               f"unsupported tree entry: {relative}")
        entries.append((relative, mode, oid))
    return entries


def matches_export(root, tree, path):
    """Recheck raw bytes and executable bits without filters or index writes."""
    try:
        if not path.is_dir() or path.resolve() != path:
            return False
        remaining = {p.relative_to(path) for p in path.rglob("*")
                     if p.is_symlink() or not p.is_dir()}
        for relative, mode, oid in tree_entries(root, tree):
            p = path/relative
            if (relative not in remaining or p.resolve() != p or not p.is_file() or
                    bool(p.stat().st_mode & 0o111) != (mode == b"100755")):
                return False
            h = hashlib.new("sha1" if len(oid) == 40 else "sha256")
            h.update(f"blob {p.stat().st_size}\0".encode())
            with p.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024*1024), b""):
                    h.update(chunk)
            if h.hexdigest().encode() != oid:
                return False
            remaining.remove(relative)
        return not remaining
    except (OSError, Blocked, ValueError):
        return False


def reserve_run(ws, path, purpose, commit, tree):
    directory = ws.common/"devflow-runs"
    ensure(directory.resolve() == directory, "verify run storage")
    directory.mkdir(exist_ok=True)
    file = directory/(sha(os.fsencode(path))+".json")
    save(file, dict(change=ws.key, repo=ws.repo, path=str(path), purpose=purpose,
                    commit=commit, tree=tree, complete=False))
    return file


def finish_run(file):
    record = load(file)
    save(file, dict(record, complete=True), record)


def run_status(ws):
    runs = []
    for file in sorted((ws.common/"devflow-runs").glob("*.json")):
        ensure(file.resolve() == file, "verify run storage")
        row = load(file)
        if row.get("releaseId") or row["change"] != ws.key or row["repo"] != ws.repo:
            continue
        reasons = []
        if not row["complete"]:
            reasons.append("incomplete")
        if not matches_export(ws.root, row["tree"], Path(row["path"])):
            reasons.append("unverified-content")
        if any(entry["path"] == row["path"] for entry in ws.record["exports"]):
            reasons.append("retained-evidence")
        runs.append(dict(id=file.stem, purpose=row["purpose"], eligible=not reasons,
                         reasons=reasons))
    return runs


def extract(root, tree, path):
    entries = tree_entries(root, tree)
    path.mkdir(parents=True, exist_ok=False)
    with subprocess.Popen(["git", "--no-replace-objects", "-C", root, "cat-file", "--batch"],
                          env=git_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            for name, mode, oid in entries:
                proc.stdin.write(oid+b"\n")
                proc.stdin.flush()
                header = proc.stdout.readline().split()
                ensure(header[:2] == [oid, b"blob"], "missing git object")
                target = path/name
                target.parent.mkdir(exist_ok=True, parents=True)
                ensure(target.resolve() == target, f"unsafe output path {target}")
                with target.open("xb") as out:
                    size = int(header[2])
                    while size:
                        chunk = proc.stdout.read(min(size, 1024*1024))
                        ensure(chunk, "short git object")
                        out.write(chunk)
                        size -= len(chunk)
                ensure(proc.stdout.read(1) == b"\n", "invalid git object boundary")
                target.chmod(0o755 if mode == b"100755" else 0o644)
        finally:
            proc.stdin.close()
    ensure(proc.returncode == 0, "failed to extract snapshot")


def export(ws, c, path):
    with lock(ws.common), lock(ws.store), lock(ws.change):
        ws.refresh()
        ensure(c == candidate(ws), "candidate changed")
        reviewed(ws, c)
        identity = ws.observe_identity()
        path = ws.new_path(path)
        reservation = reserve_run(ws, path, "unknown", c["commit"], c["tree"])
        extract(ws.root, c["tree"], path)
        ws.recheck(identity)
        ensure(c == candidate(ws) and matches_export(ws.root, c["tree"], path),
               "candidate or exported content changed")
        reviewed(ws, c)
        run = dict(commit=c["commit"], tree=c["tree"], digest=c["digest"],
                   generation=ws.binding["generation"], path=str(path),
                   run=len(ws.record["exports"])+1)
        ws.record["exports"].append(run)
        finish_run(reservation)
        save(ws.file, ws.data, ws.old)
        return run


def for_check(args, root, change):
    if args.action == "td":
        return None
    parallel = any(p.is_dir() and p.name not in (change.name, "archive")
                   for p in change.parent.iterdir())
    if not (root/".git").exists():
        ensure(not parallel and not (change/"isolation.json").exists(), "use a bound Git root")
        return None
    ws = Workspace(args, root)
    occupied = ws.store.exists() and any(ws.store.glob("*.json"))
    interrupted = ws.store.exists() and any(ws.store.glob("*.pending"))
    if not (parallel or occupied or interrupted or ws.file.exists()):
        return None
    ws.read()
    ws.verify()
    if args.action != "coding":
        ws.c = candidate(ws)
        reviewed(ws, ws.c)
    return ws


def version(ws, delivery):
    c = ws.c
    ensure(delivery.get("commit") == c["commit"], "retest changed candidate")
    if delivery.get("environment") != "documentation":
        runs = {}
        for run in ws.record["exports"]:
            if (run["commit"], run["tree"], run["digest"], run["generation"]) == (
                    c["commit"], c["tree"], c["digest"], ws.binding["generation"]):
                runs[run["run"]] = run
        test, build = delivery.get("testRun"), delivery.get("buildRun")
        ensure(type(test) is int and type(build) is int and test != build and
               test in runs and build in runs and delivery.get("result") == "pass" and
               all(isinstance(delivery.get(k), str) and delivery[k].strip()
                   for k in ("testCommand", "buildCommand", "dependencyLock")),
               "record separate verified test and build runs")
        ws.build = Path(runs[build]["path"])
    return [ws.binding, c["commit"], c["tree"], c["digest"],
            delivery.get("testRun"), delivery.get("testCommand"), delivery.get("dependencyLock")]


def production(ws, delivery):
    name = delivery.get("file")
    ensure(isinstance(name, str) and name and not Path(name).is_absolute() and
           ".." not in Path(name).parts, "record relative artifact file")
    file = ws.build/name
    ensure(file.resolve() == file and file.is_file(), f"check artifact {file}")
    digest = hashlib.sha256()
    with file.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b""):
            digest.update(chunk)
    ensure(digest.hexdigest() == delivery.get("artifact"), "artifact digest mismatch")
    return {k:delivery.get(k) for k in ("buildRun", "file", "buildCommand", "base", "attempt", "guard")}


def baseline(ws, args, delivery):
    if delivery.get("environment") == "documentation":
        ensure(args.action != "production", "documentation cannot enter production")
        if args.action == "archive":
            ensure(delivery.get("reason") and delivery.get("status") == "success",
                   "record documentation delivery reason and result")
        return
    if args.action != "archive":
        ensure(args.observed_base == delivery.get("base") == ws.binding["base"],
               "unknown or changed baseline: verify dependencies, replace and retest")
    if args.action in ("production", "archive"):
        ensure(delivery.get("guard") in ("cas", "mutex"), "require deployment guard: cas or mutex")
        ensure(isinstance(delivery.get("attempt"), str) and delivery["attempt"].strip(),
               "record unique attempt ID")


def receipts(ws, action, delivery):
    if delivery.get("environment") == "documentation":
        return
    seen = {}
    last = None
    for item in ws.record["attempts"]:
        key = item["attempt"]
        ensure(key and item.get("receipt"), "missing deployment receipt")
        if key in seen:
            ensure(item == last, "out-of-order or conflicting receipt")
        seen[key] = last = item
    if action == "production":
        ensure(delivery["attempt"] not in seen, "attempt already recorded, inspect result")
        if last and (last.get("status") != "success" or last.get("smoke") != "pass"):
            ensure(last.get("recovery"), "verify previous failed deployment before retry")
    if action == "archive":
        ensure(last == delivery and last is not None, "verify latest deployment receipt")


def evidence(change):
    files = {}
    for p in sorted(change.rglob("*")):
        ensure(not p.is_symlink(), f"unsafe evidence {p}")
        if p.is_file() and p.name != ".openspec.yaml" and p != change/"archive-seals.json":
            files[str(p.relative_to(change))] = sha(p.read_bytes())
    return sha(json.dumps(files, sort_keys=True).encode())


def seal(ws, checked):
    with lock(ws.store), lock(ws.change):
        ws.verify(primary=True)
        ws.require_handoff()
        ensure(checked == evidence(ws.change) and ws.old == load(ws.file)
               and ws.binding == load(ws.index), "evidence changed, repeat archive checks")
        file = ws.change/"archive-seals.json"
        previous = load(file)
        seals = dict(previous or {})
        seals[ws.repo] = checked
        save(file, seals, previous)
        return set(ws.data["repos"]) == set(seals) and set(seals.values()) == {checked}


def release(args, root):
    key = args.change or ""
    if not re.fullmatch("[a-z0-9][a-z0-9-]*", key) or not args.path:
        raise ValueError("change and archived path required")
    changes = (args.change_root or root).resolve()/"openspec/changes"
    path = args.path.absolute()
    ensure(path.parent == changes/"archive" and path.is_dir() and path.resolve() == path and
           path.name.endswith("-"+key) and not (changes/key).exists(), "verify completed archive")
    store = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))/"devflow-isolation"
    ensure(store.resolve() == store and store.is_dir(), "verify isolation store")
    repo = trees(root)[0][0].name
    index = store/(key+".json")
    with lock(store.parent), lock(store), lock(path):
        data = load(path/"isolation.json", {})
        seals = load(path/"archive-seals.json", {})
        ensure(data.get("change") == key and set(data["repos"]) == set(seals)
               and set(seals.values()) == {evidence(path)}, "repeat all repository archive checks")
        binding = data["repos"][repo]["history"][-1]
        ensure(binding["common"] == str(store.parent) and binding["changeRoot"] == str(changes/key)
               and not (store/(key+".pending")).exists(), "wrong repository or interrupted transaction")
        if index.exists():
            ensure(load(index) == binding, "wrong archived binding")
            # The specification directory has moved. Check the original binding directly.
            ws = Workspace(args, root, archived=path)
            ws.binding = binding
            ws.verify(primary=True)
            ws.require_handoff()
            index.unlink()
        return dict(released=key, repo=repo)
