import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("publisher", Path(__file__).parents[1] / "tools/publish_base_bottles.py")
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)
COMMIT = "a" * 40
BUILD = "c" * 40
BRANCH = "ci/100-20261226-distribute-base-v1-11-0-through-homebrew"


class FakeGitHub:
    def __init__(self):
        self.release = None
        self.ref = None
        self.annotation = None
        self.branch = COMMIT
        self.enabled = True
        self.data = {}
        self.calls = []
        self.change_branch_after_upload = False

    def api(self, method, path, data=None, missing=False):
        self.calls.append((method, path, data))
        if path == "immutable-releases":
            return {"enabled": self.enabled}
        if path.startswith("git/ref/heads/"):
            return {"object": {"sha": self.branch}}
        if path.startswith("git/ref/tags/"):
            return copy.deepcopy(self.ref)
        if method == "GET" and path.startswith("git/tags/"):
            return copy.deepcopy(self.annotation)
        if path.startswith("releases/tags/"):
            return copy.deepcopy(self.release)
        if method == "GET" and path.startswith("releases?"):
            return [] if self.release is None else [copy.deepcopy(self.release)]
        if method == "GET" and path == "releases/1":
            return copy.deepcopy(self.release)
        if method == "POST" and path == "git/tags":
            self.annotation = {"sha": "b" * 40, "tag": data["tag"], "object": {"type": "commit", "sha": data["object"]}}
            return copy.deepcopy(self.annotation)
        if method == "POST" and path == "git/refs":
            self.ref = {"object": {"type": "tag", "sha": data["sha"]}}
            return copy.deepcopy(self.ref)
        if method == "POST" and path == "releases":
            self.release = {"id": 1, "tag_name": data["tag_name"], "draft": data["draft"],
                "prerelease": False, "assets": [], "html_url": "https://example.invalid/release"}
            return copy.deepcopy(self.release)
        if method == "PATCH" and path == "releases/1":
            self.release.update(draft=False, immutable=True)
            return copy.deepcopy(self.release)
        raise AssertionError((method, path))

    def upload(self, tag, path):
        assert self.release["draft"]
        assert path.name not in {asset["name"] for asset in self.release["assets"]}
        self.calls.append(("UPLOAD", path.name, None))
        asset_id = len(self.data) + 1
        self.data[asset_id] = path.read_bytes()
        self.release["assets"].append({"id": asset_id, "name": path.name, "size": path.stat().st_size, "state": "uploaded"})
        if self.change_branch_after_upload:
            self.branch = "d" * 40

    def download(self, asset, public):
        self.calls.append(("DOWNLOAD", asset["name"], public))
        return self.data[asset["id"]]


class PublicationTests(unittest.TestCase):
    name = "base"
    version = "1.11.0"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        name, version = self.name, self.version
        for tag in publisher.TAGS:
            filename = f"{name}-{version}.{tag}.bottle.tar.gz"
            blob = (name + tag).encode()
            (self.root / filename).write_bytes(blob)
            record = {f"basefoundry/base/{name}": {
                "formula": {"name": name, "pkg_version": version, "tap_git_revision": BUILD},
                "bottle": {"root_url": f"https://github.com/basefoundry/homebrew-base/releases/download/{name}-v{version}",
                    "tags": {tag: {"filename": filename, "sha256": publisher.digest(blob)}}}}}
            (self.root / f"{name}--{version}.{tag}.bottle.json").write_text(json.dumps(record))
        self.expected = publisher.inventory(self.root, self.version, BUILD, formula_name=self.name)
        self.github = FakeGitHub()

    def publish(self):
        return publisher.publish(self.github, self.version, COMMIT, BRANCH, self.expected, formula_name=self.name)

    def mutations(self):
        return [call for call in self.github.calls if call[0] in {"POST", "PATCH", "UPLOAD"}]

    def stage_draft(self, names):
        self.github.api("POST", "git/tags", {"tag": f"{self.name}-v{self.version}", "object": COMMIT})
        self.github.api("POST", "git/refs", {"sha": "b" * 40})
        self.github.api("POST", "releases", {"tag_name": f"{self.name}-v{self.version}", "draft": True})
        for name in names:
            self.github.upload(f"{self.name}-v{self.version}", self.expected[name]["path"])
        self.github.calls.clear()

    def test_draft_upload_readback_then_immutable_publication(self):
        result = self.publish()
        self.assertTrue(result["immutable"])
        self.assertEqual(len(result["assets"]), 4)
        tag_data = next(c[2] for c in self.github.calls if c[:2] == ("POST", "git/tags"))
        self.assertEqual(tag_data["tagger"]["email"], "22363102+codeforester@users.noreply.github.com")
        calls = self.github.calls
        draft = next(i for i, c in enumerate(calls) if c[:2] == ("POST", "releases"))
        uploaded = [i for i, c in enumerate(calls) if c[0] == "UPLOAD"]
        published = next(i for i, c in enumerate(calls) if c[0] == "PATCH")
        self.assertLess(draft, min(uploaded))
        self.assertLess(max(uploaded), published)
        self.assertEqual(sum(c[0] == "DOWNLOAD" and c[2] is False for c in calls), 4)
        self.assertEqual(sum(c[0] == "DOWNLOAD" and c[2] is True for c in calls), 4)

    def test_draft_hidden_from_tag_endpoint_resumes_by_id(self):
        class HiddenDraft(FakeGitHub):
            def api(self, method, path, data=None, missing=False):
                if method == "GET" and path.startswith("releases/tags/"):
                    return None
                return super().api(method, path, data, missing)
        self.github = HiddenDraft()
        self.stage_draft(list(self.expected)[:2])
        result = self.publish()
        self.assertTrue(result["immutable"])
        self.assertFalse(any(c[:2] == ("POST", "releases") for c in self.github.calls))
        self.assertEqual(sum(c[0] == "UPLOAD" for c in self.github.calls), 2)
        self.assertTrue(any(c[:2] == ("GET", "releases/1") for c in self.github.calls))

    def test_public_release_hidden_from_tag_endpoint_is_still_refused(self):
        self.stage_draft([])
        self.github.release["draft"] = False
        api = self.github.api
        def hidden(method, path, data=None, missing=False):
            if method == "GET" and path.startswith("releases/tags/"):
                return None
            return api(method, path, data, missing)
        self.github.api = hidden
        with self.assertRaisesRegex(ValueError, "already-public"):
            self.publish()
        self.assertEqual(self.mutations(), [])

    def test_public_release_is_refused_without_mutation(self):
        self.stage_draft([])
        self.github.release["draft"] = False
        with self.assertRaisesRegex(ValueError, "already-public"):
            self.publish()
        self.assertEqual(self.mutations(), [])

    def test_disabled_immutability_is_refused(self):
        self.github.enabled = False
        with self.assertRaisesRegex(ValueError, "immutable releases"):
            self.publish()
        self.assertEqual(self.mutations(), [])

    def test_non_boolean_immutability_is_refused(self):
        for value in (None, "true", 1, {}, []):
            with self.subTest(value=value):
                self.github.enabled = value
                with self.assertRaisesRegex(ValueError, "immutable releases"):
                    self.publish()
                self.assertEqual(self.mutations(), [])

    def test_non_uploaded_existing_asset_is_refused_without_mutation(self):
        for state in ("starter", "uploading", None):
            with self.subTest(state=state):
                self.github = FakeGitHub()
                self.stage_draft(list(self.expected)[:1])
                self.github.release["assets"][0]["state"] = state
                with self.assertRaisesRegex(ValueError, "fully uploaded"):
                    self.publish()
                self.assertEqual(self.mutations(), [])

    def test_incomplete_new_upload_keeps_release_draft(self):
        upload = self.github.upload

        def incomplete_upload(tag, path):
            upload(tag, path)
            self.github.release["assets"][-1]["state"] = "starter"

        self.github.upload = incomplete_upload
        with self.assertRaisesRegex(ValueError, "fully uploaded"):
            self.publish()
        self.assertTrue(self.github.release["draft"])
        self.assertFalse(any(call[0] == "PATCH" for call in self.github.calls))

    def test_wrong_remote_branch_is_refused(self):
        self.github.branch = "d" * 40
        with self.assertRaisesRegex(ValueError, "branch changed"):
            self.publish()
        self.assertEqual(self.mutations(), [])

    def test_wrong_scope_and_short_commit_are_refused(self):
        for version, commit, branch in [("1.12.0", COMMIT, BRANCH), ("1.11.0", "abc", BRANCH), ("1.11.0", COMMIT, "main")]:
            with self.assertRaises(ValueError):
                publisher.publish(self.github, version, commit, branch, self.expected, formula_name=self.name)
        self.assertEqual(self.mutations(), [])

    def test_changed_staged_bytes_are_refused(self):
        next(iter(self.expected.values()))["path"].write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Staged bytes"):
            self.publish()
        self.assertEqual(self.mutations(), [])

    def test_matching_draft_resumes_only_missing_assets(self):
        names = list(self.expected)[:2]
        self.stage_draft(names)
        self.publish()
        uploaded = [c[1] for c in self.github.calls if c[0] == "UPLOAD"]
        self.assertEqual(set(uploaded), set(self.expected) - set(names))

    def test_existing_draft_bytes_are_checked_before_upload(self):
        self.stage_draft(list(self.expected)[:1])
        self.github.data[1] = b"wrong"
        with self.assertRaisesRegex(ValueError, "bytes differ"):
            self.publish()
        self.assertEqual(self.mutations(), [])

    def test_extra_remote_asset_is_refused(self):
        self.stage_draft([])
        self.github.release["assets"] = [{"name": "unexpected"}]
        with self.assertRaisesRegex(ValueError, "Unexpected remote"):
            self.publish()
        self.assertEqual(self.mutations(), [])

    def test_lightweight_or_wrong_target_tag_is_refused(self):
        for wrong in ["lightweight", "target"]:
            with self.subTest(wrong=wrong):
                self.github = FakeGitHub()
                self.stage_draft([])
                if wrong == "lightweight":
                    self.github.ref["object"]["type"] = "commit"
                else:
                    self.github.annotation["object"]["sha"] = "d" * 40
                with self.assertRaises(ValueError):
                    self.publish()
                self.assertEqual(self.mutations(), [])

    def test_branch_race_keeps_release_draft(self):
        self.github.change_branch_after_upload = True
        with self.assertRaisesRegex(ValueError, "branch changed during"):
            self.publish()
        self.assertTrue(self.github.release["draft"])
        self.assertFalse(any(c[0] == "PATCH" for c in self.github.calls))

    def test_missing_changed_or_extra_local_assets_are_refused(self):
        extra = self.root / "unexpected.bottle.json"
        extra.write_text("{}")
        with self.assertRaises(ValueError):
            publisher.inventory(self.root, self.version, BUILD, formula_name=self.name)
        extra.unlink()
        bottle = next(self.root.glob("*.tar.gz"))
        bottle.write_bytes(b"wrong")
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            publisher.inventory(self.root, self.version, BUILD, formula_name=self.name)
        bottle.unlink()
        with self.assertRaises(ValueError):
            publisher.inventory(self.root, self.version, BUILD, formula_name=self.name)

    def test_wrong_formula_cannot_share_a_release(self):
        other = "base" if self.name == "base-bash-libs" else "base-bash-libs"
        with self.assertRaisesRegex(ValueError, "formula identity"):
            publisher.inventory(self.root, self.version, BUILD, formula_name=other)

    def test_rebuild_must_match_filename(self):
        path = next(self.root.glob("*.bottle.json"))
        record = json.loads(path.read_text())
        next(iter(record.values()))["bottle"]["rebuild"] = 1
        path.write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError, "filename"):
            publisher.inventory(self.root, self.version, BUILD, formula_name=self.name)

    def test_wrong_build_revision_and_version_are_refused(self):
        with self.assertRaisesRegex(ValueError, "build revision"):
            publisher.inventory(self.root, self.version, "d" * 40, formula_name=self.name)
        with self.assertRaisesRegex(ValueError, "formula version"):
            publisher.inventory(self.root, "1.12.0", BUILD, formula_name=self.name)


    def test_independent_release_tags_and_sources(self):
        for name, url in [
            ("base", "archive/refs/tags/v1.12.3.tar.gz"),
            ("base-bash-libs", "releases/download/v1.12.3/base-bash-libs-v1.12.3.tar.gz"),
        ]:
            text = f'  url "https://github.com/basefoundry/{name}/{url}"\n  sha256 "{BUILD + "a"*24}"\n'
            self.assertEqual(publisher.source_identity(name, text)[0], "1.12.3")
            self.assertEqual(publisher.release_tag(name, "1.12.3"), f"{name}-v1.12.3")
            for bad in [text + "  bottle do", text.replace("basefoundry/", "other/"), text + text]:
                with self.assertRaises(ValueError):
                    publisher.source_identity(name, bad)

    def test_metadata_matches_only_selected_formula(self):
        tag = publisher.release_tag(self.name, self.version)
        source = "class Recipe\n  def install\n"
        rows = "".join(f'    sha256 cellar: :any_skip_relocation, {arch}: "{publisher.digest((self.name+arch).encode())}"\n'
                       for arch in publisher.TAGS)
        updated = f'class Recipe\n  bottle do\n    root_url "https://github.com/basefoundry/homebrew-base/releases/download/{tag}"\n{rows}  end\n\n  def install\n'
        publisher.validate_stanza(source, updated, self.name, self.version, self.expected)
        for bad in [updated + "extra", updated.replace("sequoia", "other"), updated.replace(tag, "wrong")]:
            with self.assertRaises(ValueError):
                publisher.validate_stanza(source, bad, self.name, self.version, self.expected)


class LibraryRelease(PublicationTests):
    name = "base-bash-libs"
    version = "2.3.0"


if __name__ == "__main__":
    unittest.main()
