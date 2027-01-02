# Rules for this workspace

## GitHub: thank new contributors after merge

Repo: `gaurav09x/remote-control`.

When a pull request from a new contributor is merged into `main`:

1. Post one comment on that PR, as the maintainer account `gaurav09x`, after the merge is done.
2. Thank the contributor and ask them to star the repo: https://github.com/gaurav09x/remote-control
3. Keep it short and friendly. Example:

   > Thank you for the change! It is merged. If you like the project, please star the repo: https://github.com/gaurav09x/remote-control

4. Only after a merge. Do not ask for a star on open PRs or closed-without-merge PRs.
5. One comment per contributor, on their first PR merged in this repo. Do not leave the star comment on later PRs from the same contributor.
6. Skip your own PRs (author `gaurav09x`).
7. Use the GitHub API with the stored git credential token and the `Accept: application/vnd.github+json` header. `POST /repos/gaurav09x/remote-control/issues/<number>/comments` with the body.

## Merging

- Ask the user before merging any PR.
- One topic per PR. Update `CHANGELOG.md` when code changes.
- Keep Python pytest and Android `./gradlew testDebugUnitTest assembleDebug` green.
- After every merge, follow the `pr-merge-thank-you` skill before you report back to the user.
- Regenerate protocol vectors only when the wire protocol changes.

## Standing rule: star ask on a first merged PR

When the author's FIRST PR in `gaurav09x/remote-control` is merged (not `gaurav09x`):

1. Post one thank-you comment on their ORIGINAL PR, after the merge. If the merge went through a rebased copy (for example #88 for #87), still comment on the original PR and name the merge PR.
2. Check first: `GET /search/issues?q=repo:gaurav09x/remote-control+is:pr+is:merged+author:<login>`. If the total (with the new merge) is more than 1, the author is not new. Do not ask for a star; a normal thank-you is fine.
3. Text: "Thank you for the contribution! It is merged into main now (as PR #N). If you like the project, please star the repo: https://github.com/gaurav09x/remote-control"
4. Post only once per contributor. Never ask for a star on an open PR or a PR closed without merge.

## Screen resolution and virtual mouse

- Read `docs/SCREEN_AND_POINTER.md` before you change the session screen, the
  capture size, the zoom and pan code, or the mouse and touchpad code.
- Follow its rules: normalized `0..65535` input, edge pan only when the zoomed
  video is larger than the view, pan clamped to `(content - view) / 2`, and
  65535 must reach the last laptop pixel.
- Add a JVM test in `SessionUiTest.kt` for each new pure rule. Update
  `docs/TESTING.md` counts and `CHANGELOG.md` like any code change.
