"""Schema interoperability checks; no third-party runtime dependency."""
import copy
import importlib.resources
import json
from pathlib import Path
import tempfile
import unittest

from refledger.core import AuditError, capture, read_snapshot, validate
from test_refledger import git

try:
    from jsonschema import Draft202012Validator
except ImportError:
    Draft202012Validator = None

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "docs" / "examples"


@unittest.skipIf(Draft202012Validator is None, "Install the test extra to validate JSON Schema")
class SnapshotSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        resource = importlib.resources.files("refledger").joinpath("schemas").joinpath("snapshot-v1.schema.json")
        cls.schema = json.loads(resource.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(cls.schema)
        cls.validator = Draft202012Validator(cls.schema)
        cls.sample = read_snapshot(EXAMPLES / "snapshot-v1.json")

    def test_sample_valid_and_invalid(self):
        self.validator.validate(self.sample)
        bad = json.loads((EXAMPLES / "snapshot-v1-invalid.json").read_text(encoding="utf-8"))
        self.assertFalse(self.validator.is_valid(bad))
        with self.assertRaises(AuditError):
            validate(bad)

    def test_required_fields_and_types(self):
        variants = []
        for key in self.sample:
            bad = copy.deepcopy(self.sample)
            del bad[key]
            variants.append(bad)
        for key, value in [("schema", True), ("object_format", "md5"),
                           ("limit_bytes_inclusive", 0), ("scope", "all"),
                           ("object_counts", {}), ("oversized_blobs", [{}]),
                           ("unexpected", 0)]:
            variants.append(dict(self.sample, **{key: value}))
        for bad in variants:
            with self.subTest(bad=bad):
                self.assertFalse(self.validator.is_valid(bad))
                with self.assertRaises(AuditError):
                    validate(bad)

    def test_scope_and_oid_format(self):
        tagged = copy.deepcopy(self.sample)
        tagged["refs"]["refs/tags/test"] = next(iter(tagged["refs"].values()))
        self.validator.validate(tagged)
        validate(tagged)
        for bad in [dict(tagged, scope="heads"),
                    dict(tagged, object_format="sha256")]:
            self.assertFalse(self.validator.is_valid(bad))
            with self.assertRaises(AuditError):
                validate(bad)

    def test_semantic_checks_remain_authoritative(self):
        bad = dict(self.sample, largest_blob_bytes=self.sample["blob_bytes"] + 1)
        self.validator.validate(bad)  # Cross-field arithmetic is outside the schema.
        with self.assertRaises(AuditError):
            validate(bad)
        bad = copy.deepcopy(self.sample)
        bad["oversized_blobs"].append(dict(bad["oversized_blobs"][0], bytes=5))
        self.validator.validate(bad)  # Same OID with different sizes is not a duplicate JSON item.
        with self.assertRaises(AuditError):
            validate(bad)

    def test_live_capture_both_formats_and_scopes(self):
        with tempfile.TemporaryDirectory() as tmp:
            for fmt in ("sha1", "sha256"):
                path = Path(tmp) / fmt
                path.mkdir()
                git(path, "init", "-b", "main", "--object-format=" + fmt)
                self.validator.validate(capture(path))  # Empty repository.
                (path / "fixture.txt").write_bytes(b"synthetic")
                git(path, "add", "fixture.txt")
                git(path, "commit", "-m", "fixture")
                git(path, "tag", "-a", "v1", "-m", "fixture tag")
                for scope in ("heads", "heads-tags"):
                    with self.subTest(fmt=fmt, scope=scope):
                        report = capture(path, scope=scope, limit=1)
                        self.validator.validate(report)
                        validate(report)


if __name__ == "__main__":
    unittest.main()
