"""Local attempt journal. The execution platform owns remote CAS and deduplication."""
from contextlib import ExitStack, contextmanager
from copy import deepcopy
import json
from pathlib import Path
import re


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected non-empty evidence or identifier")
    return value


def _digest(value):
    if not re.fullmatch("[0-9a-f]{64}", _text(value)):
        raise ValueError("expected SHA-256 digest")


class Ledger:
    """One physical target across branches and initiating changes.

    The caller holds locked() for read/modify/write sequences. Queries do not
    create directories. Each operation is its own authoritative record, so
    losing a cached index cannot hide an outstanding attempt.
    """

    def __init__(self, iso, common, target_id):
        self.iso = iso
        self.common = common.resolve(strict=True)
        self.target_id = _text(target_id)
        self.folder = self.common / "devflow-releases" / iso.sha(target_id.encode())
        self._operations = self.folder / "operations"
        self._changes = None
        self._check_path(self._operations)

    def _check_path(self, path):
        self.iso.ensure(path.is_absolute() and path == path.resolve() and not path.is_symlink(),
                        f"unsafe release path: {path}")

    @contextmanager
    def locked(self, changes):
        with ExitStack() as locks:
            locks.enter_context(self.iso.lock(self.common))
            storage = self.common / "devflow-isolation"
            self._check_path(storage)
            if storage.exists():
                locks.enter_context(self.iso.lock(storage))
            self._check_path(self.folder)
            self.folder.mkdir(parents=True, exist_ok=True)
            locks.enter_context(self.iso.lock(self.folder))
            roots = sorted(set(changes))
            for path in roots:
                self._check_path(path)
                self.iso.ensure(path.is_dir(), f"missing change directory: {path}")
                locks.enter_context(self.iso.lock(path))
            self._changes = roots
            try:
                yield self
            finally:
                self._changes = None

    def _file(self, operation_id):
        return self._operations / (self.iso.sha(_text(operation_id).encode()) + ".json")

    def _load(self, path):
        self._check_path(path)
        record = self.iso.load(path)
        if record is None:
            return None
        intent = record.get("intent")
        events = record.get("history")
        self.iso.ensure(record.get("version") == 1 and isinstance(intent, dict)
                        and intent.get("targetId") == self.target_id
                        and self._file(intent.get("operationId")) == path
                        and type(record.get("sequence")) is int and type(record.get("complete")) is bool
                        and isinstance(events, list) and "outcome" in record
                        and record["outcome"] == (events[-1] if events else None),
                        f"inconsistent target operation: {path}")
        if events:
            outcome = events[-1]
            self.iso.ensure(isinstance(outcome, dict)
                            and outcome.get("operationId") == intent["operationId"]
                            and self.validate(intent, outcome) == outcome
                            and bool(record.get("writes")) != record["complete"],
                            f"inconsistent target result: {path}")
        else:
            self.iso.ensure(not record["complete"], f"missing outcome: {path}")
        return record

    def get(self, operation_id):
        return self._load(self._file(operation_id))

    def history(self):
        self._check_path(self._operations)
        records = [self._load(path) for path in self._operations.glob("*.json")]
        records.sort(key=lambda item: item["sequence"])
        self.iso.ensure(all(item["sequence"] == i for i, item in enumerate(records)),
                        "incomplete target history, reconcile with execution platform")
        return records

    @staticmethod
    def _pending(records):
        for item in records:
            outcome = item["outcome"] or {}
            failed = item["intent"]["op"] != "merge" and outcome.get("status") == "failed"
            if (not item["complete"] or outcome.get("status") in (None, "unknown")
                    or (failed and outcome.get("recovery", {}).get("result") != "pass")):
                return item["intent"]
        return None

    def pending(self, records=None):
        return self._pending(self.history() if records is None else records)

    def begin(self, intent):
        """True only for a new intent. An existing one may only be queried."""
        ensure = self.iso.ensure
        ensure(self._changes is not None, "lock target before recording an intent")
        ensure(intent.get("targetId") == self.target_id, "different target")
        if intent.get("op") not in ("merge", "deploy", "merge-deploy"):
            raise ValueError("invalid release operation")
        _digest(intent.get("releaseId"))
        self.iso.object_id(intent.get("commit"))
        members = intent.get("members")
        if (not isinstance(members, list) or not members
                or not all(_text(key) for key in members) or len(set(members)) != len(members)):
            raise ValueError("expected unique release members")
        if intent["op"] != "merge":
            _digest(intent.get("artifact"))
        key = intent.get("operationId")
        existing = self.get(key)
        if existing:
            ensure(existing["intent"] == intent, "operationId already bound to another intent")
            return False
        records = self.history()
        ensure(self._pending(records) is None, "query pending operation for this target")
        record = dict(version=1, sequence=len(records), intent=intent,
                      outcome=None, complete=False, history=[])
        self._operations.mkdir(exist_ok=True)
        self.iso.save(self._file(key), record)
        return True

    def validate(self, intent, outcome):
        ensure = self.iso.ensure
        status = outcome.get("status")
        _text(outcome.get("proof"))
        if status not in ("success", "merged", "failed", "unknown", "not-executed"):
            raise ValueError("invalid operation status")
        for name in ("targetId", "releaseId"):
            ensure(outcome.get(name, intent[name]) == intent[name], f"unexpected {name}")
        if "attempt" in outcome:
            ensure(outcome["attempt"] == intent["operationId"], "wrong attempt")
        if status == "merged":
            ensure(intent["op"] == "merge", "deployment needs a production receipt")
            self.iso.object_id(outcome.get("commit"))
        if status == "success":
            ensure(intent["op"] != "merge", "merge cannot be recorded as production")
            _text(outcome.get("receipt"))
            ensure(outcome.get("targetId") == self.target_id
                   and outcome.get("attempt") == intent["operationId"]
                   and outcome.get("commit") == intent["commit"]
                   and outcome.get("artifact") == intent["artifact"], "deployment receipt mismatch")
            smoke = outcome.get("smoke")
            ensure(isinstance(smoke, dict) and set(smoke) == set(intent["members"])
                   and all(result in ("pass", "failed") for result in smoke.values()),
                   "require exact member smoke results")
            if "failed" in smoke.values():
                outcome = dict(outcome, status="failed")
        if "recovery" in outcome:
            recovery = outcome["recovery"]
            ensure(outcome["status"] == "failed" and intent["op"] != "merge"
                   and isinstance(recovery, dict), "recovery requires a failed deployment")
            _text(recovery.get("authorization"))
            _text(recovery.get("proof"))
            self.iso.object_id(recovery.get("base"))
            ensure(recovery.get("result") in ("failed", "pass"), "unknown recovery result")
            if recovery["result"] == "pass" and "expectedBase" in intent:
                ensure(recovery["base"] == intent["expectedBase"], "unverified recovery version")
        return outcome

    @staticmethod
    def _may_append(old, outcome):
        if old is None or old["status"] == "unknown":
            return True
        if old["status"] == "failed" and old.get("recovery", {}).get("result") != "pass":
            # A recovery observation may be appended, never rewrite the failure.
            return ("recovery" in outcome and
                    dict(old, recovery=outcome["recovery"]) == outcome)
        return False

    def _destination(self, path):
        self._check_path(path)
        self.iso.ensure(path.suffix == ".json" and any(root in path.parents for root in self._changes),
                        f"write outside locked changes: {path}")

    def _digest_json(self, data):
        return self.iso.sha(json.dumps(data, sort_keys=True).encode())

    @staticmethod
    def packet_digest(iso, packet):
        # Retain the public single-argument flow.digest envelope used by gates.
        return iso.sha(json.dumps([packet], sort_keys=True).encode())

    def _plan(self, publish, intent, outcome):
        if outcome["status"] in ("unknown", "not-executed"):
            return []
        # publish can read multiple gates and reports. Directory locks do not
        # prevent a person editing one of them while those reads are in flight.
        before = {root: self.iso.evidence(root) for root in self._changes}
        writes = []
        updates = publish(deepcopy(intent), deepcopy(outcome))
        # Publish portable completion markers only after the entire write set.
        for path, value in sorted(updates.items(),
                                  key=lambda item: (item[0].name.endswith(".complete.json"), item[0])):
            self._destination(path)
            if not isinstance(value, dict):
                raise ValueError("expected JSON object for release evidence")
            writes.append(dict(path=str(path), before=self._digest_json(self.iso.load(path)),
                               after=self._digest_json(value), data=value))
        for root, digest in before.items():
            self.iso.ensure(self.iso.evidence(root) == digest, f"concurrent edit, reconcile {root}")
        return writes

    def _apply(self, entry):
        path = Path(entry["path"])
        self._destination(path)
        self.iso.ensure(self._digest_json(entry["data"]) == entry["after"],
                        f"corrupt journal for {path}")
        current = self.iso.load(path)
        fingerprint = self._digest_json(current)
        if fingerprint == entry["after"]:
            return
        self.iso.ensure(fingerprint == entry["before"], f"concurrent edit, reconcile {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        self.iso.save(path, entry["data"], current)

    def record(self, release_id, outcome, publish, *, repair=False):
        """Persist receipt and the complete write set before changing any member."""
        ensure = self.iso.ensure
        ensure(self._changes is not None, "lock target before recording a result")
        key = outcome.get("operationId")
        path = self._file(key)
        previous = self.get(key)
        ensure(previous and previous["intent"]["releaseId"] == release_id,
               "unknown operation or wrong release")
        intent = previous["intent"]
        outcome = self.validate(intent, outcome)
        old = previous["outcome"]
        if outcome != old:
            ensure((old is None or previous["complete"]) and self._may_append(old, outcome),
                   "conflicting or out-of-order receipt")
            writes = self._plan(publish, intent, outcome)
            record = dict(previous, outcome=outcome, complete=not writes, writes=writes,
                          history=previous["history"] + [outcome])
            self.iso.save(path, record, previous)
        elif repair and previous["complete"]:
            # A verified outcome can outlive an individual portable copy. Repair
            # just the missing entries, without appending another attempt/event.
            writes = [entry for entry in self._plan(publish, intent, outcome)
                      if entry["before"] != entry["after"]]
            if not writes:
                return previous
            record = dict(previous, complete=False, writes=writes)
            self.iso.save(path, record, previous)
        else:
            record = previous
        if record["complete"]:
            return record
        for entry in record["writes"]:
            self._apply(entry)
        done = dict(record, complete=True, writes=[])
        self.iso.save(path, done, record)
        return done
