# Releasing

Pushing a new `vMAJOR.MINOR.PATCH` tag runs the Python and container checks against the
tagged commit. Once they pass, the workflow publishes an image to GHCR and creates a GitHub
Release with generated notes, a source archive and checksum, and the image reference.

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

Download the assets in an empty directory. Check the archive and use the image reference in
the release asset to inspect or pull the exact image.

```sh
repo=OWNER/echo-wall-clock
gh release view v1.2.3 --repo "$repo"
gh release download v1.2.3 --repo "$repo" --pattern 'echo-wall-clock-v1.2.3*'
shasum -a 256 -c echo-wall-clock-v1.2.3.tar.gz.sha256
image="$(cat echo-wall-clock-v1.2.3-image.txt)"
docker buildx imagetools inspect "$image"
docker pull "$image"
```

The image supports `linux/amd64`, `linux/arm64`, and `linux/arm/v7`. Each publish attempt
uses a separate registry tag. Keep any registry build whose digest is referenced by a
published release. Check the package's visibility if you want anonymous pulls.

## Recover from a failure

- If checks fail before publication, rerun the failed jobs for a transient issue. If the
  tagged code needs a fix, land it on `main` and use a new version tag.
- If image publication fails, check the package's Actions access and the job output, then
  rerun failed jobs after correcting the cause.
- If upload or publication fails, inspect the Releases page. If a draft remains, review
  and remove that draft before rerunning the failed job. Keep the Git tag and image. If
  the release already published successfully, use the existing release. Publish corrections
  under a new patch version.

## Signing and immutability

The workflow gives GitHub CLI the finished assets in one invocation. The CLI creates a draft,
uploads the assets, and publishes it after the uploads succeed. When the repository enables
[immutable releases](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases),
GitHub locks the associated tag and assets and generates a release attestation at publication.
That repository setting applies to future releases.
The image reference is itself a release asset so a future release attestation can bind the
expected OCI digest. To sign or attest the image separately, use that digest as the subject
after the registry build and before publishing the GitHub Release.

If maintainers later require signed Git tags, add verification to preflight against the
repository's trusted signing identities. To add detached signatures or build attestations,
sign or attest the finished assets before publication and attach any verification files in
the draft. Grant the signing or attestation job only the permissions it needs.
