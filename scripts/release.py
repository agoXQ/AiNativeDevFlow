"""Local integration candidates. Remote observations and decisions come from the project."""
import copy
import hashlib
from pathlib import Path
import re
import subprocess
import uuid

if __package__:
    from .release_ledger import Ledger
else:
    from release_ledger import Ledger


def expect(value, message):
    if not value:
        raise ValueError(message)


def fields(obj, names, optional=""):
    required = set(names.split())
    expect(isinstance(obj, dict) and required <= obj.keys() <= required | set(optional.split()),
           "invalid fields: " + names)


def strings(obj, names):
    expect(isinstance(obj, dict), "expected object")
    for key in names.split():
        expect(isinstance(obj.get(key), str) and obj[key].strip(), "missing " + key)


def safe_file(path):
    expect(path.absolute() == path.resolve() and path.is_file(), "unsafe path")
    return path


def targets(iso, folder):
    file = folder/"releases/targets.json"
    iso.ensure(file.is_file(), f"{folder.name}: declare release targets in {file}")
    obj = iso.load(safe_file(file))
    fields(obj, "version targets")
    expect(type(obj["version"]) is int and obj["version"] == 1 and
           isinstance(obj["targets"], list) and obj["targets"], "check release targets")
    result = {}
    for t in obj["targets"]:
        names = "repoId repo ref environment targetId trigger"
        fields(t, names)
        strings(t, names)
        expect(t["trigger"] in ("manual", "on-merge") and t["ref"].startswith("refs/heads/")
               and t["environment"] != "documentation" and t["targetId"] not in result,
               "check release target")
        result[t["targetId"]] = t
    return result


def _published(iso, folder, tid, file, packet):
    marker = file.with_name(file.name.replace(".intent.", ".complete."))
    if marker.resolve() != marker:
        return False
    gates = iso.load(safe_file(folder/"gates.json"))
    intent = packet["intent"]
    repo = intent["target"]["repo"]
    pointer = gates["deliveries"].get(repo, {}).get("targets", {}).get(tid)
    return (pointer == dict(operationId=intent["operationId"], releaseId=intent["releaseId"],
                            digest=Ledger.packet_digest(iso, packet)) and iso.load(marker) == pointer)


def _run_holds(ws, ledger):
    """Do not allow cleanup when a target has an unresolved or unverified attempt."""
    rows = ledger.history()
    if ledger.pending(rows):
        return ["pending-operation"]
    known = {row["intent"]["operationId"]: row for row in rows}
    # A missing local log or member copy must never look like permission to clean.
    for path in (ws.change/"releases"/ledger.folder.name).glob("*/*.intent.json"):
        intent = ws.iso.load(safe_file(path))
        record = known.get(intent["operationId"])
        if (not record or record["intent"] != intent or ws.key not in intent["members"]
                or path.parent.name != intent["releaseId"]
                or path.name != ws.iso.sha(intent["operationId"].encode())+".intent.json"):
            return ["verify-operation"]
        outcome = record["outcome"]
        # The run belongs to every active participant in this operation. A
        # missing peer completion marker keeps the whole run on hold.
        for key in intent["members"]:
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", key):
                return ["verify-operation"]
            folder = ws.change.parent/key
            if not folder.exists() and not folder.is_symlink():
                continue  # A completed member can already be archived.
            member = folder/path.relative_to(ws.change)
            if ws.iso.load(safe_file(member)) != intent:
                return ["verify-operation"]
            if outcome["status"] == "not-executed":
                continue
            receipt = member.with_name(member.name.replace(".intent.", ".receipt."))
            packet = ws.iso.load(safe_file(receipt))
            if (packet != dict(intent=intent, outcome=outcome) or
                    outcome["status"] == "success"
                    and not _published(ws.iso, folder, ledger.target_id, member, packet)):
                return ["verify-receipt"]
        del known[intent["operationId"]]
    if any(ws.key in row["intent"]["members"] for row in known.values()):
        return ["verify-operation"]
    return []


def _integration_holds(ws, plan, row):
    iso = ws.iso
    path = Path(row["path"])
    if path.resolve() != path or not path.is_dir() or (path, None) not in ws.registered:
        return ["verify-worktree"]
    if iso.raw(path, "--no-optional-locks", "status", "--porcelain", "--ignored",
               "--untracked-files=all", "--ignore-submodules=none"):
        return ["unresolved-or-local-edits"]
    # Clean files alone don't establish that a reviewed, reproducible commit exists.
    frozen = iso.git(ws.root, "rev-parse", "--verify", "refs/devflow/integrations/"+plan)
    if (iso.git(path, "rev-parse", "HEAD") != frozen or
            iso.git(path, "show", "-s", "--format=%P", frozen).split() != [row["main"], row["source"]]):
        return ["verify-integration"]
    return []


def run_status(ws):
    """Read-only eligibility hints. Never remove an integration or a run."""
    iso = ws.iso
    result, holds = [], {}
    storage = ws.common/"devflow-releases"
    reservations = ws.common/"devflow-runs"
    iso.ensure(storage == storage.resolve() and reservations == reservations.resolve(),
               "verify release run storage")
    for file in sorted(storage.glob("*/plans/*.json")) + sorted(reservations.glob("*.json")):
        row = iso.load(safe_file(file))
        if ws.key not in row.get("members", []):
            continue
        integration = file.parent.name == "plans"
        run = file.stem if integration else row["run"]
        purpose = "integration" if integration else row["purpose"]
        try:
            ledger = Ledger(iso, ws.common, row["targetId"])
            if ledger.folder not in holds:
                holds[ledger.folder] = _run_holds(ws, ledger)
            reasons = list(holds[ledger.folder])
            if integration:
                iso.ensure(file.parent.parent == ledger.folder and re.fullmatch("[a-f0-9]{64}", run),
                           "verify integration identity")
                reasons.extend(_integration_holds(ws, run, row))
            else:
                iso.ensure(re.fullmatch("[a-f0-9]{32}", run) and purpose in ("test", "build"),
                           "verify release run")
                registered = ledger.folder/"runs"/(run+".json")
                iso.ensure(registered.resolve() == registered, "verify registered run path")
                expected = {k: row[k] for k in ("run","releaseId","targetId","purpose","path","commit","tree")}
                if not row["complete"] or iso.load(registered) != expected:
                    reasons.append("incomplete")
                elif (iso.git(ws.root, "rev-parse", "--verify", iso.object_id(row["commit"])+"^{tree}")
                      != row["tree"] or not iso.matches_export(ws.root, row["tree"], Path(row["path"]))):
                    reasons.append("unique-or-unverified-content")
        except (iso.Blocked, OSError, ValueError, KeyError, TypeError):
            reasons = ["verify-evidence"]
        result.append(dict(id=run, purpose=purpose, eligible=not reasons, reasons=reasons))
    # Old launchers recorded completed exports only. They remain visible while
    # lack of a reservation prevents certifying cleanup eligibility.
    seen = {item["id"] for item in result}
    for file in sorted(storage.glob("*/runs/*.json")):
        if file.stem in seen:
            continue
        row = iso.load(safe_file(file))
        rid = row.get("releaseId")
        if not re.fullmatch("[0-9a-f]{64}", rid or ""):
            continue
        manifest = ws.change/"releases"/file.parents[1].name/rid/"manifest.json"
        if (manifest.resolve() == manifest and manifest.is_file()
                and ws.key in iso.load(manifest).get("members", [])):
            result.append(dict(id=file.stem, purpose=row["purpose"], eligible=False,
                               reasons=["verify-legacy-run"]))
    return result


class Release:
    def __init__(self, flow, args, root):
        self.flow, self.args, self.root = flow, args, root
        self.iso = flow.isolation_module()
        self.ensure = self.iso.ensure
        self.git = self.iso.git
        self.digest = flow.digest
        self.ws = self.iso.Workspace(args, root)
        self.changes = self.ws.change.parent
        self.key = self.ws.key
        self.repo = self.ws.repo
        self.common = self.ws.common
        self.rid = args.release
        self.profiles = {}
        self.identities = {}

    def member(self, key):
        if key in self.profiles:
            return self.profiles[key]
        folder = self.flow.installer.change_path(self.changes.parents[1], key)
        args = copy.copy(self.args)
        args.change, args.action, args.seal = key, "test", False
        args.change_root = self.changes.parents[1]
        args.input = args.release = None
        ws = self.iso.Workspace(args, self.root)
        try:
            ws.read()
            path = Path(ws.binding["path"]) if ws.binding else self.ws.registered[0][0]
            if ws.binding:
                ws.root = path
                self.identities[key] = (ws, ws.observe_identity())
                ws.require_handoff()
        except self.iso.Blocked as exc:
            raise self.iso.Blocked(f"{key}: {exc}") from exc
        inst = self.flow.installer
        lock = inst.load_lock(inst.read(path, inst.LOCK), self.flow)
        stages = self.flow.routed(path, args, lock)["stages"]
        self.ensure(args.protocol == self.flow.RETAINED_PROTOCOL,
                    f"{key}: complete original release or explicitly migrate")
        expected = targets(self.iso, folder)
        self.ensure(expected.get(self.tid) == self.target, f"{key}: verify physical target")
        checked = self.flow.check(args, path, stages, member_only=True)
        self.ensure(checked["allowed"], f"{key}: verify {checked['missing']}")
        result = (folder, checked["scopes"]["coding"], args.home, path, stages)
        self.profiles[key] = result
        return result

    def recheck_members(self):
        for key, (ws, identity) in self.identities.items():
            try:
                ws.recheck(identity)
                ws.require_handoff()
            except self.iso.Blocked as exc:
                raise self.iso.Blocked(f"{key}: {exc}") from exc

    def frozen_members(self):
        """Each operation must still refer to the same participants and decisions."""
        for key in self.members:
            folder, design, *_ = self.member(key)
            self.ensure(self.iso.load(self.copy_dir(folder)/"manifest.json") == self.manifest and
                        self.manifest["designs"][key] == design, f"{key}: changed release evidence")

    def load_input(self):
        self.ensure(self.args.input, "release --input required")
        self.data = self.iso.load(safe_file(self.args.input))
        fields(self.data, "version target", "observed source plan associations dependencies "
                                            "resolution purpose verification execution outcome")
        expect(type(self.data.get("version")) is int and self.data["version"] == 1,
               "invalid release input")
        self.target = self.data["target"]
        strings(self.target, "targetId")
        self.tid = self.target["targetId"]
        self.ensure(targets(self.iso, self.ws.change).get(self.tid) == self.target
                    and self.target["repo"] == self.repo, "verify registered release target")
        self.git(self.root, "check-ref-format", self.target["ref"])
        self.ledger = Ledger(self.iso, self.common, self.tid)
        self.folder = self.ledger.folder

    def commit(self, oid):
        self.iso.object_id(oid)
        self.ensure(self.git(self.root, "rev-parse", "--verify", oid+"^{commit}") == oid,
                    "verify Git commit")
        return oid

    def observe(self):
        obs = self.data["observed"]
        fields(obs, "main base revision mainProof baseProof")
        strings(obs, "revision mainProof baseProof")
        self.main, self.base = self.commit(obs["main"]), self.commit(obs["base"])
        self.git(self.root, "merge-base", "--is-ancestor", self.base, self.main)
        # A return to an old commit can still satisfy P <= M. Check prior
        # successful deliveries too, including evidence from another clone.
        delivered = {self.iso.object_id(r["outcome"]["commit"]) for r in self.history()
                     if r["complete"] and (r["outcome"] or {}).get("status") == "success"}
        if delivered:
            backwards = self.git(self.root, "rev-list", "-1", *sorted(delivered), "--not", self.base)
            self.ensure(not backwards, "verify unexpected production rollback from " + backwards)
        self.rev = obs["revision"]

    def reply(self, state, next_action, **details):
        return dict(version=1, allowed=True, state=state, next=next_action, missing=[],
                    main=getattr(self, "main", None), base=getattr(self, "base", None),
                    **details)

    def diff(self, start, end):
        return self.iso.sha(self.iso.raw(self.root, "diff", "--no-ext-diff", "--no-textconv",
                                         "--binary", "--full-index", start, end))

    def source(self):
        s = self.data["source"]
        if s is None:
            return None
        fields(s, "change base commit diff review", "generation")
        strings(s, "review")
        self.ensure(s["change"] == self.key, "wrong source member")
        self.ws.read()
        if self.ws.binding:
            c = self.iso.candidate(self.ws)
            self.iso.reviewed(self.ws, c)
            self.ensure(s["base"] == self.ws.binding["base"] and
                        type(s.get("generation")) is int and
                        s["generation"] == self.ws.binding["generation"] and
                        (s["commit"], s["diff"]) == (c["commit"], c["digest"]),
                        "stale release source")
        else:
            # for_check enforces the existing parallel-workspace rule.
            self.iso.for_check(self.args, self.root, self.ws.change)
            start, head = self.commit(s["base"]), self.commit(s["commit"])
            self.git(self.root, "merge-base", "--is-ancestor", start, head)
            exclude = []
            if self.ws.change.is_relative_to(self.root):
                exclude = ["--", ".", ":(exclude)"+str(self.ws.change.relative_to(self.root))]
            self.ensure(self.git(self.root, "rev-parse", "HEAD") == head and
                        self.git(self.root, "symbolic-ref", "HEAD") != self.target["ref"] and
                        not self.git(self.root, "status", "--porcelain", *exclude) and
                        not self.git(self.root, "rev-list", "--merges", start+".."+head) and
                        self.diff(start, head) == s["diff"] and start != head,
                        "verify clean single source branch")
        review = safe_file(self.ws.change/"review.md").read_text()
        self.ensure(s["review"] in review, "verify source review")
        self.git(self.root, "merge-base", "--is-ancestor", s["base"], self.main)
        return s

    def record_path(self, path):
        self.ensure(path.resolve() == path, f"unsafe release path {path}")
        return path

    def put(self, path, data):
        self.record_path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        previous = self.iso.load(path)
        if previous is None:
            self.iso.save(path, data)
        else:
            self.ensure(previous == data, f"conflicting immutable release evidence {path}")

    def copy_dir(self, folder):
        return self.record_path(folder/"releases"/self.folder.name/self.rid)

    def associations(self):
        # A first-parent step owns its entire merged tree delta, including side commits.
        history = self.git(self.root, "rev-list", "--reverse", "--first-parent",
                           self.base+".."+self.main).splitlines()
        associations = {}
        for row in self.history():
            intent, outcome = row["intent"], row["outcome"] or {}
            if (intent["op"] in ("merge", "merge-deploy") and
                    outcome.get("status") in ("merged", "success") and
                    outcome["commit"] == intent["commit"] and outcome["commit"] in history):
                for entry in intent["manifest"]["sources"]:
                    if entry["commit"] in history:
                        associations[entry["commit"]] = entry
        explicit = {}
        provided = self.data.get("associations", [])
        expect(isinstance(provided, list), "invalid associations")
        for a in provided:
            fields(a, "commit change proof disposition", "reviewedDiff")
            strings(a, "commit change proof disposition")
            key = a["commit"]
            self.flow.installer.change_id(a["change"])
            self.ensure(key in history and key not in explicit, f"unexpected or duplicate origin {key}")
            self.ensure(key not in associations or associations[key]["change"] == a["change"],
                        f"origin changed: {key}")
            explicit[key] = a
        associations.update(explicit)
        result = []
        self.included_paths = {}
        excluded = set()
        previous = self.base
        for oid in history:
            a = associations.get(oid)
            if not a or a["disposition"] not in ("included", "revoked"):
                paths = sorted(p.decode(errors="replace") for p in self.paths(previous, oid))
                raise self.iso.Blocked(f"verify attribution and surviving behavior: {oid} {paths}")
            delta = self.diff(previous, oid)
            self.ensure(a.get("diff", delta) == delta, f"verify merged changes: {oid}")
            touched = self.paths(previous, oid)
            if a["disposition"] == "included":
                self.included_paths[a["change"], oid] = touched
            else:
                excluded.update(touched)
            result.append(dict(a, diff=delta))
            previous = oid
        changed = self.paths(self.base, self.main) if result else set()
        self.check_surviving_paths(changed)
        # Exclusion is only mechanical when the affected files really returned
        # to their deployed state. Overlapping changes require reviewed evidence.
        if excluded:
            preserved = set().union(*self.included_paths.values())
            self.ensure(not (excluded & changed - preserved), "verify incomplete reversal")
            if excluded & changed & preserved:
                reviewed = self.diff(self.base, self.main)
                self.ensure(all(a.get("reviewedDiff") == reviewed for a in result
                                if a["disposition"] == "revoked"),
                            f"verify overlapping reversal and record reviewedDiff {reviewed}")
        return result

    def check_surviving_paths(self, changed):
        # A recorded merge proves attribution at that time, not that its
        # changes survived a later revert or the current conflict resolution.
        for (key, oid), paths in self.included_paths.items():
            if paths.isdisjoint(changed):
                names = sorted(p.decode(errors="replace") for p in paths)
                raise self.iso.Blocked(f"{key}: verify reversal or replacement of {oid} {names}")

    def paths(self, start, end):
        return set(self.iso.raw(self.root, "diff", "--name-only", "--no-renames", "-z",
                                 start, end).split(b"\0")) - {b""}

    def dependencies(self, members):
        deps = self.data.get("dependencies", [])
        expect(isinstance(deps, list), "invalid dependencies")
        edges = {key: set() for key in members}
        seen = set()
        for d in deps:
            fields(d, "change requires mode proof")
            strings(d, "change requires mode proof")
            key, dep = d["change"], d["requires"]
            self.ensure((key, dep) not in seen and key in edges and d["mode"] in
                        ("present", "same-release"), "verify dependency plan")
            seen.add((key, dep))
            if d["mode"] == "same-release":
                self.ensure(dep in edges, "missing dependency "+dep)
                edges[key].add(dep)
        while edges:
            ready = {key for key, needs in edges.items() if not needs}
            self.ensure(ready, "cyclic release dependencies")
            edges = {key: needs - ready for key, needs in edges.items() if key not in ready}
        return sorted(deps, key=lambda d: (d["change"], d["requires"]))

    def delivered(self):
        for row in reversed(self.history()):
            outcome = row["outcome"] or {}
            intent = row["intent"]
            if (row["complete"] and outcome.get("status") == "success" and
                    self.base == outcome["commit"] and self.key in intent["members"] and
                    intent["target"] == self.target):
                return self.reply("delivered", "archive", members=[], receipt=outcome["receipt"],
                                  commit=self.base, operationId=intent["operationId"],
                                  releaseId=intent["releaseId"])
        return self.reply("no-changes", "status", members=[])

    def portable_result(self, intent, file):
        """Reconcile all active copies when the local transaction log is unavailable."""
        result = None
        complete = True
        for key in intent["members"]:
            folder = self.record_path(self.changes / self.flow.installer.change_id(key))
            if not folder.exists():
                continue  # A completed member can already be archived.
            path = self.record_path(folder/"releases"/self.folder.name/intent["releaseId"]/file.name)
            self.ensure(self.iso.load(path) == intent, "reconcile missing member intent")
            receipt = self.record_path(path.with_name(path.name.replace(".intent.", ".receipt.")))
            packet = self.iso.load(receipt)
            if not packet:
                complete = False
                continue
            self.ensure(packet["intent"] == intent and
                        (result is None or result == packet["outcome"]), "conflicting portable receipt")
            result = self.ledger.validate(intent, packet["outcome"])
            if result["status"] == "success" and not _published(self.iso, folder, self.tid, path, packet):
                complete = False
        return dict(intent=intent, outcome=result, complete=complete and result is not None)

    def history(self):
        """Include portable copies when the local journal is missing, never infer success."""
        if hasattr(self, "_history"):
            return self._history
        rows = {r["intent"]["operationId"]: r for r in self.ledger.history()}
        checked = set()
        for file in self.changes.glob(f"*/releases/{self.folder.name}/*/*.intent.json"):
            intent = self.iso.load(self.record_path(file))
            opid = intent["operationId"]
            self.ensure(intent["targetId"] == self.tid and
                        file.name == self.iso.sha(opid.encode())+".intent.json" and
                        file.parent.name == intent["releaseId"] ==
                        self.digest("release-v2", intent["manifest"]), "verify portable intent")
            if opid in rows:
                row = rows[opid]
                self.ensure(row["intent"] == intent, "conflicting portable intent")
                if (opid not in checked and row["complete"]
                        and row["outcome"]["status"] not in ("unknown", "not-executed")):
                    mirror = self.portable_result(intent, file)
                    self.ensure(mirror["outcome"] in (None, row["outcome"]),
                                "conflicting portable result")
                    row["complete"] = mirror["complete"]
                checked.add(opid)
                continue
            rows[opid] = self.portable_result(intent, file)
            checked.add(opid)
        # No portable intent at all can mean either an archived release or lost
        # evidence. Keep the attempt pending while any member is still active.
        for opid in rows.keys() - checked:
            row = rows[opid]
            if any((self.changes/self.flow.installer.change_id(key)).is_dir()
                   for key in row["intent"]["members"]):
                row["complete"] = False
        self._history = list(rows.values())
        return self._history

    def status(self):
        pending = self.ledger.pending(self.history())
        if pending:
            return self.reply("pending", "query", operationId=pending["operationId"],
                              releaseId=pending["releaseId"], members=pending["members"])
        self.observe()
        if self.main == self.base:
            return self.delivered()
        entries = self.associations()
        members = sorted({a["change"] for a in entries if a["disposition"] == "included"})
        return self.reply("merged" if members else "no-changes", "plan",
                          members=members, associations=entries)

    def plan(self):
        self.observe()
        self.ensure(not self.ledger.pending(self.history()), "recover pending release operation first")
        self.src = self.source()
        self.entries = self.associations()
        members = {a["change"] for a in self.entries if a["disposition"] == "included"}
        if self.src:
            on_main = not self.git(self.root, "rev-list", "-1", self.src["commit"], "--not", self.main)
            if on_main:
                self.ensure(self.key in {x["change"] for x in self.entries} or self.base == self.main,
                            "verify previous integration before replaying")
                self.src = None
            else:
                members.add(self.key)
        self.members = sorted(members)
        self.deps = self.dependencies(members)
        self.designs = {key: self.member(key)[1] for key in self.members}
        self.plan_id = self.digest(self.target, self.main, self.base, self.rev, self.src,
                                   self.entries, self.deps, self.designs,
                                   {k: targets(self.iso, self.member(k)[0]) for k in self.members})
        if not members:
            self.ensure(not self.paths(self.base, self.main), "unattributed production diff")
            if self.main == self.base:
                return self.delivered()
            return self.reply("no-changes", "status", members=[], excluded=self.entries)
        self.ensure(self.key in members, "select a participating change")
        self.stage_file = self.record_path(self.folder/"plans"/(self.plan_id+".json"))
        return self.reply("planned", "stage" if self.src else "freeze", plan=self.plan_id,
                          members=self.members, associations=self.entries)

    def new_path(self):
        path = self.ws.new_path(self.args.path)
        for file in (self.common/"devflow-releases").glob("*/runs/*.json"):
            run = self.iso.load(self.record_path(file))
            self.iso.destination(path, [(Path(run["path"]), None)])
        return path

    def stage(self):
        self.ensure(self.src, "already merged, use freeze")
        with self.ledger.locked([self.member(k)[0] for k in self.members]):
            self.recheck_members()
            step = self.iso.load(self.stage_file)
            if step:
                self.ensure(step["path"] == str(self.args.path), "use original integration path")
                path = self.integration()
            else:
                path = self.new_path()
                step = dict(path=str(path), main=self.main, source=self.src["commit"],
                            members=self.members, targetId=self.tid)
                self.put(self.stage_file, step)
                self.git(self.root, "worktree", "add", "--detach", str(path), self.main)
            head = self.git(path, "rev-parse", "HEAD")
            merging = Path(self.git(path, "rev-parse", "--path-format=absolute",
                                    "--git-path", "MERGE_HEAD")).exists()
            if head == self.main and not merging:
                # An aborted merge or interruption after worktree creation can
                # be retried only while the original checkout is untouched.
                self.ensure(not self.git(path, "status", "--porcelain", "--untracked-files=all"),
                            f"review local integration edits at {path}")
                result = subprocess.run(["git", "--no-replace-objects", "-C", path,
                                         "merge", "--no-commit", "--no-ff", "--no-edit",
                                         "--no-rerere-autoupdate", self.src["commit"]],
                                        capture_output=True, env=self.iso.git_env())
                self.ensure(result.returncode == 0 or self.git(path, "ls-files", "-u"),
                            f"inspect integration at {path}")
                conflicts = self._unmerged(path)
                review = dict(conflicts=conflicts, index=self._index_digest(path, conflicts))
                self.iso.save(self.stage_file, dict(step, review=review), step)
            else:
                self.ensure("review" in step, f"verify interrupted trial merge at {path}")
                if head != self.main:
                    parents = self.git(path, "show", "-s", "--format=%P", head).split()
                    self.ensure(not merging and parents == [self.main, self.src["commit"]],
                                "verify integration HEAD")
                conflicts = self._unmerged(path)
            if head == self.main:
                self.ensure(self.git(path, "rev-parse", "MERGE_HEAD") == self.src["commit"],
                            "verify current trial merge")
            self.recheck_members()
            return self.reply("conflicts" if conflicts else "staged", "resolve" if conflicts else "freeze",
                              path=str(path), conflicts=conflicts, plan=self.plan_id)

    def _unmerged(self, path):
        return self.git(path, "diff", "--name-only", "--diff-filter=U", "-z").split("\0")[:-1]

    def _index_digest(self, path, conflicts):
        # Only the original conflict paths may be edited without an additional
        # patch review. NUL-delimited entries preserve modes and unusual names.
        excluded = {name.encode() for name in conflicts}
        rows = self.iso.raw(path, "ls-files", "--stage", "-z").split(b"\0")
        return self.iso.sha(b"\0".join(row for row in rows if row.partition(b"\t")[2] not in excluded))

    def _review_index(self, path, resolution):
        review = self.iso.load(self.stage_file).get("review")
        self.ensure(review, "recover original trial merge review")
        tree = self.git(path, "write-tree")
        self.ensure(tree != self.git(path, "rev-parse", self.main+"^{tree}"),
                    "no effective source changes, review cancellation")
        if "diff" in resolution or self._index_digest(path, review["conflicts"]) != review["index"]:
            raw = self.iso.raw(path, "diff", "--no-ext-diff", "--no-textconv",
                               "--binary", "--full-index", "--cached", self.main)
            self.ensure(resolution.get("diff") == self.iso.sha(raw),
                        "review additional staged changes and provide resolution.diff")
        return tree

    def integration(self):
        step = self.iso.load(self.stage_file)
        self.ensure(step and (step["main"], step["source"]) == (self.main, self.src["commit"]),
                    "verify registered integration plan")
        path = Path(step["path"])
        self.ensure(path.resolve() == path and path.is_dir() and
                    (path, None) in self.iso.trees(self.root) and
                    Path(self.git(path, "rev-parse", "--path-format=absolute", "--git-common-dir"))
                    == self.common, "restore isolated integration worktree")
        return path

    def freeze(self):
        resolution = self.data["resolution"]
        fields(resolution, "status proof", "diff" if self.src else "")
        strings(resolution, "proof")
        self.ensure(resolution["status"] == "compatible", "review business behavior before merging")
        with self.ledger.locked([self.member(k)[0] for k in self.members]):
            self.recheck_members()
            h = self.main
            entries = list(self.entries)
            if self.src:
                path = self.integration()
                self.ensure(not self.git(path, "ls-files", "-u") and
                            not self.git(path, "ls-files", "--others", "--exclude-standard") and
                            not self.git(path, "diff", "--name-only"), "finish integration review")
                expected_tree = self._review_index(path, resolution)
                self.check_surviving_paths(self.paths(self.base, expected_tree))
                source = self.src["commit"]
                h = self.git(path, "rev-parse", "HEAD")
                if h == self.main:
                    self.ensure(self.git(path, "rev-parse", "MERGE_HEAD") == source,
                                "verify merge parents")
                    self.git(path, "commit", "-qm", "Integrate "+self.key)
                    h = self.git(path, "rev-parse", "HEAD")
                parents = self.git(path, "show", "-s", "--format=%P", h).split()
                self.ensure(parents == [self.main, source]
                            and self.git(path, "rev-parse", h+"^{tree}") == expected_tree
                            and not self.git(path, "status", "--porcelain"),
                            "verify exact integration result")
                ref = "refs/devflow/integrations/"+self.plan_id
                if self.git(self.root, "for-each-ref", "--format=%(objectname)", ref):
                    self.ensure(self.git(self.root, "rev-parse", ref) == h, "candidate changed")
                else:
                    self.git(self.root, "update-ref", ref, h, "0"*len(h))
                entries.append(dict(change=self.key, commit=h, proof=resolution["proof"],
                                    disposition="included", source=self.src, diff=self.diff(self.main, h)))
            self.ensure(self.paths(self.base, h), "no effective changes, review cancellation")
            manifest = dict(version=1, repoId=self.target["repoId"], ref=self.target["ref"],
                            base=self.base, commit=h, tree=self.git(self.root, "rev-parse", h+"^{tree}"),
                            diff=self.diff(self.base, h), sources=entries, members=self.members,
                            designs=self.designs, dependencies=self.deps)
            self.rid = self.digest("release-v2", manifest)
            self.recheck_members()
            self.put(self.folder/"manifests"/(self.rid+".json"), manifest)
            for key in self.members:
                self.put(self.copy_dir(self.member(key)[0])/"manifest.json", manifest)
            return self.reply("frozen", "export", releaseId=self.rid, commit=h,
                              members=self.members, manifest=manifest)

    def load_manifest(self):
        expect(re.fullmatch("[0-9a-f]{64}", self.rid or ""), "invalid release ID")
        file = self.folder/"manifests"/(self.rid+".json")
        packet = self.iso.load(self.record_path(file))
        if packet is None:
            packet = self.iso.load(self.copy_dir(self.ws.change)/"manifest.json")
        self.ensure(packet and self.digest("release-v2", packet) == self.rid,
                    "verify frozen release manifest")
        self.ensure(packet["ref"] == self.target["ref"] and packet["repoId"] == self.target["repoId"]
                    and self.key in packet["members"], "release target or member mismatch")
        self.manifest = packet
        self.h = packet["commit"]
        self.members = packet["members"]
        self.folders = [self.flow.installer.change_path(self.changes.parents[1], k)
                        for k in self.members]

    def export(self):
        purpose = self.data["purpose"]
        expect(purpose in ("test", "build"), "purpose must be test or build")
        with self.ledger.locked(self.folders):
            self.frozen_members()
            self.ensure(not self.ledger.pending(self.history()), "recover pending release operation first")
            path = self.new_path()
            self.ensure(self.git(self.root, "rev-parse", self.h+"^{tree}") == self.manifest["tree"],
                        "verify release commit and tree")
            run = uuid.uuid4().hex
            row = dict(run=run, releaseId=self.rid, targetId=self.tid, purpose=purpose,
                       path=str(path), commit=self.h, tree=self.manifest["tree"])
            file = self.iso.reserve_run(self.ws, path, purpose, self.h, row["tree"])
            reserved = self.iso.load(file)
            self.iso.save(file, dict(reserved, members=self.members, **row), reserved)
            self.iso.extract(self.root, row["tree"], path)
            self.ensure(self.iso.matches_export(self.root, row["tree"], path), "incomplete release export")
            self.recheck_members()
            self.iso.finish_run(file)
            self.put(self.folder/"runs"/(run+".json"), row)
            return self.reply("exported", purpose, **row)

    def verification(self):
        v = self.data["verification"]
        names = "testRun buildRun testCommand buildCommand dependencyLock result log report"
        fields(v, names+" checks")
        strings(v, names)
        runs = {}
        for purpose in ("test", "build"):
            run = v[purpose+"Run"]
            expect(re.fullmatch("[0-9a-f]{32}", run), "invalid run ID")
            row = self.iso.load(self.record_path(self.folder/"runs"/(run+".json")))
            self.ensure(row and row["purpose"] == purpose and row["releaseId"] == self.rid and
                        row["run"] == run and row["targetId"] == self.tid and
                        row["commit"] == self.h and row["tree"] == self.manifest["tree"],
                        "verify separate test and build runs")
            runs[purpose] = row
        self.ensure(runs["test"]["path"] != runs["build"]["path"], "overlapping release runs")
        checks = v["checks"]
        self.ensure(v["result"] == "pass" and isinstance(checks, dict) and
                    set(checks) == set(self.members), "check entire release result")
        reports = {}
        self.frozen_members()
        for key in self.members:
            folder, design, *_ = self.member(key)
            spec = "\n".join(p.read_text() for p in (folder/"specs").rglob("spec.md"))
            required = set(re.findall(r"\bAC-\d+(?:\.\d+)*", spec))
            g = self.iso.load(safe_file(folder/"gates.json"))
            local_checks = g["checks"]
            self.ensure(local_checks and required <= local_checks.keys() and
                        all(x == "pass" for x in local_checks.values()) and
                        isinstance(checks[key], dict) and local_checks.keys() <= checks[key].keys()
                        and all(x == "pass" for x in checks[key].values()), f"{key}: required checks")
            report = safe_file(folder/"test-report.md").read_bytes()
            self.ensure(report.strip(), "empty test report")
            reports[key] = self.iso.sha(report)
        self.build = Path(runs["build"]["path"])
        self.runs = runs
        return dict(releaseId=self.rid, test=runs["test"], reports=reports,
                    facts={k:v[k] for k in v if k not in ("buildRun", "buildCommand")})

    def approval(self, folder, action, group):
        key = folder.name
        scope = self.digest("member-v2", key, action, self.repo, group)
        self.scopes[key][action] = scope
        g = self.iso.load(safe_file(folder/"gates.json"))
        # Acceptance can be shared only for identical evidence. Other targets'
        # independent test runs must not supersede this target's decision.
        rows = [r for r in g["approvals"] if r.get("action") == action and
                r.get("repo") == self.repo and (r.get("targetId", self.tid) == self.tid or
                (action == "prepare-release" and r.get("group") == group))]
        row = rows[-1] if rows else {}
        text = row.get("reference")
        if not (row.get("scope") == scope and row.get("group") == group and
                row.get("targetId") and row.get("status") == "approved" and row.get("date") and
                isinstance(text, str) and text.strip() and
                text in safe_file(folder/"review.md").read_text()):
            self.missing.append(f"{key}: {action}")
        return row

    def evaluate(self, production):
        pending = self.ledger.pending(self.history())
        if pending:
            return dict(allowed=False, state="pending", next="query",
                        operationId=pending["operationId"], releaseId=pending["releaseId"],
                        missing=["recover pending release operation first"])
        self.observe()
        if self.args.command == "check":
            self.ensure(self.args.observed_base == self.base, "verify observed production base")
        self.ensure(self.base == self.manifest["base"], "stale production base")
        if self.main != self.h:
            self.ensure(self.manifest["sources"][-1].get("source") and self.main == self.parent(),
                        "stale main, recalculate release plan")
        self.missing = []
        self.scopes = {key:{} for key in self.members}
        self.accepted = self.verification()
        self.groups = {"prepare-release": self.digest("accept-v2", self.accepted)}
        if production:
            self.production()
        self.decisions = {f.name: {action:self.approval(f, action, group)
                                   for action, group in self.groups.items()} for f in self.folders}
        self.recheck_members()
        return dict(allowed=not self.missing, missing=self.missing, memberScopes=self.scopes,
                    groups=self.groups, scopes=self.scopes[self.key], releaseId=self.rid,
                    members=self.members, commit=self.h)

    def parent(self):
        return self.git(self.root, "rev-parse", "--verify", self.h+"^1")

    def production(self):
        e = self.data["execution"]
        names = ("op operationId permission attempt expectedBase expectedRevision guard "
                 "file artifact backup rollback")
        fields(e, names)
        strings(e, names)
        auto = self.target["trigger"] == "on-merge"
        self.ensure(e["op"] == ("merge-deploy" if auto else "deploy"), "check deployment trigger")
        self.ensure(self.main == (self.parent() if auto else self.h), "stale main or missing merge")
        self.ensure((e["expectedBase"], e["expectedRevision"]) == (self.base, self.rev),
                    "stale production revision")
        self.ensure(e["guard"] in ("cas", "mutex") and e["operationId"] == e["attempt"],
                    "require deployment guard and unique attempt")
        path = self.build/e["file"]
        self.ensure(self.build.is_absolute() and self.build in path.parents and
                    path.resolve() == path and path.is_file() and not Path(e["file"]).is_absolute(),
                    "check build artifact path")
        digest = hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda: f.read(1024*1024), b""):
                digest.update(block)
        self.ensure(digest.hexdigest() == e["artifact"], "artifact digest mismatch")
        guides = {}
        for key in self.members:
            folder, _, home, root, stages = self.member(key)
            self.ensure(safe_file(folder/"release.md").read_bytes().strip(),
                        f"{key}: complete release.md")
            guides[key] = []
            for name in stages["deploy"]["sources"]:
                path = Path(name)
                parent = self.flow.guide_origin(home, root, path)
                relative = str(path.relative_to(parent)) if path.is_absolute() else name
                guide = self.flow.local(parent, relative)
                guides[key].append([relative, self.iso.sha(guide.read_bytes())])
        self.production_facts = dict(accept=self.groups["prepare-release"], target=self.target,
                                     declarations={f.name: targets(self.iso, f) for f in self.folders},
                                     build=self.runs["build"], guides=guides, execution=e,
                                     command=self.data["verification"]["buildCommand"])
        self.groups["production"] = self.digest("production-v2", self.production_facts)

    def operation_path(self, folder, opid, suffix):
        name = self.iso.sha(opid.encode())+"."+suffix+".json"
        return self.copy_dir(folder)/name

    def begin(self):
        e = self.data["execution"]
        expect(isinstance(e, dict), "invalid execution")
        self.ensure(isinstance(e.get("permission"), str) and e["permission"].strip(),
                    "check merge or deployment permission")
        merge = e["op"] == "merge"
        if merge:
            fields(e, "op operationId permission")
            self.ensure(self.target["trigger"] == "manual", "authorize production before auto-merge")
        strings(e, "operationId")
        with self.ledger.locked(self.folders):
            prior = self.ledger.get(e["operationId"])
            if prior:
                intent = prior["intent"]
                self.ensure(intent["releaseId"] == self.rid and intent["target"] == self.target
                            and intent["execution"] == e,
                            "conflicting operation ID")
                fresh = False
            else:
                history = self.history()
                self.ensure(not self.ledger.pending(history) and
                            all(r["intent"]["operationId"] != e["operationId"] for r in history),
                            "recover existing target attempt before executing")
                result = self.evaluate(not merge)
                if self.missing:
                    return dict(result, version=1, state="blocked", next="review")
                if merge:
                    self.ensure(self.main == self.parent(), "stale main before merge")
                intent = dict(operationId=e["operationId"], op=e["op"], targetId=self.tid,
                              target=self.target, releaseId=self.rid, commit=self.h, members=self.members,
                              manifest=self.manifest, execution=e, decisions=self.decisions,
                              scopes=self.scopes, groups=self.groups, accepted=self.accepted,
                              production=getattr(self, "production_facts", None),
                              expectedBase=self.base, expectedRevision=self.rev, previous=self.main,
                              artifact=e.get("artifact"))
                self.recheck_members()
                fresh = self.ledger.begin(intent)
            for folder in self.folders:
                self.put(self.operation_path(folder, e["operationId"], "intent"), intent)
            if fresh:
                self.recheck_members()
            return self.reply("ready" if fresh else "registered", e["op"] if fresh else "query",
                              releaseId=self.rid, commit=self.h, members=self.members,
                              operationId=e["operationId"], expectedBase=intent["expectedBase"],
                              expectedRevision=intent["expectedRevision"], previous=intent["previous"])

    def publish(self, intent, outcome):
        writes = {}
        opid = intent["operationId"]
        for folder in self.folders:
            self.ensure(self.iso.load(self.operation_path(folder, opid, "intent")) == intent,
                        "reconcile original operation intent")
            packet = dict(intent=intent, outcome=outcome)
            receipt = self.operation_path(folder, opid, "receipt")
            old = self.iso.load(receipt)
            self.ensure(old is None or old == packet or
                        (old["intent"] == intent and old["outcome"]["status"] == "failed" and
                         dict(old["outcome"], recovery=outcome.get("recovery")) == outcome),
                        "conflicting receipt, check evidence")
            writes[receipt] = packet
            if outcome["status"] == "success":
                file = safe_file(folder/"gates.json")
                data = self.iso.load(file)
                targets_index = data["deliveries"].setdefault(self.repo, {}).setdefault("targets", {})
                pointer = dict(releaseId=self.rid, operationId=opid, digest=self.digest(packet))
                self.ensure(targets_index.get(self.tid, pointer) == pointer,
                            "reconcile conflicting delivery before writing")
                targets_index[self.tid] = pointer
                writes[file] = data
                # The ledger applies these last, after every receipt and pointer.
                marker = self.operation_path(folder, opid, "complete")
                self.ensure(self.iso.load(marker) in (None, pointer), "conflicting completion marker")
                writes[marker] = pointer
        return writes

    def original_attempt(self, outcome):
        """Corroborate the original intent on every retry, including partial writes."""
        opid = outcome["operationId"]
        prior = self.ledger.get(opid)
        copies = [self.iso.load(self.operation_path(f, opid, "intent")) for f in self.folders]
        intent = prior["intent"] if prior else copies[0]
        self.ensure(intent and all(copy == intent for copy in copies)
                    and intent["operationId"] == opid and intent["targetId"] == self.tid
                    and intent["target"] == self.target and intent["manifest"] == self.manifest
                    and intent["commit"] == self.h and intent["members"] == self.members
                    and intent["releaseId"] == self.rid, "verify original operation and member intents")
        execution = intent["execution"]
        self.ensure(execution["operationId"] == opid and execution["op"] == intent["op"]
                    and isinstance(execution.get("permission"), str) and execution["permission"].strip()
                    and intent["accepted"]["releaseId"] == self.rid,
                    "verify original execution permission")
        groups = {"prepare-release": self.digest("accept-v2", intent["accepted"])}
        if intent["op"] != "merge":
            production = intent["production"]
            self.ensure(production["accept"] == groups["prepare-release"]
                        and production["target"] == self.target and production["execution"] == execution
                        and execution["artifact"] == intent["artifact"] and execution["attempt"] == opid,
                        "verify original production inputs")
            groups["production"] = self.digest("production-v2", production)
        self.ensure(intent["groups"] == groups, "verify original release decisions")
        result = self.ledger.validate(intent, outcome)
        for folder in self.folders:
            key = folder.name
            self.ensure(self.iso.load(self.copy_dir(folder)/"manifest.json") == self.manifest
                        and targets(self.iso, folder).get(self.tid) == self.target,
                        f"{key}: verify original manifest and target")
            gates = self.iso.load(safe_file(folder/"gates.json"))
            review = safe_file(folder/"review.md").read_text()
            # A later approval cannot substitute for the decision on the actual attempt.
            for action, group in groups.items():
                row = intent["decisions"][key][action]
                scope = self.digest("member-v2", key, action, self.repo, group)
                self.ensure(row in gates["approvals"] and row.get("reference")
                            and row["reference"] in review and row.get("date")
                            and row["repo"] == self.repo and row["action"] == action
                            and row["status"] == "approved" and row["group"] == group
                            and row["scope"] == intent["scopes"][key][action] == scope,
                            f"{key}: verify original {action} approval")
            packet = self.iso.load(self.operation_path(folder, opid, "receipt"))
            if packet is not None:
                old = packet["outcome"]
                self.ensure(packet["intent"] == intent and (old == result or
                            (old["status"] == "failed" and "recovery" in result
                             and dict(old, recovery=result["recovery"]) == result)),
                            f"{key}: conflicting portable outcome")
        return prior, intent

    def record(self):
        outcome = self.data["outcome"]
        strings(outcome, "operationId status proof")
        with self.ledger.locked(self.folders):
            recovering = self.args.action == "recover"
            if not recovering:
                self.frozen_members()
            prior, intent = self.original_attempt(outcome)
            if recovering and not prior:
                # Reconstitute the exact prior intent only. Never signal a new remote write.
                self.ledger.begin(intent)
            row = self.ledger.record(self.rid, outcome, self.publish, repair=recovering)
        result = row["outcome"]
        status = result["status"]
        if status == "merged" and result["commit"] != self.h:
            status = "stale"
        next_step = {"success":"archive", "merged":"production", "unknown":"query",
                     "failed":"recover", "not-executed":"plan", "stale":"plan"}[status]
        if result.get("recovery", {}).get("result") == "pass":
            next_step = "plan"
        reply = self.reply(status, next_step, releaseId=self.rid, members=self.members,
                           operationId=result["operationId"], outcome=result)
        if status in ("unknown", "stale") or next_step == "recover":
            reply.update(allowed=False, missing=[f"{status}: {next_step}"])
        return reply

    def archived_target(self, folder, target, pointer, design):
        """Rebuild the original decision without consulting today's remote or siblings."""
        self.tid, self.target = target["targetId"], target
        self.folder = self.common/"devflow-releases"/self.iso.sha(self.tid.encode())
        self.rid = pointer.get("releaseId")
        self.ensure(re.fullmatch("[a-f0-9]{64}", self.rid or ""), "missing frozen release")
        opid = pointer.get("operationId")
        self.ensure(isinstance(opid, str) and opid, "missing operation identifier")
        receipt_file = self.operation_path(folder, opid, "receipt")
        packet = self.iso.load(receipt_file)
        marker = self.iso.load(self.operation_path(folder, opid, "complete"))
        self.ensure(packet and marker == pointer and self.digest(packet) == pointer.get("digest"),
                    "verify local release receipt")
        intent = packet["intent"]
        outcome = packet["outcome"]
        manifest = intent["manifest"]
        self.ensure(self.iso.load(self.operation_path(folder, opid, "intent")) == intent and
                    self.iso.load(self.copy_dir(folder)/"manifest.json") == manifest and
                    self.digest("release-v2", manifest) == self.rid == intent["releaseId"] and
                    intent["target"] == target and intent["targetId"] == self.tid and
                    manifest["designs"][self.key] == design and self.key in intent["members"] and
                    intent["members"] == manifest["members"] and
                    intent["commit"] == manifest["commit"], "verify archived release manifest")
        self.ensure(outcome["status"] == "success" and outcome.get("receipt") and
                    outcome["commit"] == intent["commit"] and outcome["artifact"] == intent["artifact"]
                    and outcome["targetId"] == self.tid and
                    outcome["attempt"] == outcome["operationId"] == intent["operationId"] == opid
                    and outcome["smoke"] == {key:"pass" for key in intent["members"]},
                    "require successful delivery and smoke evidence")
        acceptance, production = intent["accepted"], intent["production"]
        groups = {"prepare-release": self.digest("accept-v2", acceptance),
                  "production": self.digest("production-v2", production)}
        self.ensure(groups == intent["groups"] and production["accept"] == groups["prepare-release"]
                    and production["execution"] == intent["execution"] and
                    production["declarations"][self.key] == targets(self.iso, folder) and
                    production["target"] == target and acceptance["releaseId"] == self.rid and
                    acceptance["reports"][self.key] == self.iso.sha(safe_file(folder/"test-report.md").read_bytes()),
                    "verify frozen approval inputs")
        for action, group in groups.items():
            for key in intent["members"]:
                row = intent["decisions"][key][action]
                self.ensure(row.get("status") == "approved" and row.get("group") == group
                            and row.get("reference") and row.get("date") and row.get("action") == action
                            and row.get("scope") == self.digest("member-v2", key, action, self.repo, group),
                            "verify all participant decisions")
            self.approval(folder, action, group)

    def archive(self):
        folder = self.ws.change
        declared = targets(self.iso, folder)
        repos = {t["repo"] for t in declared.values()}
        self.ws.read()
        if self.ws.binding:
            self.ws.verify()
            self.ensure(set(self.ws.data["repos"]) == repos, "verify expected repository bindings")
        else:
            self.ensure(not self.ws.file.exists() and self.root == self.ws.registered[0][0],
                        "verify original release root")
        checked = self.iso.evidence(folder)
        args = copy.copy(self.args)
        args.action, args.seal = "test", False
        result = self.flow.check(args, self.root, None, member_only=True)
        if not result["allowed"]:
            return result
        gates = self.iso.load(folder/"gates.json")
        spec = "\n".join(p.read_text() for p in (folder/"specs").rglob("spec.md"))
        required = set(re.findall(r"\bAC-\d+(?:\.\d+)*", spec))
        self.ensure(self.repo in repos and required <= gates["checks"].keys() and
                    gates["checks"] and all(x == "pass" for x in gates["checks"].values()) and
                    safe_file(folder/"release.md").read_text().strip(), "verify current checks and release")
        self.missing, self.scopes = [], {self.key:{}}
        for tid, target in declared.items():
            index = gates["deliveries"].get(target["repo"], {}).get("targets", {})
            self.ensure(index.get(tid), "missing delivery for "+tid)
            if target["repo"] == self.repo:
                self.archived_target(folder, target, index[tid], result["scopes"]["coding"])
        result["scopes"].update(self.scopes[self.key])
        result.update(allowed=not self.missing, missing=self.missing)
        if self.args.seal and not self.missing:
            if self.ws.binding:
                result["allSealed"] = self.iso.seal(self.ws, checked)
            else:
                with self.iso.lock(folder):
                    self.ensure(self.iso.evidence(folder) == checked, "evidence changed before sealing")
                    file = folder/"archive-seals.json"
                    old = self.iso.load(file)
                    seals = dict(old or {})
                    seals[self.repo] = checked
                    self.iso.save(file, seals, old)
                    result["allSealed"] = set(seals) == repos and set(seals.values()) == {checked}
        return result

    def run(self):
        action = self.args.action
        expect(all(getattr(self.args, k) is None for k in ("base", "reason", "generation", "commit"))
               and (self.args.path is not None) == (action in ("stage", "export"))
               and (self.args.observed_base is None or self.args.command == "check")
               and (not self.args.seal or action == "archive"), "unexpected or missing release option")
        if self.args.command == "release":
            expect(action in ("status", "plan", "stage", "freeze", "export", "begin", "record", "recover")
                   and bool(self.rid) == (action in ("export", "begin", "record", "recover")),
                   "check release action and --release")
        if self.args.command == "check" and self.args.action == "archive":
            expect(not (self.args.input or self.rid or self.args.observed_base), "use archived evidence")
            return self.archive()
        self.load_input()
        if self.args.action == "status":
            return self.status()
        if self.args.action in ("plan", "stage", "freeze"):
            result = self.plan()
            if self.args.action == "plan":
                return result
            self.ensure(self.members and self.data.get("plan") == self.plan_id, "stale release plan")
            return self.stage() if self.args.action == "stage" else self.freeze()
        self.load_manifest()
        if self.args.action == "export":
            return self.export()
        if self.args.action == "begin":
            return self.begin()
        if self.args.action in ("record", "recover"):
            return self.record()
        if self.args.command == "check":
            return self.evaluate(self.args.action == "production")
        raise ValueError("unsupported release action")


def dispatch(flow, args, root):
    release = Release(flow, args, root)
    try:
        return release.run()
    except release.iso.Blocked as exc:
        if "stale" in str(exc):
            return dict(version=1, allowed=False, state="stale", next="plan", missing=[str(exc)])
        raise
    except OSError as exc:
        if args.action in ("begin", "record", "recover", "stage", "freeze", "export"):
            raise flow.installer.Problem("核对发布记录、操作结果与工作区后再恢复", 6) from exc
        raise
    except ValueError as exc:
        raise flow.Invalid(str(exc)) from exc
