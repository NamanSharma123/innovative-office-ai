"""Basic secret-pattern scan of files git would commit. Not a substitute for Gitleaks.

Prints file, line and rule only, never the matched text. Exit 1 on findings.
"""
import re
import subprocess
import sys
from pathlib import Path

RULES = {
    "private-key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "aws-access-key": r"\b(AKIA|ASIA)[0-9A-Z]{16}\b",
    "github-token": r"\b(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})",
    "api-key-sk": r"\bsk-[A-Za-z0-9_-]{20,}",
    "google-api-key": r"\bAIza[0-9A-Za-z_-]{35}",
    "slack-token": r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    "jwt": r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
    "credential-assignment": r"(?i)\b(password|passwd|secret|api_?key|access_?token)\b\s*[:=]\s*['\"][^'\"\s]{8,}['\"]",
    "url-credentials": r"://[^/\s:@'\"]+:[^/\s:@'\"]+@",
    "email-address": r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.(com|in|org|net)\b",
}


def main() -> int:
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        capture_output=True, check=True,
    ).stdout.decode("utf-8")
    files = [f for f in out.split("\0") if f]
    findings = 0
    for name in files:
        path = Path(name)
        if not path.is_file():
            continue
        text = path.read_bytes().decode("utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            for rule, pattern in RULES.items():
                # Verbatim upstream license texts carry author addresses; all other rules still apply there.
                if rule == "email-address" and name.startswith("third_party_licenses/"):
                    continue
                if re.search(pattern, line):
                    findings += 1
                    print(f"{name}:{number}: {rule}")
    print(f"scanned {len(files)} files; findings: {findings}")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
