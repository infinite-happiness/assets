import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit


ERRORS = [
    "Invalid JSON syntax or site metadata, including required fields and unique IDs",
    "Malformed SVG/XML or SVGs missing a valid root and dimensions or viewBox",
]
WARNINGS = [
    "Icon URLs that point to directories or missing local image files; deployment requires confirmation",
]
ROOT = Path(__file__).resolve().parent
SITE_INDEX = Path("nav") / "sites.json"
PAGES_HOST = "infinite-happiness.github.io"
SVG_NAMESPACE = "{http://www.w3.org/2000/svg}"
MENU_ITEMS = ("Deploy", "Validate only", "Exit")
COLORS = {
    "red": "\x1b[31m",
    "green": "\x1b[32m",
    "yellow": "\x1b[33m",
    "cyan": "\x1b[36m",
    "bold": "\x1b[1m",
}
RESET = "\x1b[0m"


def _paint(text, *colors, stream=None):
    stream = stream or sys.stdout
    if "NO_COLOR" in os.environ or not stream.isatty():
        return text
    return "".join(COLORS[color] for color in colors) + text + RESET


def _relative_path(path, root):
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def _json_path(parts):
    path = "$"
    for part in parts:
        path += f"[{part}]" if isinstance(part, int) else f".{part}"
    return path


def _add_json_diagnostic(diagnostics, source, spans, parts, message, site_name=None):
    start, _ = spans.get(tuple(parts), (0, 0))
    line_number = source.count("\n", 0, start) + 1
    lines = source.splitlines()
    code = lines[line_number - 1].strip() if lines else ""
    location = _json_path(parts)
    if site_name is not None:
        location = f"{site_name}, {location}"
    diagnostics.append(
        f"JSON {SITE_INDEX.as_posix()}:{line_number} at "
        f"{location}: {message}\n    {code}"
    )


def _json_value_spans(source):
    decoder = json.JSONDecoder()
    spans = {}

    def skip_whitespace(position):
        while position < len(source) and source[position] in " \t\r\n":
            position += 1
        return position

    def parse_value(position, parts):
        position = skip_whitespace(position)
        start = position
        character = source[position]

        if character == "{":
            position = skip_whitespace(position + 1)
            if source[position] == "}":
                end = position + 1
            else:
                while True:
                    key, position = decoder.raw_decode(source, position)
                    position = skip_whitespace(position)
                    position = skip_whitespace(position + 1)
                    position = parse_value(position, parts + (key,))
                    position = skip_whitespace(position)
                    if source[position] == "}":
                        end = position + 1
                        break
                    position = skip_whitespace(position + 1)
            spans[parts] = (start, end)
            return end

        if character == "[":
            position = skip_whitespace(position + 1)
            if source[position] == "]":
                end = position + 1
            else:
                index = 0
                while True:
                    position = parse_value(position, parts + (index,))
                    position = skip_whitespace(position)
                    if source[position] == "]":
                        end = position + 1
                        break
                    position = skip_whitespace(position + 1)
                    index += 1
            spans[parts] = (start, end)
            return end

        _, end = decoder.raw_decode(source, position)
        spans[parts] = (start, end)
        return end

    parse_value(0, ())
    return spans


def _check_icon_reference(icon, root):
    warnings = []
    try:
        parsed = urlsplit(icon)
        hostname = parsed.hostname
    except ValueError:
        return [f"invalid icon URL {icon!r}"]
    if parsed.scheme:
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return ["icon must be an HTTP(S) URL or local path"]
        if hostname != PAGES_HOST or not parsed.path.startswith("/assets/"):
            return warnings
        relative = parsed.path[len("/assets/"):]
    else:
        if parsed.netloc:
            return [f"invalid icon path {icon!r}"]
        relative = unquote(parsed.path).lstrip("/")

    parts = PurePosixPath(unquote(relative)).parts
    asset_path = (root / Path(*parts)).resolve()
    try:
        asset_path.relative_to(root.resolve())
    except ValueError:
        return [f"icon path escapes the repository: {icon!r}"]
    if asset_path.is_dir():
        warnings.append(
            f"icon URL points to a directory, not an image file: "
            f"{icon!r}. Set it to an SVG, WebP, or other image file URL."
        )
    elif not asset_path.is_file():
        warnings.append(
            f"icon file does not exist: "
            f"{_relative_path(asset_path, root)} (from {icon!r})"
        )
    return warnings


def _validate_sites(root, errors, warnings):
    path = root / SITE_INDEX
    try:
        source = path.read_text(encoding="utf-8")
        data = json.loads(source)
    except json.JSONDecodeError as error:
        lines = source.splitlines()
        code = lines[error.lineno - 1].strip() if lines else ""
        errors.append(
            f"JSON {SITE_INDEX.as_posix()}:{error.lineno}:{error.colno}: "
            f"{error.msg}\n    {code}"
        )
        return
    except (OSError, UnicodeError) as error:
        errors.append(f"JSON {SITE_INDEX.as_posix()}: {error}")
        return
    spans = _json_value_spans(source)

    if not isinstance(data, dict):
        _add_json_diagnostic(errors, source, spans, (), "top-level value must be an object")
        return
    if type(data.get("version")) is not int or data["version"] != 1:
        _add_json_diagnostic(errors, source, spans, ("version",), "expected 1")
    sites = data.get("sites")
    if not isinstance(sites, list):
        _add_json_diagnostic(errors, source, spans, ("sites",), "expected an array")
        return

    required_strings = ("id", "title", "label", "description", "url", "icon")
    seen_ids = set()
    for index, site in enumerate(sites):
        if not isinstance(site, dict):
            _add_json_diagnostic(
                errors, source, spans, ("sites", index), "expected an object"
            )
            continue
        site_id = site.get("id")
        site_name = (
            f"site {site_id!r}"
            if isinstance(site_id, str) and site_id
            else f"sites[{index}]"
        )

        for field in required_strings:
            value = site.get(field)
            if not isinstance(value, str) or not value.strip():
                _add_json_diagnostic(
                    errors,
                    source,
                    spans,
                    ("sites", index, field),
                    "expected a non-empty string",
                    site_name,
                )

        if isinstance(site_id, str) and site_id:
            if site_id in seen_ids:
                _add_json_diagnostic(
                    errors,
                    source,
                    spans,
                    ("sites", index, "id"),
                    f"duplicate site ID {site_id!r}",
                    site_name,
                )
            seen_ids.add(site_id)

        for field in ("url", "icon"):
            value = site.get(field)
            if isinstance(value, str) and value.strip():
                if field == "url":
                    try:
                        parsed = urlsplit(value)
                        valid_url = (
                            parsed.scheme in ("http", "https")
                            and parsed.hostname is not None
                            and not any(character.isspace() for character in value)
                        )
                    except ValueError:
                        valid_url = False
                    if not valid_url:
                        _add_json_diagnostic(
                            errors,
                            source,
                            spans,
                            ("sites", index, field),
                            "expected a valid HTTP(S) URL",
                            site_name,
                        )
                else:
                    for message in _check_icon_reference(value, root):
                        _add_json_diagnostic(
                            warnings,
                            source,
                            spans,
                            ("sites", index, "icon"),
                            message,
                            site_name,
                        )

        if not isinstance(site.get("published"), bool):
            _add_json_diagnostic(
                errors,
                source,
                spans,
                ("sites", index, "published"),
                "expected true or false",
                site_name,
            )
        if not isinstance(site.get("tags"), list) or not all(
            isinstance(item, str) for item in site.get("tags", [])
        ):
            _add_json_diagnostic(
                errors,
                source,
                spans,
                ("sites", index, "tags"),
                "expected an array of strings",
                site_name,
            )
        if "features" in site and (
            not isinstance(site["features"], list)
            or not all(isinstance(item, str) for item in site["features"])
        ):
            _add_json_diagnostic(
                errors,
                source,
                spans,
                ("sites", index, "features"),
                "expected an array of strings",
                site_name,
            )


def _validate_svgs(root, errors):
    for path in sorted(root.rglob("*.svg")):
        if ".git" in path.relative_to(root).parts:
            continue
        relative = _relative_path(path, root)
        try:
            document = ET.parse(path)
        except (OSError, ET.ParseError) as error:
            errors.append(f"{relative}: invalid SVG/XML: {error}")
            continue

        element = document.getroot()
        if element.tag != f"{SVG_NAMESPACE}svg":
            errors.append(f"{relative}: root element must be an SVG <svg>")
        if not element.get("viewBox") and not (
            element.get("width") and element.get("height")
        ):
            errors.append(f"{relative}: SVG must have a viewBox or width and height")


def validate_repository(root=ROOT):
    errors = []
    warnings = []
    _validate_sites(root, errors, warnings)
    _validate_svgs(root, errors)
    return errors, warnings


def _read_key():
    if os.name == "nt":
        import msvcrt

        key = msvcrt.getwch()
        if key == "\x03":
            raise KeyboardInterrupt
        if key in ("\x00", "\xe0"):
            return {"H": "up", "P": "down"}.get(msvcrt.getwch(), "")
        return {"\r": "enter", "\x1b": "escape"}.get(key, "")

    import select
    import termios
    import tty

    descriptor = sys.stdin.fileno()
    previous = termios.tcgetattr(descriptor)
    try:
        tty.setraw(descriptor)
        key = sys.stdin.read(1)
        if key == "\x03":
            raise KeyboardInterrupt
        if key != "\x1b":
            return {"\r": "enter", "\n": "enter"}.get(key, "")
        if not select.select([sys.stdin], [], [], 0.1)[0]:
            return "escape"
        sequence = key
        for _ in range(2):
            if not select.select([sys.stdin], [], [], 0.1)[0]:
                break
            sequence += sys.stdin.read(1)
        return {"\x1b[A": "up", "\x1b[B": "down"}.get(sequence, "")
    finally:
        termios.tcsetattr(descriptor, termios.TCSADRAIN, previous)


def _enable_windows_terminal_sequences():
    if os.name != "nt":
        return
    import ctypes

    kernel = ctypes.windll.kernel32
    kernel.GetStdHandle.argtypes = [ctypes.c_ulong]
    kernel.GetStdHandle.restype = ctypes.c_void_p
    output_handle = kernel.GetStdHandle(ctypes.c_ulong(-11).value)
    mode = ctypes.c_uint()
    kernel.GetConsoleMode.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint)]
    kernel.SetConsoleMode.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    if kernel.GetConsoleMode(output_handle, ctypes.byref(mode)):
        kernel.SetConsoleMode(output_handle, mode.value | 0x0004)


def _select_menu(prompt, items, initial_selection=0):
    selection = initial_selection
    while True:
        sys.stdout.write("\x1b[2J\x1b[H")
        print(_paint(prompt, "bold"), "\n")
        for index, item in enumerate(items):
            marker = ">" if index == selection else " "
            line = f" {marker} {item}"
            print(_paint(line, "cyan", "bold") if index == selection else line)
        sys.stdout.flush()

        key = _read_key()
        if key == "up":
            selection = (selection - 1) % len(items)
        elif key == "down":
            selection = (selection + 1) % len(items)
        elif key == "enter":
            return items[selection]
        elif key == "escape":
            return None


def select_action():
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise RuntimeError("Run this command in an interactive terminal.")
    _enable_windows_terminal_sequences()
    return _select_menu(
        "Repository workflow (use arrow keys, then Enter):",
        MENU_ITEMS,
    ) or "Exit"


def _confirm_deploy_with_warnings():
    print(_paint("Press Enter to deploy; Esc to cancel.", "yellow"))
    while True:
        key = _read_key()
        if key == "enter":
            return True
        if key == "escape":
            return False


def _check_worktree_clean():
    try:
        result = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        message = _paint(
            "Deploy failed: git was not found on PATH.",
            "red",
            "bold",
            stream=sys.stderr,
        )
        print(message, file=sys.stderr)
        return False
    if result.returncode:
        message = _paint(
            result.stderr.strip() or "Could not check the Git worktree.",
            "red",
            stream=sys.stderr,
        )
        print(message, file=sys.stderr)
        return False
    if result.stdout.strip():
        message = _paint(
            "Deploy stopped: commit or discard the worktree changes first. "
            "git push only deploys commits.",
            "yellow",
            stream=sys.stderr,
        )
        print(message, file=sys.stderr)
        return False
    return True


def _github_urls(remote_url):
    if "://" in remote_url:
        parsed = urlsplit(remote_url)
        if parsed.hostname is None or parsed.hostname.lower() != "github.com":
            return None
        path = parsed.path
    else:
        match = re.fullmatch(r"(?:[^@/]+@)?github\.com:(.+)", remote_url)
        if match is None:
            return None
        path = match.group(1)

    path = path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    parts = path.split("/")
    if len(parts) != 2 or not all(parts):
        return None

    owner, repository = parts
    repository_url = f"https://github.com/{owner}/{repository}"
    if repository.lower() == f"{owner}.github.io".lower():
        pages_url = f"https://{owner}.github.io/"
    else:
        pages_url = f"https://{owner}.github.io/{repository}/"
    return repository_url, pages_url


def _push_current_upstream():
    try:
        upstream = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        message = _paint(
            "Deploy failed: git was not found on PATH.",
            "red",
            "bold",
            stream=sys.stderr,
        )
        print(message, file=sys.stderr)
        return 1

    if upstream.returncode:
        message = upstream.stderr.strip() or "No upstream branch is configured."
        print(
            _paint(f"Deploy failed: {message}", "red", "bold", stream=sys.stderr),
            file=sys.stderr,
        )
        return 1

    remote_branch = upstream.stdout.strip()
    remote, separator, branch = remote_branch.partition("/")
    if not separator or not remote or not branch:
        print(
            _paint(
                f"Deploy failed: unsupported upstream reference {remote_branch!r}.",
                "red",
                "bold",
                stream=sys.stderr,
            ),
            file=sys.stderr,
        )
        return 1

    print(f"Pushing the current commit to {remote}/{branch}...")
    try:
        result = subprocess.run(
            ["git", "push", remote, f"HEAD:refs/heads/{branch}"],
            cwd=ROOT,
            check=False,
        )
    except FileNotFoundError:
        message = _paint(
            "Deploy failed: git was not found on PATH.",
            "red",
            "bold",
            stream=sys.stderr,
        )
        print(message, file=sys.stderr)
        return 1
    if result.returncode:
        print(
            _paint(
                f"Deploy failed: git push exited with status {result.returncode}.",
                "red",
                "bold",
                stream=sys.stderr,
            ),
            file=sys.stderr,
        )
        return result.returncode

    remote_url = subprocess.run(
        ["git", "remote", "get-url", remote],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if remote_url.returncode:
        message = remote_url.stderr.strip() or "could not read the Git remote URL"
        print(
            _paint(
                f"Push succeeded, but GitHub links are unavailable: {message}",
                "yellow",
                stream=sys.stderr,
            ),
            file=sys.stderr,
        )
        return 0

    urls = _github_urls(remote_url.stdout.strip())
    if urls is None:
        print(
            _paint(
                "Push succeeded, but the remote is not a recognizable GitHub URL; "
                "could not determine GitHub links.",
                "yellow",
            )
        )
        return 0

    repository_url, pages_url = urls
    print(_paint(f"GitHub repository: {repository_url}", "cyan"))
    #print(_paint(f"GitHub Page: {pages_url}", "cyan"))
    return result.returncode


def main():
    try:
        action = select_action()
    except RuntimeError as error:
        print(error, file=sys.stderr)
        return 1

    if action == "Exit":
        return 0

    errors, warnings = validate_repository()
    error_label = "error" if len(errors) == 1 else "errors"
    warning_label = "warning" if len(warnings) == 1 else "warnings"
    if warnings:
        print(
            _paint(
                "Validation warnings (confirmation required to deploy):",
                "yellow",
                "bold",
            )
        )
        for warning in warnings:
            print(f"  - {_paint(warning, 'yellow')}")
    if errors:
        for error in errors:
            print(f"  - {_paint(error, 'yellow')}")
        print(
            _paint(
                f"Validation failed: {len(errors)} {error_label} and "
                f"{len(warnings)} {warning_label}.",
                "red",
                "bold",
            )
        )
        return 1

    print(
        _paint(
            f"Validation passed: {len(errors)} {error_label} and "
            f"{len(warnings)} {warning_label}.",
            "green",
            "bold",
        )
    )

    if action == "Validate only":
        return 0
    if warnings and not _confirm_deploy_with_warnings():
        print(_paint("Deployment cancelled.", "yellow", "bold"))
        return 0
    if not _check_worktree_clean():
        return 1
    return _push_current_upstream()


def run():
    try:
        return main()
    except KeyboardInterrupt:
        print(_paint("\nInterrupted (Ctrl+C).", "yellow"), file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(run())
