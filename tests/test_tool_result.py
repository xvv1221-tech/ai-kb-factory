from __future__ import annotations

import unittest

from kb_harness.tool_result import build_tool_result, utc_now


class ToolResultTest(unittest.TestCase):
    def test_build_tool_result_success_shape(self) -> None:
        result = build_tool_result(
            tool_name="example.py",
            stage_id="stage_0_init",
            started_at=utc_now(),
            status="success",
        )

        self.assertEqual(result["tool_name"], "example.py")
        self.assertEqual(result["stage_id"], "stage_0_init")
        self.assertEqual(result["status"], "success")
        self.assertIsNone(result["error_code"])
        self.assertIsInstance(result["input_paths"], list)
        self.assertIsInstance(result["output_paths"], list)
        self.assertGreaterEqual(result["duration_seconds"], 0)

    def test_failed_result_requires_error_code(self) -> None:
        with self.assertRaisesRegex(ValueError, "requires error_code"):
            build_tool_result(
                tool_name="example.py",
                stage_id="stage_0_init",
                started_at=utc_now(),
                status="failed",
            )


if __name__ == "__main__":
    unittest.main()
