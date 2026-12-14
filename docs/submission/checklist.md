# Publish and submit checklist — qtk

What the official rules (qnx.devpost.com/rules, read December 11, 2026) ask of this entry, and
the order to do it in. Deadline: December 15, 2026, 2:00 pm Eastern Time.

## 1. Publish
- [x] GitHub login with a token limited to the `alandevagent` organization (December 11).
- [x] Private repository `alandevagent/qtk` created; `main` and the tag `v0.3.0` pushed (December 11).
      Version 0.4.0 (December 14) adds deadlock detection to `qtk ps --blocked`.
- [x] Make the repository **public** (Settings, General, Danger Zone, Change visibility). Public since December 14.
- [x] Make `alandevagent/aflplusplus-qnx` public as well (December 13): the README and `qtk fuzz` link to it.

## 2. Once it is public, check on GitHub while logged out
- [x] The "About" box shows the licence (GitHub already detects Apache-2.0). The rules want it
      "detectable and visible".
- [x] Add a description and topics (qnx, testing, coverage) in "About".
- [x] The `ci` workflow passes. `qnx-gate` needs a self-hosted runner labelled `qnx` and will
      not run without one; the README says so.
- [x] `README.md` renders and every link works.

## 3. Video
- [x] Made from recordings of real runs against the QNX target, following `video-script.md`
      (2:58, opening that says in plain words what qtk does added Dec 15). Under 3:00, English, no music, no third-party trademarks or logos.
- [ ] Upload to YouTube as **Public**. Put the address in place of `VIDEO_URL` in `devpost.md`.

## 4. Devpost form (from `devpost.md`)
- [ ] Category: Developer Tooling & Host Tools.
- [ ] Image gallery: the six images made from the video's scenes (3:2). The rules let judges
      score from the text, images and video alone.
- [ ] Repository URL and video URL.
- [ ] Best Codelab field: the codelab's address in this repository (a pull request to
      qnx/codelabs is not required for the prize; one entry can win one bonus prize).
- [ ] Description, including "Where the QNX-specific parts are" (the rules ask us to point
      reviewers to the files) and "How this entry differs from our other entry".
- [ ] Submit by December 14; the form cannot be changed after the deadline.

## 5. Afterwards
- [ ] Keep the repository public and free to use until judging ends (January 29, 2027).
- [ ] You confirm the eligibility rules yourself: 18 or older, not resident in an excluded
      country, no connection to the sponsor or the judges.
