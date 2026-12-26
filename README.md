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

Build Homebrew bottles from a tap release branch after `Formula/base.rb` points
at a published Base tag. When a formula source version changes, remove its old
`bottle do` block on the release branch before dispatching the workflow so the
new bottle lineage and dependent bottle metadata cannot inherit stale rebuild
information. The workflow builds bottle artifacts for Base and its tap-owned
`base-bash-libs` dependency, publishes the tarballs to a tap GitHub Release
named `base-vX.Y.Z`, merges the generated bottle stanzas into the formula files,
and pushes that change back to the same branch.

Use the GitHub Actions **Build Base Bottles** workflow on the tap release
branch, then review the branch diff before merging the tap PR.

For the Base 1.11.0 follow-through, the publisher is bounded to Base 1.11.0
and base-bash-libs 2.2.2. It requires both declared architectures, source
formula tests/audits and verified local bottle pours. Generated bottle metadata
is committed before creating its annotated artifact tag. A draft receives only
missing assets; their complete names, sizes and downloaded SHA-256 must match
before publication. Repository immutability must be enabled, and an already
public release is refused. Public downloads are checked again after publication.
A failure leaves the last verified state for inspection; never overwrite assets
or rerun publication blindly. Later versions require their own reviewed change.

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
