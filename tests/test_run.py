import json
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from run import _github_urls, main, run, validate_repository


VALID_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"></svg>'
)


class ValidateRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        icon = self.root / "img" / "icons" / "test.svg"
        icon.parent.mkdir(parents=True)
        icon.write_text(VALID_SVG, encoding="utf-8")
        site = {
            "id": "test",
            "title": "Test",
            "label": "Test",
            "description": "Test site",
            "url": "https://example.com/",
            "icon": "https://infinite-happiness.github.io/assets/img/icons/test.svg",
            "published": True,
            "tags": [],
        }
        index = self.root / "nav" / "sites.json"
        index.parent.mkdir()
        index.write_text(
            json.dumps({"version": 1, "sites": [site]}, indent=2),
            encoding="utf-8",
        )

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_derives_github_repository_and_pages_urls_from_https_remote(self):
        self.assertEqual(
            _github_urls("https://github.com/infinite-happiness/assets.git"),
            (
                "https://github.com/infinite-happiness/assets",
                "https://infinite-happiness.github.io/assets/",
            ),
        )

    def test_derives_github_urls_from_ssh_remote(self):
        self.assertEqual(
            _github_urls("git@github.com:infinite-happiness/assets.git"),
            (
                "https://github.com/infinite-happiness/assets",
                "https://infinite-happiness.github.io/assets/",
            ),
        )

    def test_does_not_infer_github_pages_for_non_github_remote(self):
        self.assertIsNone(_github_urls("https://example.com/owner/assets.git"))

    def test_accepts_valid_json_and_svg_with_existing_icon(self):
        self.assertEqual(validate_repository(self.root), ([], []))

    def test_reports_duplicate_site_ids_and_missing_icon_asset(self):
        index = self.root / "nav" / "sites.json"
        data = json.loads(index.read_text(encoding="utf-8"))
        data["sites"].append(dict(data["sites"][0]))
        data["sites"][1]["icon"] = (
            "https://infinite-happiness.github.io/assets/img/icons/missing.svg"
        )
        index.write_text(json.dumps(data, indent=2), encoding="utf-8")

        errors, warnings = validate_repository(self.root)

        self.assertTrue(
            any(
                "$.sites[1].id: duplicate site ID 'test'"
                in error
                for error in errors
            )
        )
        self.assertTrue(
            any(
                "JSON nav/sites.json:" in warning
                and "site 'test', $.sites[1].icon:" in warning
                and "$.sites[1].icon: icon file does not exist"
                in warning
                and '"icon": "https://infinite-happiness.github.io/assets/'
                "img/icons/missing.svg" in warning
                for warning in warnings
            )
        )

    def test_explains_when_icon_url_points_to_a_directory(self):
        index = self.root / "nav" / "sites.json"
        data = json.loads(index.read_text(encoding="utf-8"))
        data["sites"][0]["icon"] = (
            "https://infinite-happiness.github.io/assets/img/icons/"
        )
        index.write_text(json.dumps(data, indent=2), encoding="utf-8")

        errors, warnings = validate_repository(self.root)

        self.assertEqual(errors, [])
        self.assertTrue(
            any(
                "JSON nav/sites.json:"
                in warning
                and "site 'test', $.sites[0].icon:" in warning
                and "$.sites[0].icon: "
                "icon URL points to a directory, not an image file"
                in warning
                and '"icon": "https://infinite-happiness.github.io/assets/img/icons/"'
                in warning
                for warning in warnings
            )
        )

    def test_reports_json_syntax_error_file_line_and_column(self):
        (self.root / "nav" / "sites.json").write_text(
            '{\n  "version": 1\n  "sites": []\n}',
            encoding="utf-8",
        )

        errors, _ = validate_repository(self.root)

        self.assertTrue(
            any(
                error.startswith("JSON nav/sites.json:3:")
                and '    "sites": []' in error
                for error in errors
            )
        )

    def test_reports_invalid_value_at_json_path(self):
        index = self.root / "nav" / "sites.json"
        data = json.loads(index.read_text(encoding="utf-8"))
        data["sites"][0]["published"] = "yes"
        index.write_text(json.dumps(data, indent=2), encoding="utf-8")

        errors, _ = validate_repository(self.root)

        self.assertTrue(
            any(
                "JSON nav/sites.json:" in error
                and "site 'test', $.sites[0].published:" in error
                and "$.sites[0].published: expected true or false" in error
                and '"published": "yes"' in error
                for error in errors
            )
        )

    def test_reports_malformed_svg(self):
        (self.root / "img" / "icons" / "broken.svg").write_text(
            "<svg>",
            encoding="utf-8",
        )

        errors, _ = validate_repository(self.root)

        self.assertTrue(any("invalid SVG/XML" in error for error in errors))


class DeploymentWarningConfirmationTests(unittest.TestCase):
    def test_warning_summary_is_visible_before_enter_confirmation(self):
        output = StringIO()
        with (
            patch("run.select_action", return_value="Deploy"),
            patch("run.validate_repository", return_value=([], ["icon warning"])),
            patch("run._read_key", return_value="enter") as read_key,
            patch("run._check_worktree_clean", return_value=True),
            patch("run._push_current_upstream", return_value=0),
            redirect_stdout(output),
        ):
            result = main()

        self.assertEqual(result, 0)
        read_key.assert_called_once_with()
        self.assertIn("icon warning", output.getvalue())
        self.assertIn("Press Enter to deploy; Esc to cancel.", output.getvalue())
        self.assertLess(
            output.getvalue().index(
                "Validation passed: 0 errors and 1 warning."
            ),
            output.getvalue().index("Press Enter to deploy; Esc to cancel."),
        )

    def test_escape_at_warning_pause_cancels_before_push(self):
        output = StringIO()
        with (
            patch("run.select_action", return_value="Deploy"),
            patch("run.validate_repository", return_value=([], ["icon warning"])),
            patch("run._read_key", return_value="escape"),
            patch("run._check_worktree_clean") as check_worktree,
            patch("run._push_current_upstream") as push,
            redirect_stdout(output),
        ):
            result = main()

        self.assertEqual(result, 0)
        self.assertIn("Deployment cancelled.", output.getvalue())
        check_worktree.assert_not_called()
        push.assert_not_called()

    def test_ctrl_c_at_warning_pause_cancels_before_push(self):
        error_output = StringIO()
        with (
            patch("run.select_action", return_value="Deploy"),
            patch("run.validate_repository", return_value=([], ["icon warning"])),
            patch("run._read_key", side_effect=KeyboardInterrupt),
            patch("run._check_worktree_clean") as check_worktree,
            patch("run._push_current_upstream") as push,
            redirect_stderr(error_output),
        ):
            result = run()

        self.assertEqual(result, 130)
        self.assertIn("Interrupted (Ctrl+C).", error_output.getvalue())
        check_worktree.assert_not_called()
        push.assert_not_called()


class InterruptHandlingTests(unittest.TestCase):
    def test_ctrl_c_exits_with_interrupt_status_without_traceback(self):
        error_output = StringIO()
        with patch("run.main", side_effect=KeyboardInterrupt):
            with redirect_stderr(error_output):
                result = run()

        self.assertEqual(result, 130)
        self.assertIn("Interrupted (Ctrl+C).", error_output.getvalue())


if __name__ == "__main__":
    unittest.main()
