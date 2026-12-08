# Validation capture: wbcheck and its author report (2026-12-08)

Prompt: 2026-12-08-validation-prompt-author-report.md. Status: output limits, quote matching and report changes are in the author-report branch. See 2026-12-08-improvement-ideas.md.

Verified locally:
- Quote matcher rejects a short exact quote, accepts elided and normalized quotes (reproduced).
- Review schema has no maxItems/maxLength; ai_review.py sets no num_ctx or num_predict (#66).
- UC OSS chart 4/17/18: MPL 2.0 internal modified use is "Low Risk w/ Bug Fixes ONLY". The lesson's internal-use summary omits this.

Adopt, expert check: license findings F4 (LGPL obligations), F5 (AGPL network trigger), F6 (MPL), F7 (risk is not compatibility).
Adopt as lesson work: F1 to F3.
Adopt in wbcheck: output and context limits with incomplete status (#66); merge repeats; fix author-report item titles.
Defer: whole-lesson pass (#27), golden-set eval (#29), author sessions.
