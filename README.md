# Homebrew Tap For Base

This repository is the Homebrew tap for
[Base](https://github.com/basefoundry/base).

## Install

Install Base:

```bash
brew trust basefoundry/base
brew install basefoundry/base/base
basectl setup
basectl update-profile
exec "$SHELL" -l
```

The trust step is required on Homebrew versions that block formulae from
non-official taps until the tap is trusted. It is safe to run again on machines
that already trust `basefoundry/base`.

Homebrew installs the Base files, but `basectl setup` still prepares the local
Base runtime under `~/.base.d/base/.venv`.

Install the standalone Bash libraries:

```bash
brew trust basefoundry/base
brew install basefoundry/base/base-bash-libs
source "$(brew --prefix basefoundry/base/base-bash-libs)/libexec/lib/bash/std/lib_std.sh"
```

## Development

```bash
brew tap basefoundry/base
brew trust basefoundry/base
brew install basefoundry/base/base
brew install basefoundry/base/base-bash-libs
brew install --build-from-source Formula/base.rb
brew install --build-from-source Formula/base-bash-libs.rb
brew test basefoundry/base/base
brew test basefoundry/base/base-bash-libs
brew audit --new --formula basefoundry/base/base
```

The stable formula installs Base v1.11.0 from its versioned release archive and
uses Base's Apache-2.0 license boundary. The formula's `head` stanza remains
available for local development against Base's `main` branch. Supported macOS
bottles are published through the workflow below; verify the generated bottle
metadata and install/upgrade results before declaring distribution complete.

## Build Bottles

Publish one stable formula per issue branch. Select `base-bash-libs` for
`base-bash-libs-vX.Y.Z` or `base` for `base-vX.Y.Z`. For coordinated
releases, complete the library first. Then branch from the updated tap
and build Base against the published dependency. Existing tags, including
the combined `base-v1.11.0` release, stay untouched.

1. Set the selected recipe to the verified immutable upstream release and
   remove its old `bottle do` block. Use the uploaded canonical library
   archive for base-bash-libs and the versioned GitHub source archive for
   Base. Update version assertions. Commit and push the issue branch.
2. Dispatch **Build Base Bottles** on that branch with the chosen formula.
   Both Sequoia architectures must pass source tests, audits and local
   bottle pours. The workflow pushes only the selected stanza and stages
   two JSON files, two tarballs and a separate publication manifest.
3. Verify the exact run, fast-forward the branch and inspect the one-file
   metadata diff. Download the run artifact outside the checkout. From
   the manifest, set FORMULA, BUILD, COMMIT and BRANCH to the matching
   formula, full build and metadata commits and issue branch. Use a clean
   checkout with Administration read, Actions read and Contents write.

```bash
gh run download "$RUN" -n base-bottle-publication-inputs -D "$STAGE"
args=(--formula "$FORMULA" --directory "$STAGE/bottles"
      --build-commit "$BUILD" --commit "$COMMIT" --branch "$BRANCH")
python3 tools/publish_base_bottles.py --preflight "${args[@]}"
# Only after explicit publication authorization
python3 tools/publish_base_bottles.py --publish "${args[@]}" --output "$STAGE/result.json"
```

Review the public byte checks before merging. On failure, keep the
manifest and exact inputs. Inspect any annotated tag and draft by ID.
Resume only with authorization and identical verified inputs. Never
replace a file or reuse a public tag. If the recipe needs rollback,
revert the full formula change and use a new release identity for a fix.

For library-only releases, test the installed library and its launcher
after upgrading with `brew upgrade --no-ask basefoundry/base/base-bash-libs`.

After the tap PR is merged, verify the consumer bottle path:

```bash
brew update
brew trust basefoundry/base
brew install --force-bottle basefoundry/base/base
brew test basefoundry/base/base
brew upgrade --no-ask basefoundry/base/base
```

Use `brew reinstall --force-bottle basefoundry/base/base` when Base is already
installed on the validation host.
