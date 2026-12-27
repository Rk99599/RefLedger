import contextlib
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import stat
import tempfile
import unittest
from unittest.mock import patch

from refledger.cli import main
from refledger.core import AuditError, capture, compare, read_snapshot, validate


def git(path, *args, input=None):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return subprocess.run(["git", "-C", str(path), "-c", "user.name=Fixture",
                           "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false",
                           *args], input=input, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          check=True, env=env).stdout.strip()


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.repo = self.base / "source with spaces"
        self.repo.mkdir()
        git(self.repo, "init", "-b", "main")

    def commit(self, name="data.bin", content=b"x", message="fixture"):
        (self.repo / name).write_bytes(content)
        git(self.repo, "add", "--", name)
        git(self.repo, "commit", "-m", message)
        return git(self.repo, "rev-parse", "HEAD").decode()

    def audit(self, **kwargs):
        return capture(self.repo, **kwargs)

    def test_empty(self):
        result = self.audit()
        self.assertEqual(result["refs"], {})
        self.assertEqual(sum(result["object_counts"].values()), 0)
        self.assertEqual(result["symbolic_head"], "refs/heads/main")
        self.assertEqual(validate(result), result)

    def test_deleted_historical_blob_and_boundary(self):
        self.commit(content=b"A" * 128)
        git(self.repo, "rm", "data.bin")
        git(self.repo, "commit", "-m", "delete")
        result = self.audit(limit=128)
        self.assertEqual(result["object_counts"]["blob"], 1)
        self.assertEqual(result["oversized_blobs"][0]["bytes"], 128)
        self.assertEqual(self.audit(limit=129)["oversized_blobs"], [])
        self.assertEqual(result["blob_bytes"], 128)

    def test_impossible_blob_totals_rejected(self):
        self.commit(content=b"A" * 6)
        self.commit(name="small.bin", content=b"abc")
        self.commit(name="empty.bin", content=b"")
        for limit, impossible_total in ((7, 19), (4, 13), (1, 10)):
            with self.subTest(limit=limit):
                snapshot = self.audit(limit=limit)
                self.assertEqual(validate(snapshot), snapshot)
                bad = dict(snapshot, blob_bytes=impossible_total)
                with self.assertRaises(AuditError):
                    validate(bad)
                path = self.base / "impossible.json"
                path.write_text(json.dumps(bad), encoding="utf-8")
                with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(main(["validate", str(path)]), 2)
                self.assertEqual(out.getvalue(), "")

    def test_deduplicate_blob_across_refs(self):
        self.commit(content=b"A" * 16)
        git(self.repo, "branch", "other")
        git(self.repo, "tag", "light")
        git(self.repo, "tag", "-a", "annotated", "-m", "tag")
        result = self.audit(limit=16)
        self.assertEqual(result["object_counts"]["blob"], 1)
        self.assertEqual(result["object_counts"]["tag"], 1)
        self.assertEqual(len(result["oversized_blobs"]), 1)
        self.assertEqual(self.audit(scope="heads")["object_counts"]["tag"], 0)

    def test_tag_to_blob(self):
        self.commit()
        oid = git(self.repo, "hash-object", "-w", "--stdin", input=b"standalone").decode()
        git(self.repo, "tag", "blob", oid)
        result = self.audit(limit=5)
        self.assertIn({"oid": oid, "bytes": 10}, result["oversized_blobs"])

    def test_unreachable_and_untracked_excluded(self):
        self.commit()
        git(self.repo, "hash-object", "-w", "--stdin", input=b"z" * 500)
        (self.repo / "untracked").write_bytes(b"q" * 500)
        self.assertEqual(self.audit(limit=100)["oversized_blobs"], [])

    def test_mirror_and_packed_objects(self):
        self.commit()
        git(self.repo, "tag", "-a", "v1", "-m", "tag")
        target = self.base / "mirror.git"
        git(self.base, "clone", "--mirror", str(self.repo), str(target))
        git(target, "gc")
        self.assertTrue(compare(self.audit(), capture(target), check_head=True)["matched"])

    def test_changed_missing_and_extra(self):
        self.commit()
        git(self.repo, "branch", "gone")
        source = self.audit()
        self.commit(content=b"second")
        git(self.repo, "branch", "-D", "gone")
        git(self.repo, "branch", "added")
        outcome = compare(source, self.audit())
        self.assertFalse(outcome["matched"])
        self.assertEqual(outcome["missing_refs"], ["refs/heads/gone"])
        self.assertEqual(outcome["extra_refs"], ["refs/heads/added"])
        self.assertEqual(outcome["changed_refs"][0]["ref"], "refs/heads/main")

    def test_extra_policy_and_head(self):
        self.commit()
        source = self.audit()
        git(self.repo, "checkout", "-b", "other")
        target = self.audit()
        self.assertFalse(compare(source, target)["matched"])
        self.assertTrue(compare(source, target, allow_extra=True)["matched"])
        self.assertFalse(compare(source, target, allow_extra=True, check_head=True)["matched"])

    def test_wrong_limit_and_scope(self):
        with self.assertRaises(AuditError):
            compare(self.audit(limit=1), self.audit(limit=2))
        with self.assertRaises(AuditError):
            compare(self.audit(scope="heads"), self.audit())

    def test_shallow_rejected(self):
        self.commit()
        self.commit(content=b"second")
        target = self.base / "shallow"
        git(self.base, "clone", "--depth=1", self.repo.as_uri(), str(target))
        with self.assertRaisesRegex(AuditError, "Shallow"):
            capture(target)

    def test_partial_rejected(self):
        git(self.repo, "config", "remote.origin.promisor", "true")
        with self.assertRaisesRegex(AuditError, "Partial"):
            self.audit()

    def test_missing_blob_rejected(self):
        self.commit()
        oid = git(self.repo, "rev-parse", "HEAD:data.bin").decode()
        loose_object = self.repo / ".git" / "objects" / oid[:2] / oid[2:]
        # Git marks loose objects read-only; Windows requires a writable fixture before unlink.
        loose_object.chmod(stat.S_IREAD | stat.S_IWRITE)
        loose_object.unlink()
        with self.assertRaises(AuditError):
            self.audit()

    def test_nested_path_rejected(self):
        nested = self.repo / "nested"
        nested.mkdir()
        with self.assertRaisesRegex(AuditError, "root"):
            capture(nested)

    def test_read_only(self):
        self.commit()
        before = {p.relative_to(self.repo): p.read_bytes() for p in self.repo.rglob("*") if p.is_file()}
        self.audit()
        after = {p.relative_to(self.repo): p.read_bytes() for p in self.repo.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_ignores_inherited_git_dir(self):
        self.commit()
        with patch.dict(os.environ, {"GIT_DIR": str(self.base / "nonexistent")}):
            self.assertEqual(len(self.audit()["refs"]), 1)

    def test_replacement_objects_ignored(self):
        first = self.commit(content=b"one")
        second = self.commit(content=b"two")
        before = self.audit()
        git(self.repo, "replace", first, second)
        self.assertEqual(before, self.audit())

    def test_deterministic(self):
        self.commit()
        self.assertEqual(self.audit(), self.audit())

    def test_malformed_and_duplicate_json(self):
        report = self.audit()
        for key, value in [("schema", True), ("refs", []), ("scope", []),
                           ("limit_bytes_inclusive", 0), ("oversized_blobs", [{}])]:
            mutated = copy.deepcopy(report)
            mutated[key] = value
            with self.subTest(key=key), self.assertRaises(AuditError):
                validate(mutated)
        path = self.base / "bad.json"
        path.write_text('{"schema": 1, "schema": 1}', encoding="utf-8")
        with self.assertRaisesRegex(AuditError, "Duplicate"):
            read_snapshot(path)

    def test_cli_exit_codes(self):
        self.commit(content=b"x" * 10)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(main(["scan", str(self.repo), "--limit-bytes", "10"]), 1)
        self.assertEqual(json.loads(output.getvalue())["oversized_blobs"][0]["bytes"], 10)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["scan", str(self.repo)]), 0)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["scan", str(self.repo), "--timeout", "nan"]), 2)
            self.assertEqual(main(["scan", str(self.base / "missing")]), 2)

    def test_cli_compare(self):
        self.commit()
        before = self.base / "before.json"
        after = self.base / "after.json"
        before.write_text(json.dumps(self.audit()), encoding="utf-8")
        after.write_text(before.read_text(), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["compare", str(before), str(after)]), 0)
            self.commit(content=b"changed")
            after.write_text(json.dumps(self.audit()), encoding="utf-8")
            self.assertEqual(main(["compare", str(before), str(after)]), 1)

    def test_cli_validate_valid_and_invalid(self):
        self.commit()
        path = self.base / "snapshot.json"
        path.write_text(json.dumps(self.audit()), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["validate", str(path)]), 0)
        self.assertEqual(json.loads(output.getvalue()), {"valid": True, "schema": 1})
        # A valid snapshot with a policy violation is still structurally valid.
        path.write_text(json.dumps(self.audit(limit=1)), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["validate", str(path)]), 0)
        self.assertTrue(json.loads(output.getvalue())["valid"])
        path.write_text('{"schema":1,"schema":1}', encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(main(["validate", str(path)]), 2)
        self.assertEqual(output.getvalue(), "")
        self.assertIn("Duplicate", err.getvalue())

    def test_sha256(self):
        other = self.base / "sha256"
        other.mkdir()
        try:
            git(other, "init", "-b", "main", "--object-format=sha256")
        except subprocess.CalledProcessError:
            self.skipTest("Git does not support SHA-256 repositories")
        (other / "file").write_bytes(b"hello")
        git(other, "add", "file")
        git(other, "commit", "-m", "fixture")
        report = capture(other)
        self.assertEqual(report["object_format"], "sha256")
        self.assertEqual(len(report["refs"]["refs/heads/main"]), 64)
        self.assertEqual(validate(report), report)


if __name__ == "__main__":
    unittest.main()
