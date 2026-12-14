"""Repository-local installation. Never import code from a fetched snapshot."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import subprocess
import tempfile

OFFICIAL = "https://github.com/agoXQ/AiNativeDevFlow.git"
LOCK = ".devflow/lock.yaml"
RULES = "AGENTS.md"
CONFIG = "openspec/config.yaml"
BEGIN = b"<!-- devflow:begin -->"
END = b"<!-- devflow:end -->"
ISOLATION = "scripts/isolation.py"
LEGACY_ISOLATION = ".agents/skills/devflow-coding/scripts/isolation.py"
FIXED = {ISOLATION, RULES, "FLOW.md", "scripts/devflow.py", "scripts/installer.py", "review-template.md"}
DEPS = ".devflow/requirements.txt"
SCHEMA = "openspec/schemas/devflow/"
PREFIXES = (SCHEMA,) + tuple(".agents/skills/devflow-" + s + "/" for s in "prd td coding test deploy".split())
REQUIRED = (FIXED - {ISOLATION}) | {DEPS, SCHEMA+"schema.yaml"} | {p+"SKILL.md" for p in PREFIXES[1:]}


class Problem(Exception):
    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code


def git(root, *args, remote=False):
    try:
        result = subprocess.run(["git", "-C", root, *args], env=dict(os.environ,
            GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0"), timeout=90,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
        return result.stdout
    except (subprocess.SubprocessError, OSError):
        if remote:
            raise Problem("Git fetch failed. Check authentication, connectivity and version.", 4) from None
        raise Problem("Check Git installation and repository root") from None


def source(value):
    if re.fullmatch(r"(?:https://|ssh://(?:[\w.-]+@)?)[\w.-]+(?::\d+)?/[\w./-]+", value):
        return value, value
    if re.fullmatch(r"[\w.-]+@[\w.-]+:[\w./-]+", value):
        return value, value
    if not value.startswith("-") and ":" not in value and value and Path(value).is_dir():
        return str(Path(value).resolve()), "local"
    raise Problem("Use HTTPS, SSH or a local repository without embedded secrets")


def allowed(name):
    return (name in FIXED or name == DEPS or name.startswith(PREFIXES)) and all(
        re.fullmatch(r"[\w.-]+", x) and x.lower() not in (".", "..", ".git")
        for x in name.split("/"))


def snapshot(location, revision):
    ref = "HEAD"
    if revision is not None:
        if re.fullmatch(r"[a-f0-9]{40}", revision):
            ref = revision
        elif re.fullmatch(r"[\w][\w./-]*", revision) and ".." not in revision:
            ref = "refs/tags/" + revision
        else:
            raise Problem("Use a full commit ID or an exact tag")
    with tempfile.TemporaryDirectory() as tmp:
        def run(*args):
            return git(tmp, *args, remote=True)
        run("init", "-q", "--bare")
        run("fetch", "--quiet", "--depth=1", "--no-tags", "--no-recurse-submodules", "--", location, ref)
        commit = run("rev-parse", "--verify", "FETCH_HEAD^{commit}").decode().strip()
        blobs, paths = {}, set()
        for line in run("ls-tree", "-rz", commit).split(b"\0"):
            if not line:
                continue
            header, raw = line.split(b"\t", 1)
            name = raw.decode()
            if name == "requirements.txt":
                name = DEPS
            elif name not in FIXED and not name.startswith(PREFIXES):
                continue
            if not allowed(name) or name.casefold() in paths or not header.startswith(b"100644 blob "):
                raise Problem("Invalid managed source file", 4)
            paths.add(name.casefold())
            blobs[name] = run("cat-file", "blob", header.split()[-1])
        if b"import isolation" in blobs.get("scripts/devflow.py", b"") and ISOLATION not in blobs:
            raise Problem("Missing isolation module", 4)
        if LEGACY_ISOLATION in blobs and blobs[LEGACY_ISOLATION] != blobs.get(ISOLATION):
            raise Problem("Isolation compatibility copy differs from source", 4)
        if REQUIRED - blobs.keys():
            raise Problem("Selected commit lacks required framework files", 4)
        return commit, blobs


def read(root, name):
    path = root
    for part in name.split("/"):
        path = path/part
        if path.is_symlink():
            raise Problem("Linked path: " + name, 3)
    if not path.exists():
        return None
    if not path.is_file():
        raise Problem("Not a regular file: " + name, 3)
    return path.read_bytes(), path.stat().st_mode & 0o777


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def load_lock(raw, flow):
    if raw is None:
        return None
    value = flow.yaml.load(raw[0], flow.Loader)
    if not isinstance(value, dict) or set(value) != {"version","source","commit","entries"}:
        raise Problem("Malformed lock")
    if type(value["version"]) is not int or value["version"] != 1 or not re.fullmatch("[0-9a-f]{40}", value["commit"]):
        raise Problem("Unknown lock format or invalid commit")
    remote = value["source"]
    if remote is not None and source(remote)[1] == "local":
        raise Problem("Invalid lock source")
    entries = value["entries"]
    if not isinstance(entries, dict) or REQUIRED - entries.keys():
        raise Problem("Incomplete lock")
    for name, entry in entries.items():
        if (not allowed(name) or not isinstance(entry, dict)
                or entry.get("kind") != ("section" if name == RULES else "file")
                or not re.fullmatch("[0-9a-f]{64}", entry.get("sha256", ""))
                or entry.get("executable") is not False):
            raise Problem("Invalid managed entry")
    return value


def section(content):
    if not content.count(BEGIN) and not content.count(END):
        return None
    if content.count(BEGIN) != 1 or content.count(END) != 1 or content.index(END) < content.index(BEGIN):
        raise Problem("Conflicting markers in AGENTS.md", 3)
    return content[content.index(BEGIN):content.index(END)+len(END)]


def metadata(name, data):
    return {"kind": "section" if name == RULES else "file",
            "sha256": fingerprint(data), "executable": False}


def matches(name, state, entry):
    if state is None:
        return False
    data, mode = state
    if name == RULES:
        data = section(data)
    return data is not None and not mode & 0o111 and metadata(name, data) == entry


def configure(state, flow, out):
    data = state[0] if state else b""
    cfg = flow.yaml.load(data, flow.Loader)
    if cfg is None:
        cfg = {}
    if isinstance(cfg, dict) and "schema" in cfg:
        if cfg["schema"] != "devflow":
            out["diagnostics"].append("Existing schema preserved. Select --schema devflow explicitly.")
        return data
    merged = data + (b"\n" if data and not data.endswith(b"\n") else b"") + b"schema: devflow\n"
    if not isinstance(cfg, dict) or flow.yaml.load(merged, flow.Loader) != dict(cfg, schema="devflow"):
        raise Problem("Cannot safely merge openspec/config.yaml", 3)
    return merged


def plan(root, old, lock_state, commit, blobs, remote, locked, flow, out):
    entries = old["entries"] if old else {}
    before, changes, updated = {LOCK: lock_state}, {}, {}
    for name in sorted(entries.keys() | blobs.keys()):
        state = before[name] = read(root, name)
        data, mode = state or (b"", 0o644)
        payload = blobs.get(name)
        target = payload
        if name == RULES:
            previous = section(data)
            newline = b"\r\n" if b"\r\n" in data else b"\n"
            payload = newline.join([BEGIN, newline.join(payload.splitlines()), END])
            target = data.replace(previous, payload) if previous else data + (newline if data else b"") + payload + newline
            if previous and not old:
                out["conflicts"].append(name)
                continue
        if payload is not None:
            updated[name] = metadata(name, payload)
        if name in entries:
            if not matches(name, state, entries[name]):
                if not (locked and (not state or name == RULES and previous is None)):
                    out["conflicts"].append(name)
                    continue
        elif state and name != RULES:
            out["conflicts"].append(name)
            continue
        if target != data or state is None:
            changes[name] = None if target is None else (target, mode)
    if locked:
        if updated != entries:
            raise Problem("Snapshot does not match lock", 3)
    else:
        state = before[CONFIG] = read(root, CONFIG)
        config = configure(state, flow, out)
        if not state or state[0] != config:
            changes[CONFIG] = config, state[1] if state else 0o644
        preference = remote if remote != "local" else (old or {}).get("source")
        value = dict(version=1, source=preference, commit=commit, entries=updated)
        raw = flow.yaml.safe_dump(value, sort_keys=True).encode()
        if not lock_state or lock_state[0] != raw:
            changes[LOCK] = raw, lock_state[1] if lock_state else 0o644
    out["changes"] = {k: "delete" if v is None else "update" if before[k] else "create"
                      for k,v in changes.items()}
    return before, changes


def replace(path, state):
    if state is None:
        path.unlink()
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(state[0])
            stream.close()
            temp.chmod(state[1])
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def apply(root, journal, before, changes, verify):
    try:
        journal.mkdir(mode=0o700)
    except FileExistsError:
        raise Problem("Unfinished transaction. Review Git devflow-active backups.", 6)
    written, created = [], []
    try:
        for name, state in before.items():
            if read(root, name) != state:
                raise Problem("Plan expired: " + name, 3)
        log = {}
        for n, name in enumerate(changes):
            state = before[name]
            log[name] = None
            if state:
                (journal/str(n)).write_bytes(state[0])
                log[name] = [n, state[1]]
        (journal/"before.json").write_text(json.dumps(log))
        for name in changes:
            if name == LOCK:
                continue
            path = root/name
            if read(root, name) != before[name]:
                raise Problem("Concurrent edit: " + name, 3)
            for parent in reversed(path.relative_to(root).parents):
                if not (root/parent).exists():
                    (root/parent).mkdir()
                    created.append(root/parent)
            replace(path, changes[name])
            written.append(name)
        verify()
        for name, state in before.items():
            expected = changes[name] if name in written else state
            if read(root, name) != expected:
                raise Problem("Concurrent edit: " + name, 3)
        if LOCK in changes:
            (root/LOCK).parent.mkdir(exist_ok=True)
            replace(root/LOCK, changes[LOCK])
            written.append(LOCK)
    except (Exception, KeyboardInterrupt) as exc:
        failed = []
        for name in reversed(written):
            try:
                if read(root, name) != changes[name]:
                    raise OSError()
                replace(root/name, before[name])
                if read(root, name) != before[name]:
                    raise OSError()
            except (OSError, Problem):
                failed.append(name)
        for folder in reversed(created):
            try:
                folder.rmdir()
            except OSError:
                pass
        if failed:
            raise Problem("Review Git devflow-active backups for " + ", ".join(failed), 6)
        shutil.rmtree(journal)
        if isinstance(exc, Problem) and exc.code == 3:
            raise
        raise Problem("Write or validation failed. Prior state restored.", 5) from None
    shutil.rmtree(journal)


def validate(root, flow):
    flow.inspect(root)
    config = read(root, CONFIG)
    if not config:
        raise Problem("Missing openspec/config.yaml")
    settings = flow.yaml.load(config[0], flow.Loader)
    if not isinstance(settings, dict) or not isinstance(settings.get("schema"), str):
        raise Problem("Invalid openspec/config.yaml")
    schema = flow.yaml.load(read(root, SCHEMA+"schema.yaml")[0], flow.Loader)
    if schema["name"] != "devflow" or not schema["artifacts"]:
        raise Problem("Invalid schema")
    for item in schema["artifacts"]:
        name = item["template"]
        if not re.fullmatch(r"[\w.-]+\.md", name) or not read(root, SCHEMA+"templates/"+name):
            raise Problem("Missing template")


def active(root):
    folder = root/"openspec/changes"
    store = root/git(root, "rev-parse", "--git-common-dir").decode().strip()/"devflow-isolation"
    names = {p.name for p in folder.iterdir() if p.is_dir() and p.name != "archive"} if folder.is_dir() else set()
    if store.is_dir():
        names.update(p.stem for p in store.iterdir() if p.suffix in (".pending", ".json"))
    return sorted(names)


def execute(args, out):
    if sys.version_info < (3, 9):
        raise Problem("Requires Python 3.9 or later")
    for module in ("git", "openspec"):
        if not shutil.which(module):
            out["diagnostics"].append("Missing " + module)
    try:
        import yaml
        if not yaml.__version__.startswith("6."):
            raise Problem("Requires PyYAML 6.x")
    except ImportError:
        raise Problem("Missing PyYAML 6.x")
    import devflow as flow
    root = args.root.resolve(strict=True)
    if Path(git(root, "rev-parse", "--show-toplevel").decode().strip()).resolve() != root:
        raise Problem("Use the Git worktree root")
    journal = root/git(root, "rev-parse", "--git-path", "devflow-active").decode().strip()
    raw = read(root, LOCK)
    old = load_lock(raw, flow)
    if old:
        out.update(source=old["source"] or "local", **{"from": old["commit"]})
    elif args.command != "init" or args.locked:
        raise Problem("Missing lock. Run devflow init")
    if args.command == "version":
        out.update(version=1, commit=old["commit"])
        return
    if journal.exists():
        raise Problem("Inspect git rev-parse --git-path devflow-active for unfinished transaction", 6)
    if args.command == "doctor":
        for name, entry in old["entries"].items():
            state = read(root, name)
            if not matches(name, state, entry):
                out["diagnostics"].append(("Modified: " if state else "Missing: ") + name)
        if out["diagnostics"]:
            raise Problem("Check dependencies and installed files")
        validate(root, flow)
        out["diagnostics"].append("Git, PyYAML, OpenSpec, managed files, skills and schema OK")
        return
    if root == Path(__file__).resolve().parents[1] and not old:
        raise Problem("Choose a business repository")
    location, label = source(args.source or (old or {}).get("source") or OFFICIAL)
    if label == "local" and Path(location) == root:
        raise Problem("Source equals destination")
    out["source"] = label
    commit, blobs = snapshot(location, old["commit"] if args.locked else args.version)
    if args.locked and LEGACY_ISOLATION in old["entries"] and ISOLATION not in old["entries"]:
        blobs.pop(ISOLATION, None)
    out["to"] = commit
    before, changes = plan(root, old, raw, commit, blobs, label, args.locked, flow, out)
    switching = old and old["commit"] != commit
    if switching:
        out["blockers"] = active(root)
    def staged():
        return set(git(root, "diff", "--cached", "--name-only", "-z", "--").decode().split("\0"))
    pending = staged().intersection(changes)
    out["conflicts"].extend(sorted(pending))
    if pending or (out["conflicts"] and not args.locked) or out["blockers"]:
        raise Problem("Resolve conflicts or active changes first", 3)
    if not args.dry_run and changes:
        def verify():
            if (switching and active(root)) or staged().intersection(changes):
                raise Problem("Plan expired", 3)
            validate(root, flow)
        apply(root, journal, before, changes, verify)
    if out["conflicts"]:
        raise Problem("Local edits retained. Review conflicts.", 3)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        if "--json" in sys.argv:
            print(json.dumps({"status": "error", "diagnostics": ["Invalid arguments. Check --help and use --locked or --version separately."]}))
            self.exit(2)
        super().error(message)


def main():
    parser = Parser(prog="devflow")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ["init", "update", "version", "doctor", "inspect", "check"]:
        cmd = commands.add_parser(name)
        cmd.add_argument("--root", type=Path, default=Path("."))
        cmd.add_argument("--json", action="store_true")
        if name in ("init", "update"):
            cmd.add_argument("--source")
            cmd.add_argument("--dry-run", action="store_true")
            group = cmd.add_mutually_exclusive_group()
            group.add_argument("--version")
            group.add_argument("--locked", action="store_true")
    args = parser.parse_args()
    out = {"command": args.command, "source": None, "from": None, "to": None,
           "changes": {}, "conflicts": [], "blockers": [], "diagnostics": []}
    code = 0
    try:
        execute(args, out)
    except Problem as exc:
        code = exc.code
        out["diagnostics"].append(str(exc))
    except Exception:
        code = 2
        out["diagnostics"].append("Check lock, YAML, directory permissions and framework files")
    out["status"] = "error" if code else "ok"
    print(json.dumps(out, indent=None if args.json else 2, ensure_ascii=False))
    return code
