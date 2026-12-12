"""Credentials and redaction for the Silvix QA harness (test-only).

Credentials never live in this repository. The harness reads them from the
environment, so it runs the same way on any machine:

    SILVIX_QA_ADMIN_USERNAME       admin account used for setup (default: dev_admin)
    SILVIX_QA_ADMIN_PASSWORD       its password
    SILVIX_QA_ADMIN_PASSWORD_FILE  alternative: path to a file holding the password
                                   (a bare password, or a line "password: <value>")
    SILVIX_QA_USERS_FILE           where the live harness writes the generated QA-user
                                   passwords (default: backend/backups/qa_users_<run>.txt,
                                   which is git-ignored)

Everything the harness writes to evidence goes through ``redact`` first, so
passwords, tokens, cookies and other authentication secrets never reach an
evidence file. The same code sanitises older logs:

    python qa_secrets.py sanitize <raw.jsonl> <sanitized.jsonl> [<secrets-file> ...]

Each optional <secrets-file> lists values that must not survive anywhere in the
output (for example the local QA credential files); they are scrubbed from every
string and the command fails if any of them is still present afterwards.
"""
import json
import os
import re
import sys

REDACTED = "[REDACTED]"
HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.abspath(os.path.join(HERE, "..", "..", ".."))

# Keys whose values are secrets, wherever they appear in a request or response.
_SECRET_KEY = re.compile(
    r"(^|[_\-])(pass(word)?|passwd|pwd|secret|token|access[_\-]?token|refresh[_\-]?token|"
    r"authorization|cookie|set[_\-]?cookie|api[_\-]?key|apikey|credentials?|otp)([_\-]|$)",
    re.IGNORECASE,
)
_JWT = re.compile(r"eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}")
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=\-]{8,}")


def _is_secret_key(key) -> bool:
    return isinstance(key, str) and bool(_SECRET_KEY.search(key))


def redact_text(value: str, known=()) -> str:
    out = _BEARER.sub(lambda m: f"{m.group(1)} {REDACTED}", _JWT.sub(REDACTED, value))
    for secret in known:
        if secret and secret in out:
            out = out.replace(secret, REDACTED)
    return out


def redact(obj, known=()):
    """Return a copy of ``obj`` with every secret value replaced by ``[REDACTED]``."""
    if isinstance(obj, dict):
        return {k: (REDACTED if _is_secret_key(k) and isinstance(v, str) and v else redact(v, known))
                for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v, known) for v in obj]
    if isinstance(obj, str):
        return redact_text(obj, known)
    return obj


def _env_password() -> str:
    pw = os.environ.get("SILVIX_QA_ADMIN_PASSWORD")
    if pw:
        return pw
    path = os.environ.get("SILVIX_QA_ADMIN_PASSWORD_FILE")
    if path:
        lines = [ln.strip() for ln in open(path, encoding="utf-8") if ln.strip()]
        tagged = [ln.split(":", 1)[1].strip() for ln in lines if ln.lower().startswith("password:")]
        if tagged or lines:
            return (tagged or lines)[0]
    sys.exit("Set SILVIX_QA_ADMIN_PASSWORD (or SILVIX_QA_ADMIN_PASSWORD_FILE) to the admin password "
             "of the development backend under test. See qa/reports/harness/README.md.")


def admin_credentials() -> tuple[str, str]:
    return os.environ.get("SILVIX_QA_ADMIN_USERNAME", "dev_admin"), _env_password()


def qa_users_file(suffix: str) -> str:
    return os.environ.get("SILVIX_QA_USERS_FILE") or os.path.join(BACKEND, "backups", f"qa_users_{suffix}.txt")


def _known_secrets(paths) -> list[str]:
    """Values listed in local credential files ("name: value" lines or bare values)."""
    found = []
    for path in paths:
        for ln in open(path, encoding="utf-8"):
            ln = ln.strip()
            if not ln or ln.lower().startswith(("qa users of", "#")):
                continue
            value = ln.split(":", 1)[1].strip() if ":" in ln else ln
            if len(value) >= 6 and value.lower() not in {"dev_admin"} and not value.startswith("http"):
                found.append(value)
    return sorted(set(found), key=len, reverse=True)


def sanitize_jsonl(src: str, dst: str, secret_files=()) -> dict:
    known = _known_secrets(secret_files)
    lines = 0
    with open(src, encoding="utf-8") as fin, open(dst, "w", encoding="utf-8", newline="\n") as fout:
        for ln in fin:
            if ln.strip():
                fout.write(json.dumps(redact(json.loads(ln), known)) + "\n")
                lines += 1
    text = open(dst, encoding="utf-8").read()
    leaks = [s for s in known if s in text]
    leaks += _JWT.findall(text)
    leaks += [m.group(0) for m in _BEARER.finditer(text) if REDACTED not in m.group(0)]
    unredacted = [k for k in re.findall(r'"([^"]+)":\s*"(?!\[REDACTED\])[^"]+"', text) if _is_secret_key(k)]
    if leaks or unredacted:
        os.remove(dst)
        sys.exit(f"sanitisation incomplete for {src}: {len(leaks)} secret value(s), "
                 f"{len(unredacted)} unredacted secret field(s); output removed")
    return {"source": os.path.basename(src), "output": os.path.basename(dst), "records": lines,
            "redacted_fields": text.count(REDACTED), "known_secret_values_checked": len(known)}


if __name__ == "__main__":
    if len(sys.argv) < 4 or sys.argv[1] != "sanitize":
        sys.exit(__doc__)
    print(json.dumps(sanitize_jsonl(sys.argv[2], sys.argv[3], sys.argv[4:])))
