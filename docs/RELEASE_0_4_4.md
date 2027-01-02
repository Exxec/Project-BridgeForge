# Verified BridgeForge 0.4.4 publication

Published 2027-01-02 03:06:02 UTC, the evening of 2027-01-01 locally (the date CHANGELOG gives):
[BridgeForge 0.4.4](https://github.com/Exxec/Project-BridgeForge/releases/tag/v0.4.4), as a full release marked Latest. The owner was asked on
2027-01-01 whether to tag and publish exactly this version, with its two packages and their checksums, and answered "Yes to all". Version 0.4.3
was neither tagged nor published; its changes are part of 0.4.4.

Release source: `28bc0f460e26b24fa94dc7aa7cbb1933a75c538b`, the merge of #492. The annotated tag `v0.4.4` (object
`8f4e1a43fdf77dd91919457d4564481441996d51`) names that commit. This document is a later receipt, not a change to the tag or its source.

## Before tagging

- **Main CI** passed on the release commit: [run 53233849803](https://github.com/Exxec/Project-BridgeForge/actions/runs/53233849803).
- **Full suite** on this machine, at the pull request's commit: two failures, both in tests that wait a fixed time (`test_input_recorder`,
  `test_run_queue`), while an archive audit and the package trial ran beside it. Alone, both passed five times out of five, and CI passed them.
- **Packages:** `tools/package_smoke.py` built the wheel and the source package from the release commit. Each was installed, used and removed in a clean
  environment on Python 3.15.0rc2 and passed.
- **`tools/release_preview.py 0.4.4 --github`** said "Ready".

## After publishing

The three files were downloaded from the public release. Both packages match `SHA256SUMS.txt`, that file is the same as the local one, and GitHub's
own digests agree.

| Asset | SHA256 |
|---|---|
| bridgeforge-0.4.4-py3-none-any.whl | 214b03465803e78cc1c2cf57db4e3f5f3993807ccb09f6ca7bb14087134ab518 |
| bridgeforge-0.4.4.tar.gz | 05ff90c6b97bdaf046e936b2f42492dcbea1b04ef84eb621d3456c017e27c17b |
| SHA256SUMS.txt | 1cf9f74b1d63bba91b4057b588f9f57c95eeda4e3361cf2f378345caa816e0e2 |
