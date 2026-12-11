# Contributing

Thank you for contributing! Before opening a pull request or issue:

1. **Zero Real PHI:** Use strictly synthetic fixtures. Any issue or PR containing real patient identifiers will be closed and purged.
2. **Preserve Safety Gates:** Never bypass `draft_gate()`, tenant isolation checks, or tri-state (`unknown` vs. `not_observed`) semantics.
3. **Run Tests:** Run `python -m unittest discover -s tests -v` before submitting changes.
4. **Keep Documentation Honest:** Never add unverified compliance claims or change `Antigravity` to abbreviations.
