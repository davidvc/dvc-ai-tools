"""Acceptance tests for unified diff parsing and comment line validation."""

from __future__ import annotations

from ai_review.diff import parse_unified_diff

SAMPLE_DIFF = """\
diff --git a/backend/app/engine.py b/backend/app/engine.py
index 1111111..2222222 100644
--- a/backend/app/engine.py
+++ b/backend/app/engine.py
@@ -10,4 +10,5 @@ def calculate(amount):
     tax = amount * 0.1
-    return float(tax)
+    total = amount + tax
+    return total
     # end
diff --git a/backend/app/new_file.py b/backend/app/new_file.py
new file mode 100644
index 0000000..3333333
--- /dev/null
+++ b/backend/app/new_file.py
@@ -0,0 +1,3 @@
+from decimal import Decimal
+
+ZERO = Decimal("0")
diff --git a/backend/app/old_file.py b/backend/app/old_file.py
deleted file mode 100644
index 4444444..0000000
--- a/backend/app/old_file.py
+++ /dev/null
@@ -1,2 +0,0 @@
-def deprecated():
-    return 1
"""


def test_parse_unified_diff_tracks_right_and_left_hunk_lines() -> None:
    diff_map = parse_unified_diff(SAMPLE_DIFF)

    assert diff_map.changed_files() == [
        "backend/app/engine.py",
        "backend/app/new_file.py",
        "backend/app/old_file.py",
    ]
    # engine.py RIGHT: context 10, added 11, added 12, context 13
    assert diff_map.is_valid_comment_location("backend/app/engine.py", 10, "RIGHT") is True
    assert diff_map.is_valid_comment_location("backend/app/engine.py", 11, "RIGHT") is True
    assert diff_map.is_valid_comment_location("backend/app/engine.py", 12, "RIGHT") is True
    assert diff_map.is_valid_comment_location("backend/app/engine.py", 13, "RIGHT") is True
    # Line outside hunk is rejected for inline comment placement
    assert diff_map.is_valid_comment_location("backend/app/engine.py", 9, "RIGHT") is False
    assert diff_map.is_valid_comment_location("backend/app/engine.py", 50, "RIGHT") is False
    # Deleted line on LEFT side is valid
    assert diff_map.is_valid_comment_location("backend/app/engine.py", 11, "LEFT") is True
    # New file lines on RIGHT side
    assert diff_map.is_valid_comment_location("backend/app/new_file.py", 1, "RIGHT") is True
    assert diff_map.is_valid_comment_location("backend/app/new_file.py", 3, "RIGHT") is True
    assert diff_map.is_valid_comment_location("backend/app/new_file.py", 4, "RIGHT") is False
    # Deleted file lines on LEFT side
    assert diff_map.is_valid_comment_location("backend/app/old_file.py", 1, "LEFT") is True
    assert diff_map.is_valid_comment_location("backend/app/old_file.py", 1, "RIGHT") is False
    # Unknown file
    assert diff_map.is_valid_comment_location("backend/app/missing.py", 1, "RIGHT") is False
