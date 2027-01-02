# Release checklist

This is the maintainer checklist for a version release. It matches
`.github/workflows/android-release.yml`, `scripts/build_android.ps1` and
`agent/remotecontrol/__init__.py`.

## 1. Choose the version

Use `MAJOR.MINOR.PATCH`. For a new feature series, raise `MINOR` and set
`PATCH` to 0. For a fix-only release, raise `PATCH`.

## 2. Update the changelog

1. In [CHANGELOG.md](../CHANGELOG.md), change `## 0.9.0 — unreleased` to the
   new version and date, for example `## 0.9.0 — 2026-12-31`.
2. Add a new `## 0.10.0 — unreleased` heading with empty `### Added` and
   `### Fixed` sections for the next release.
3. Check that every user-visible change since the last tag has one short line.
4. The release workflow publishes the section that matches the tag as the
   GitHub release body. The tag version must match a
   `## X.Y.Z — date` heading exactly, for example tag `v0.9.0` and heading
   `## 0.9.0 — 2027-01-02`. If the section is missing or empty, the release
   step fails and no release is made.

## 3. Bump the versions

Update both places together. They must show the same version.

- Python: `__version__` in
  [agent/remotecontrol/__init__.py](../agent/remotecontrol/__init__.py).
- Android: `versionName` and `versionCode` in
  [android/app/build.gradle.kts](../android/app/build.gradle.kts). Raise
  `versionCode` by 1 on every release; Android needs it to install an update
  over the old app.

## 4. Update the test counts and docs

- Run `python scripts/check_testing_counts.py` and fix `docs/TESTING.md` if it
  fails.
- Run `python scripts/check_doc_links.py` and fix any broken link.
- If the counts changed, update [docs/ROADMAP.md](ROADMAP.md) as well.

## 5. Run the checks

```bash
cd agent
python -m pytest -q
cd ..
python scripts/check_testing_counts.py
python scripts/check_doc_links.py

cd android
./gradlew --no-daemon testDebugUnitTest assembleDebug
```

For a local signed release APK, set `RC_STORE_PASSWORD`, `RC_KEY_PASSWORD`,
`JAVA_HOME` and `ANDROID_HOME`, then run `scripts/build_android.ps1`. The
optional variables are `RC_KEYSTORE_PATH` (default
`android/remotecontrol-release.jks`) and `RC_KEY_ALIAS` (default
`remotecontrol`).

## 6. Commit, review and merge

1. Commit the version bump and changelog on a branch and open a pull request.
2. Wait for CI: Python tests, Python tests on Windows, and Android build and
   unit tests.
3. Merge after review and green CI. Do not commit directly to `main`.

## 7. Tag the release

Tag the merged commit on `main` and push the tag:

```bash
git checkout main
git pull
git tag v0.9.0
git push origin v0.9.0
```

The tag name must start with `v` so the release workflow runs.

## 8. Watch the release workflow

In GitHub Actions, open **Release** (`Signed release APK`). It runs on the
`v*` tag, or by hand with **Run workflow**. The job:

1. Checks that the repository secrets exist.
2. Decodes `KEYSTORE_BASE64` to `android/remotecontrol-release.jks`.
3. Runs `./gradlew --no-daemon assembleRelease`.
4. Uploads the APK artifact `remotecontrol-release-apk`.
5. Cuts the section for the tag from `CHANGELOG.md` into `release-notes.md`.
   The tag version must match a `## X.Y.Z — date` heading, for example tag
   `v0.9.0` and heading `## 0.9.0 — 2027-01-02`. If the section is missing or
   empty, the step fails and the job stops before the release.
6. Publishes the GitHub release with `app-release.apk` and the body from
   `release-notes.md`, so the release notes match `CHANGELOG.md`.

If the job fails on the secret check, set the missing repository secrets in
GitHub under **Settings > Secrets and variables > Actions**. The names are
`KEYSTORE_BASE64`, `RC_STORE_PASSWORD` and `RC_KEY_PASSWORD`. The values are
private; never commit them or paste them in an issue. The local keystore file
`android/remotecontrol-release.jks` is not in the repository.

## 9. Check the release and the APK

1. Open the GitHub release and check that the asset `app-release.apk` is
   attached and that the title is `vX.Y.Z`.
2. Check the release notes match the section for this version in
   `CHANGELOG.md`.
3. Install the APK on a phone. Check the About dialog shows the new version.
4. Check the Python package version:

   ```bash
   cd agent
   python -m remotecontrol --version
   ```
