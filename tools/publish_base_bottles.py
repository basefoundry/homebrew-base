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
FORMULAE = ("base", "base-bash-libs")
TAGS = {"arm64_sequoia", "sequoia"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def release_tag(name, version):
    require(name in FORMULAE and re.fullmatch(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}", version),
            "Unsupported formula or version")
    return f"{name}-v{version}"


def source_identity(name, text):
    require(name in FORMULAE, "Unknown formula")
    urls = re.findall(r'^  url "([^"]+)"$', text, re.M)
    sums = re.findall(r'^  sha256 "([a-f0-9]{64})"$', text, re.M)
    require(len(urls) == len(sums) == 1 and not re.search(r"^  (?:revision|version|bottle)\b", text, re.M),
            "Require one stable source with no revision, version override or old bottle")
    url = urls[0]
    match = re.search(r"v(\d+\.\d+\.\d+)\.tar\.gz$", url)
    require(match, "Missing release version")
    version = match[1]
    release_tag(name, version)
    suffix = (f"archive/refs/tags/v{version}.tar.gz" if name == "base" else
              f"releases/download/v{version}/{name}-v{version}.tar.gz")
    require(url == f"https://github.com/basefoundry/{name}/{suffix}", "Unexpected source URL")
    return version, url, sums[0]


def upstream(name, text):
    version, url, checksum = source_identity(name, text)
    release = json.loads(subprocess.check_output(
        ["gh", "api", f"repos/basefoundry/{name}/releases/tags/v{version}"], text=True))
    require(release["tag_name"] == "v" + version and release.get("immutable") is True
            and not release["draft"] and not release["prerelease"], "Require immutable upstream release")
    with urlopen(url, timeout=120) as response:
        require(digest(response.read()) == checksum, "Upstream source digest mismatch")
    return version


def inventory(directory, version, build_commit, *, formula_name):
    tag_name = release_tag(formula_name, version)
    require(re.fullmatch(r"[0-9a-f]{40}", build_commit), "Require full build commit")
    root_url = f"https://github.com/{REPOSITORY}/releases/download/{tag_name}"
    files = {path.name: path for path in directory.iterdir()}
    require(all(p.is_file() and not p.is_symlink() for p in files.values()), "Expected regular files")
    require(len(files) == 2 * len(TAGS), "Require a JSON and tarball per architecture")
    json_files = [path for path in files.values() if path.name.endswith(".bottle.json")]
    require(len(json_files) == len(TAGS), "Require a JSON per architecture")
    covered, tarballs = set(), set()
    for path in json_files:
        document = json.loads(path.read_text())
        require(len(document) == 1, "Each platform JSON must name one formula")
        full_name, record = next(iter(document.items()))
        formula, bottle = record["formula"], record["bottle"]
        name = formula["name"]
        require(name == formula_name and full_name == f"basefoundry/base/{name}", "Wrong formula identity")
        require(formula["pkg_version"] == version, "Wrong formula version")
        require(bottle["root_url"] == root_url, "Wrong bottle root URL")
        require(len(bottle["tags"]) == 1, "Each platform JSON must name one bottle tag")
        tag, row = next(iter(bottle["tags"].items()))
        require(tag in TAGS and (name, tag) not in covered, "Unexpected or duplicate architecture")
        require(formula["tap_git_revision"] == build_commit, "Wrong bottle build revision")
        require(path.name == f"{name}--{version}.{tag}.bottle.json", "Wrong JSON filename")
        rebuild = bottle.get("rebuild", 0)
        require(type(rebuild) is int and rebuild >= 0, "Invalid bottle rebuild")
        suffix = f".{rebuild}" if rebuild else ""
        require(row["filename"] == f"{name}-{version}.{tag}.bottle{suffix}.tar.gz", "Wrong bottle filename")
        covered.add((name, tag))
        filename = row["filename"]
        require(Path(filename).name == filename and filename.endswith(".tar.gz"), "Unsafe bottle filename")
        require(filename in files and filename not in tarballs, "Missing or duplicate tarball")
        require(digest(files[filename].read_bytes()) == row["sha256"], "Bottle digest mismatch")
        tarballs.add(filename)
    require(covered == {(formula_name, tag) for tag in TAGS}, "Incomplete formula/architecture matrix")
    require(set(files) == tarballs | {path.name for path in json_files}, "Extra bottle asset")
    return {name: {"path": path, "size": path.stat().st_size, "sha256": digest(path.read_bytes())}
            for name, path in sorted(files.items())}


def validate_stanza(source, updated, name, version, expected):
    tag = release_tag(name, version)
    block = re.search(r'^  bottle do\n(.*?)^  end\n\n', updated, re.M | re.S)
    require(block and updated[:block.start()] + updated[block.end():] == source,
            "Only a new bottle stanza may change")
    lines = block[1].splitlines()
    require(lines.pop(0) == f'    root_url "https://github.com/{REPOSITORY}/releases/download/{tag}"',
            "Wrong stanza URL")
    suffix = ""
    if lines and re.fullmatch(r"    rebuild [1-9]\d*", lines[0]):
        suffix = "." + lines.pop(0).split()[-1]
    seen = set()
    for line in lines:
        match = re.fullmatch(r'    sha256 (?:cellar: :any(?:_skip_relocation)?, )?(\w+): +"([a-f0-9]{64})"', line)
        require(match and match[1] in TAGS - seen, "Unexpected bottle stanza")
        seen.add(match[1])
        filename = f"{name}-{version}.{match[1]}.bottle{suffix}.tar.gz"
        require(filename in expected and expected[filename]["sha256"] == match[2], "Stanza digest mismatch")
    require(seen == TAGS, "Incomplete bottle stanza")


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


def check_target(github, version, name):
    tag = release_tag(name, version)
    release = github.api("GET", f"releases/tags/{tag}", missing=True)
    if release is None:
        matches, page = [], 1
        while True:
            releases = github.api("GET", f"releases?per_page=100&page={page}")
            matches.extend(item for item in releases if item["tag_name"] == tag)
            if len(releases) < 100:
                break
            page += 1
        require(len(matches) <= 1, "Ambiguous bottle release tag")
        if matches:
            release = github.api("GET", f"releases/{matches[0]['id']}")
    require(release is None or release["draft"], "Refusing an already-public bottle release")
    return release


def preflight(github, version, name):
    release = check_target(github, version, name)
    require(github.api("GET", "immutable-releases")["enabled"] is True, "Repository immutable releases must be enabled")
    return release


def publish(github, version, commit, branch, expected, *, formula_name):
    tag = release_tag(formula_name, version)
    require(re.fullmatch(r"[0-9a-f]{40}", commit), "Require full commit")
    require(re.fullmatch(r"ci/[1-9]\d*-\d{8}-[a-z0-9-]+", branch), "Require an issue release branch")
    require(all(filename.startswith((f"{formula_name}--{version}.", f"{formula_name}-{version}."))
                for filename in expected), "Inventory outside release scope")
    release = preflight(github, version, formula_name)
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
            "message": f"Verified Homebrew bottles for {formula_name} {version}", "object": commit, "type": "commit",
            "tagger": {"name": "codeforester", "email": "22363102+codeforester@users.noreply.github.com"}})
        github.api("POST", "git/refs", {"ref": f"refs/tags/{tag}", "sha": annotation["sha"]})
        ref = github.api("GET", f"git/ref/tags/{tag}")
    require(ref["object"]["type"] == "tag", "Bottle tag must be annotated")
    annotation = github.api("GET", "git/tags/" + ref["object"]["sha"])
    require(annotation["tag"] == tag and annotation["object"]["type"] == "commit" and
            annotation["object"]["sha"] == commit, "Annotated tag points at another commit")
    if release is None:
        release = github.api("POST", "releases", {"tag_name": tag, "target_commitish": commit,
            "name": f"{formula_name} Homebrew bottles {version}", "body": f"Verified bottles at tap commit {commit}.",
            "draft": True, "prerelease": False})
    existing = {asset["name"] for asset in release["assets"]}
    for name, staged in expected.items():
        if name not in existing:
            github.upload(tag, staged["path"])
    release = github.api("GET", f"releases/{release['id']}")
    require(release["draft"] and release["tag_name"] == tag and not release["prerelease"], "Draft changed")
    verify_assets(github, release, expected, public=False, complete=True)
    require(github.api("GET", "git/ref/heads/" + quote(branch, safe="/"))["object"]["sha"] == commit,
            "Remote branch changed during staging")
    require(github.api("GET", f"git/ref/tags/{tag}")["object"] == ref["object"], "Tag changed")
    require(github.api("GET", "immutable-releases")["enabled"] is True, "Immutability changed")
    github.api("PATCH", f"releases/{release['id']}", {"draft": False})
    release = github.api("GET", f"releases/{release['id']}")
    require(not release["draft"] and not release["prerelease"] and release.get("immutable") is True,
            "Public immutable release readback failed")
    require(release["tag_name"] == tag and github.api("GET", f"git/ref/tags/{tag}")["object"] == ref["object"], "Public tag changed")
    verify_assets(github, release, expected, public=True, complete=True)
    return {"url": release["html_url"], "commit": commit, "tag_object": ref["object"]["sha"],
            "immutable": release.get("immutable"), "assets": {
                name: {key: item[key] for key in ("size", "sha256")} for name, item in expected.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--formula", required=True, choices=FORMULAE)
    mode = parser.add_mutually_exclusive_group(required=True)
    for flag in ("prepare", "preflight", "publish"):
        mode.add_argument("--" + flag, action="store_true")
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--build-commit")
    parser.add_argument("--commit")
    parser.add_argument("--branch")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    name = args.formula
    path = f"Formula/{name}.rb"
    if args.prepare:
        version = upstream(name, Path(path).read_text())
        check_target(GitHub(), version, name)
        tag = release_tag(name, version)
        print(f"version={version}\nrelease_tag={tag}\nroot_url=https://github.com/{REPOSITORY}/releases/download/{tag}")
        return

    def git(*arguments):
        return subprocess.check_output(["git", *arguments], text=True).strip()

    require(all((args.directory, args.build_commit, args.commit, args.branch)), "Missing publication argument")
    require(all(re.fullmatch("[0-9a-f]{40}", rev) for rev in (args.commit, args.build_commit)), "Require full commits")
    require(git("rev-parse", "HEAD") == args.commit and git("branch", "--show-current") == args.branch,
            "Wrong local branch or commit")
    require(not git("status", "--porcelain"), "Dirty worktree")
    require(git("show", "-s", "--format=%P", args.commit) == args.build_commit, "Wrong metadata parent")
    require(git("diff", "--name-only", args.build_commit, args.commit) == path, "Unexpected metadata changes")
    source = subprocess.check_output(["git", "show", f"{args.build_commit}:{path}"], text=True)
    version = upstream(name, source)
    expected = inventory(args.directory, version, args.build_commit, formula_name=name)
    validate_stanza(source, Path(path).read_text(), name, version, expected)
    manifest = json.loads((args.directory.parent / "bottle-publication-inputs.json").read_text())
    require(manifest["formula"] == name and manifest["version"] == version
            and manifest["branch"] == args.branch and manifest["build_commit"] == args.build_commit
            and manifest["commit"] == args.commit, "Wrong workflow inputs")
    require(manifest["assets"] == {
        key: {"size": row["size"], "sha256": row["sha256"]} for key, row in expected.items()
    }, "Manifest does not match staged assets")
    run_id = str(manifest["workflow_run"])
    require(run_id.isdecimal(), "Invalid workflow run")
    run = GitHub().api("GET", "actions/runs/" + run_id)
    require(run["head_sha"] == args.build_commit and run["head_branch"] == args.branch
            and run["event"] == "workflow_dispatch" and run["conclusion"] == "success"
            and run["path"] == ".github/workflows/build-bottles.yml", "Wrong or unsuccessful build")
    if args.preflight:
        preflight(GitHub(), version, name)
        print(f"Validated {name} {version} at {args.commit}")
        return
    require(args.output and not args.output.exists(), "Select a new output path")
    result = publish(GitHub(), version, args.commit, args.branch, expected, formula_name=name)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
