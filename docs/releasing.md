# Releasing

Pushing a new `vMAJOR.MINOR.PATCH` tag runs CI against the tagged commit. Once CI passes,
the workflow creates a GitHub Release with generated notes, a source archive, and its
SHA-256 checksum.

## Create a release

Wait for CI to pass on the intended `main` commit. Confirm that `origin` is the repository
where you want to publish and the version is unused. Create and push an annotated tag.

```sh
git fetch origin --tags
git tag -a v1.2.3 origin/main -m "Release v1.2.3"
git push origin refs/tags/v1.2.3
```

The workflow accepts three numeric components without leading zeroes and requires the tagged
commit to be reachable from the publishing repository's `main`. The release is published
to the repository that ran the workflow using its built-in `GITHUB_TOKEN`.

## Verify a release

Download the two named assets in an empty directory and check the archive.

```sh
repo=OWNER/echo-wall-clock
gh release view v1.2.3 --repo "$repo"
gh release download v1.2.3 --repo "$repo" --pattern 'echo-wall-clock-v1.2.3.tar.gz*'
shasum -a 256 -c echo-wall-clock-v1.2.3.tar.gz.sha256
```

## Recover from a failure

- If checks fail before publication, rerun the failed jobs for a transient issue. If the
  tagged code needs a fix, land it on `main` and use a new version tag.
- If upload or publication fails, inspect the Releases page. If a draft remains, review
  and remove that draft before rerunning the failed job. Keep the Git tag. If the release
  already published successfully, use the existing release. Publish corrections under a
  new patch version.

## Signing and immutability

The workflow gives GitHub CLI the finished assets in one invocation. The CLI creates a draft,
uploads the assets, and publishes it after the uploads succeed. When the repository enables
[immutable releases](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases),
GitHub locks the associated tag and assets and generates a release attestation at publication.
That repository setting applies to future releases.

If maintainers later require signed Git tags, add verification to preflight against the
repository's trusted signing identities. To add detached signatures or build attestations,
sign or attest the finished assets before publication and attach any verification files in
the draft. Grant the signing or attestation job only the permissions it needs.
