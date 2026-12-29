"""Independent archiving when two releases share only one repository."""
import unittest

import test_release
from test_release import git, read, write


class ReleaseTargets(unittest.TestCase):
    def client(self, service):
        client = test_release.Release()
        client.tmp = service.tmp/"client-work"
        client.tmp.mkdir()
        client.repo = client.tmp/"client"
        git(service.repo, "clone", "-q", "--no-hardlinks", "--single-branch",
            "--branch", "main", service.repo, client.repo)
        git(client.repo, "config", "user.name", "Test")
        git(client.repo, "config", "user.email", "test@example.org")
        git(client.repo, "config", "commit.gpgsign", "false")
        client.spec, client.changes = service.spec, service.changes
        client.key, client.rid = "b", None
        client.base = git(client.repo, "rev-parse", "HEAD")
        client.target = dict(service.target, repoId="team/client", repo="client",
                             targetId="prod/client")
        client.paths = {"b": client.tmp/"b"}
        client.data = dict(version=1, target=client.target, associations=[], dependencies=[],
                           observed=dict(main=client.base, base=client.base, revision="client0",
                                         mainProof="client main", baseProof="deployed client"))
        return client

    def approve_client(self, client, action):
        request = client.gate(action)
        self.assertEqual(request["missing"], [f"b: {action}"])
        index = client.changes/"b/gates.json"
        gates = read(index)
        gates["approvals"].append(dict(
            action=action, status="approved", repo=client.target["repo"],
            date="2026-12-29", reference="fixture decision", targetId=client.target["targetId"],
            scope=request["memberScopes"]["b"][action], group=request["groups"][action]))
        write(index, gates)
        client.gate(action, 0)

    def test_second_repository_can_finish_after_first_member_is_archived(self):
        service = test_release.Release()
        self.addCleanup(service.doCleanups)
        service.setUp()
        client = self.client(service)
        service.prepare()
        service.merge()
        service.add_source("b")
        folder = service.changes/"b"
        write(folder/"releases/targets.json", dict(version=1, targets=[service.target, client.target]))
        client.cli("workspace", "start", "--base", client.base, "--path", client.paths["b"],
                   root=client.repo)
        (client.paths["b"]/"b").write_text("client progress")

        service.prepare()
        self.assertEqual(service.members, ["a", "b"])
        service.merge()
        service.production()
        service.approve("production")
        service.run_action("begin")
        service.success()
        first = read(folder/"gates.json")["deliveries"]["service"]
        self.assertEqual(first, read(service.changes/"a/gates.json")["deliveries"]["service"])
        blocked = service.cli("check", "archive", "--seal", code=3)
        self.assertIn(client.target["targetId"], str(blocked["missing"]))
        self.assertFalse((folder/"archive-seals.json").exists())

        self.assertTrue(service.cli("check", "archive", "--seal", key="a")["allSealed"])
        archived = service.changes/"archive/2026-12-29-a"
        archived.parent.mkdir()
        (service.changes/"a").rename(archived)
        service.cli("workspace", "release", "--path", archived, key="a", root=service.repo)
        self.assertEqual((client.paths["b"]/"b").read_text(), "client progress")
        self.assertEqual(read(folder/"gates.json")["deliveries"]["service"], first)

        head = client.commit(client.paths["b"], "b", "client progress")
        candidate = client.cli("candidate", "inspect")
        with (folder/"review.md").open("a") as stream:
            stream.write(f"reviewed client 1 {head} {candidate['digest']} client review\n")
        client.data["source"] = dict(change="b", base=client.base, commit=head,
                                     diff=candidate["digest"], generation=1, review="client review")
        client.prepare()
        self.assertEqual(client.members, ["b"])
        self.approve_client(client, "prepare-release")
        client.run_action("begin")
        git(client.repo, "merge", "--ff-only", "-q", client.h)
        client.data["observed"]["main"] = client.h
        client.record("merged", commit=client.h)
        client.production(attempt="client-1")
        self.approve_client(client, "production")
        client.run_action("begin")
        client.success()

        self.assertEqual(read(folder/"gates.json")["deliveries"]["service"], first)
        self.assertFalse(service.cli("check", "archive", "--seal")["allSealed"])
        self.assertTrue(client.cli("check", "archive", "--seal")["allSealed"])
        seals = read(folder/"archive-seals.json")
        self.assertEqual(set(seals), {"service", "client"})
        self.assertEqual(seals["service"], seals["client"])

    def test_single_branch(self):
        case = test_release.Release()
        self.addCleanup(case.doCleanups)
        case.setUp(bound=False)
        case.prepare()
        case.approve()
        case.assertEqual(case.run_action("begin")["next"], "merge")
        git(case.repo, "switch", "-q", "main")
        git(case.repo, "merge", "--ff-only", "-q", case.h)
        case.data["observed"]["main"] = case.h
        case.record("merged", commit=case.h)
        case.production()
        case.approve("production")
        case.run_action("begin")
        case.success()
        case.assertTrue(case.cli("check", "archive", "--seal")["allSealed"])
        case.assertFalse((case.changes/"a/isolation.json").exists())
