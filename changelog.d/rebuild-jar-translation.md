- `rebuild-jar` and `escalation apply --rebuild-jar` no longer put a translation back into the author's language: a class whose sources bring
  back untranslated text where the jar in `working/` has a translated one makes the result REVIEW, and it is not installed unless
  `--allow-untranslated CLASS` names it. `patch-jar-class` and `src-to-jar` had this guard already (item 104.74).
  `escalation apply --rebuild-jar` refuses when the jar in `working/` changed since the attempt: the rebuild would undo that change.
