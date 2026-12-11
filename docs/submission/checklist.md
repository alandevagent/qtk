# Publish and submit checklist — qtk

What the official rules (qnx.devpost.com/rules, read December 11, 2026) ask of this entry, and
the order to do it in. Deadline: December 15, 2026, 2:00 pm Eastern Time.

## 1. Publish
- [ ] `gh auth login`.
- [ ] Create an **empty** public repository named `alanahmet/qtk` (no README, licence or
      .gitignore from GitHub: the names in the documents assume this address).
- [ ] `git tag v0.3.0 && git remote add origin https://github.com/alanahmet/qtk.git && git push -u origin main --tags`
- [ ] Publish `alanahmet/aflplusplus-qnx` as well: the README and `qtk fuzz` link to it.

## 2. Check on GitHub while logged out
- [ ] The "About" box shows the licence (Apache-2.0). The rules want it "detectable and visible".
- [ ] Add a description and topics (qnx, testing, coverage) in "About".
- [ ] The `ci` workflow passes. `qnx-gate` needs a self-hosted runner labelled `qnx` and will
      not run without one; the README says so.
- [ ] `README.md` renders and every link works.

## 3. Video
- [ ] Record following `video-script.md`. Under 3:00, English, shows the commands running
      against the QNX target, no music, no third-party trademarks or logos
      (no browser window on screen).
- [ ] Upload to YouTube as **Public**. Put the address in place of `VIDEO_URL` in `devpost.md`.

## 4. Devpost form (from `devpost.md`)
- [ ] Category: Developer Tooling & Host Tools.
- [ ] Repository URL and video URL.
- [ ] Best Codelab field: the codelab's address in this repository (a pull request to
      qnx/codelabs is not required for the prize; one entry can win one bonus prize).
- [ ] Description, including "Where the QNX-specific parts are" (the rules ask us to point
      reviewers to the files) and "How this entry differs from our other one".
- [ ] Submit by December 14; the form cannot be changed after the deadline.

## 5. Afterwards
- [ ] Keep the repository public and free to use until judging ends (January 29, 2027).
- [ ] You confirm the eligibility rules yourself: 18 or older, not resident in an excluded
      country, no connection to the sponsor or the judges.
