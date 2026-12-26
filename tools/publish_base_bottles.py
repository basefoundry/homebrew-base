#!/usr/bin/env python3
"""Publish only verified tap bottles through a draft, without replacing assets."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import quote
from urllib.request import urlopen

REPOSITORY = "basefoundry/homebrew-base"
FORMULAE = {"base": "1.11.0", "base-bash-libs": "2.2.2"}
TAGS = {"arm64_sequoia", "sequoia"}
VERIFIED_111_BUILDS = {
    "arm64_sequoia": "3511005961b6b80262d06374a1179364e85a3cd6",
    "sequoia": "c97644fa3190532d69af8fd033736164b4c98baa",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inventory(directory, version, build_commit, *, reuse_verified=False):
    require(version == FORMULAE["base"], "This release correction is bounded to Base 1.11.0")
    root_url = f"https://github.com/{REPOSITORY}/releases/download/base-v{version}"
    files = {path.name: path for path in directory.iterdir() if path.is_file()}
    require(len(files) == 8, "Require exactly four bottle JSON files and four tarballs")
    json_files = [path for path in files.values() if path.name.endswith(".bottle.json")]
    require(len(json_files) == 4, "Require four bottle JSON files")
    covered, tarballs = set(), set()
    for path in json_files:
        document = json.loads(path.read_text())
        require(len(document) == 1, "Each platform JSON must name one formula")
        full_name, record = next(iter(document.items()))
        formula, bottle = record["formula"], record["bottle"]
        name = formula["name"]
        require(name in FORMULAE and full_name == f"basefoundry/base/{name}", "Wrong formula identity")
        require(formula["pkg_version"] == FORMULAE[name], "Wrong formula version")
        require(bottle["root_url"] == root_url, "Wrong bottle root URL")
        require(len(bottle["tags"]) == 1, "Each platform JSON must name one bottle tag")
        tag, row = next(iter(bottle["tags"].items()))
        require(tag in TAGS and (name, tag) not in covered, "Unexpected or duplicate architecture")
        expected_build = VERIFIED_111_BUILDS[tag] if reuse_verified else build_commit
        require(formula["tap_git_revision"] == expected_build, "Wrong bottle build revision")
        covered.add((name, tag))
        filename = row["filename"]
        require(Path(filename).name == filename and filename.endswith(".tar.gz"), "Unsafe bottle filename")
        require(filename in files and filename not in tarballs, "Missing or duplicate tarball")
        require(digest(files[filename].read_bytes()) == row["sha256"], "Bottle digest mismatch")
        tarballs.add(filename)
    require(covered == {(name, tag) for name in FORMULAE for tag in TAGS}, "Incomplete formula/architecture matrix")
    require(set(files) == tarballs | {path.name for path in json_files}, "Extra bottle asset")
    return {name: {"path": path, "size": path.stat().st_size, "sha256": digest(path.read_bytes())}
            for name, path in sorted(files.items())}


def verify_reused_formula_sources(commit):
    """Allow only the recorded 1.11 builds with byte-identical source recipes."""
    require(re.fullmatch(r"[0-9a-f]{40}", commit), "Require full source commit")
    blobs = {}
    for name in FORMULAE:
        path = f"Formula/{name}.rb"
        expected = subprocess.check_output(["git", "rev-parse", f"{commit}:{path}"], text=True).strip()
        for build in set(VERIFIED_111_BUILDS.values()):
            actual = subprocess.check_output(["git", "rev-parse", f"{build}:{path}"], text=True).strip()
            require(actual == expected, f"Reused bottle formula differs: {build}:{path}")
        blobs[path] = expected
    return blobs


class GitHub:
    def api(self, method, path, data=None, missing=False):
        args = ["gh", "api", "--method", method, f"repos/{REPOSITORY}/{path}"]
        if data is not None:
            args += ["--input", "-"]
        result = subprocess.run(args, input=None if data is None else json.dumps(data),
                                capture_output=True, text=True, check=False)
        if result.returncode:
            if missing and "HTTP 404" in result.stderr:
                return None
            raise RuntimeError(result.stderr.strip())
        return json.loads(result.stdout)

    def upload(self, tag, path):
        subprocess.run(["gh", "release", "upload", tag, str(path.resolve()), "--repo", REPOSITORY], check=True)

    def download(self, asset, public):
        if public:
            with urlopen(asset["browser_download_url"], timeout=120) as response:
                return response.read()
        return subprocess.check_output(["gh", "api", "--method", "GET",
            f"repos/{REPOSITORY}/releases/assets/{asset['id']}",
            "-H", "Accept: application/octet-stream"])


def verify_assets(github, release, expected, *, public, complete):
    actual = release["assets"]
    require(len({asset["name"] for asset in actual}) == len(actual), "Duplicate remote asset name")
    require({asset["name"] for asset in actual} <= set(expected), "Unexpected remote asset")
    if complete:
        require({asset["name"] for asset in actual} == set(expected), "Incomplete remote inventory")
    for asset in actual:
        require(asset.get("state") == "uploaded", "Remote asset is not fully uploaded")
        staged = expected[asset["name"]]
        require(asset["size"] == staged["size"], "Remote asset size mismatch")
        data = github.download(asset, public)
        require(len(data) == staged["size"] and digest(data) == staged["sha256"], "Remote asset bytes differ")


def check_target(github, version):
    require(version == FORMULAE["base"], "Only the authorized 1.11.0 bottle release is permitted")
    release = github.api("GET", f"releases/tags/base-v{version}", missing=True)
    if release is None:
        matches, page = [], 1
        while True:
            releases = github.api("GET", f"releases?per_page=100&page={page}")
            matches.extend(item for item in releases if item["tag_name"] == f"base-v{version}")
            if len(releases) < 100:
                break
            page += 1
        require(len(matches) <= 1, "Ambiguous bottle release tag")
        if matches:
            release = github.api("GET", f"releases/{matches[0]['id']}")
    require(release is None or release["draft"], "Refusing an already-public bottle release")
    return release


def preflight(github, version):
    release = check_target(github, version)
    require(github.api("GET", "immutable-releases")["enabled"] is True, "Repository immutable releases must be enabled")
    return release


def publish(github, version, commit, branch, expected):
    require(version == FORMULAE["base"], "Only the authorized 1.11.0 bottle release is permitted")
    require(re.fullmatch(r"[0-9a-f]{40}", commit), "Require full commit")
    require(branch != "main" and branch.startswith("ci/100-"), "Require the owning #100 branch")
    tag = f"base-v{version}"
    release = preflight(github, version)
    require(github.api("GET", "git/ref/heads/" + quote(branch, safe="/"))["object"]["sha"] == commit,
            "Remote branch changed before publication")
    for staged in expected.values():
        require(staged["path"].stat().st_size == staged["size"] and
                digest(staged["path"].read_bytes()) == staged["sha256"], "Staged bytes changed")
    if release:
        require(not release["prerelease"] and release["tag_name"] == tag, "Wrong draft release")
        verify_assets(github, release, expected, public=False, complete=False)
    ref = github.api("GET", f"git/ref/tags/{tag}", missing=True)
    if ref is None:
        require(release is None, "Existing draft has no verifiable tag")
        annotation = github.api("POST", "git/tags", {"tag": tag,
            "message": f"Verified Homebrew bottles for Base {version}", "object": commit, "type": "commit",
            "tagger": {"name": "codeforester", "email": "22363102+codeforester@users.noreply.github.com"}})
        github.api("POST", "git/refs", {"ref": f"refs/tags/{tag}", "sha": annotation["sha"]})
        ref = github.api("GET", f"git/ref/tags/{tag}")
    require(ref["object"]["type"] == "tag", "Bottle tag must be annotated")
    annotation = github.api("GET", "git/tags/" + ref["object"]["sha"])
    require(annotation["tag"] == tag and annotation["object"]["type"] == "commit" and
            annotation["object"]["sha"] == commit, "Annotated tag points at another commit")
    if release is None:
        release = github.api("POST", "releases", {"tag_name": tag, "target_commitish": commit,
            "name": f"Base Homebrew bottles {version}", "body": f"Verified bottles at tap commit {commit}.",
            "draft": True, "prerelease": False})
    existing = {asset["name"] for asset in release["assets"]}
    for name, staged in expected.items():
        if name not in existing:
            github.upload(tag, staged["path"])
    release = github.api("GET", f"releases/{release['id']}")
    require(release["draft"], "Draft was published by another actor")
    verify_assets(github, release, expected, public=False, complete=True)
    require(github.api("GET", "git/ref/heads/" + quote(branch, safe="/"))["object"]["sha"] == commit,
            "Remote branch changed during staging")
    github.api("PATCH", f"releases/{release['id']}", {"draft": False})
    release = github.api("GET", f"releases/{release['id']}")
    require(not release["draft"] and not release["prerelease"] and release.get("immutable") is True,
            "Public immutable release readback failed")
    verify_assets(github, release, expected, public=True, complete=True)
    return {"url": release["html_url"], "commit": commit, "tag_object": ref["object"]["sha"],
            "immutable": release.get("immutable"), "assets": {
                name: {key: item[key] for key in ("size", "sha256")} for name, item in expected.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--check-target", action="store_true")
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--build-commit")
    parser.add_argument("--commit")
    parser.add_argument("--branch")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--reuse-verified-1-11-bottles", action="store_true",
                        help="Reuse only the two recorded passing 1.11 platform builds with identical recipes")
    args = parser.parse_args()
    if args.check_target:
        check_target(GitHub(), args.version)
        print("Publication target is unpublished/draft; no publication attempted")
        return
    if args.preflight:
        preflight(GitHub(), args.version)
        print("Target is unpublished/draft and repository immutability is enabled")
        return
    require(all((args.directory, args.build_commit, args.commit, args.branch, args.output)), "Missing publication argument")
    require(subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() == args.commit,
            "Local HEAD changed")
    require(subprocess.check_output(["git", "rev-parse", args.commit + "^"], text=True).strip() == args.build_commit,
            "Bottle metadata commit must directly follow the source revision")
    changed = set(subprocess.check_output(["git", "diff", "--name-only", args.build_commit, args.commit], text=True).splitlines())
    require(changed and changed <= {"Formula/base.rb", "Formula/base-bash-libs.rb"}, "Unexpected metadata commit changes")
    subprocess.run(["git", "diff", "--exit-code", "HEAD"], check=True)
    source_blobs = verify_reused_formula_sources(args.build_commit) if args.reuse_verified_1_11_bottles else None
    expected = inventory(args.directory, args.version, args.build_commit,
                         reuse_verified=args.reuse_verified_1_11_bottles)
    result = publish(GitHub(), args.version, args.commit, args.branch, expected)
    if source_blobs is not None:
        result["bottle_build_commits"] = VERIFIED_111_BUILDS
        result["source_formula_blobs"] = source_blobs
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
