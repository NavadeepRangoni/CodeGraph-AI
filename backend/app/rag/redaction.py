"""Remove likely secrets from text before it is embedded, stored or shown.

Whole secret files are already rejected at upload. This catches values written
inside ordinary files. It is pattern matching, so it cannot catch everything.
Replacements never add or remove lines.
"""

import re

MASK = "[REDACTED]"
# In these, only quoted values are masked: unquoted text is ordinary code.
CODE_LANGUAGES = frozenset({"Python", "JavaScript", "TypeScript", "Java"})
_NAMES = (r"(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|"
          r"private[_-]?key|credential|authorization)")

# name = "value", "name": "value", String password = "value"
_QUOTED = re.compile(
    rf"""(?ix)
    ( {_NAMES} [\w.-]{{0,40}} ["'\]]{{0,2}} [\t ]{{0,10}}
      (?: : [\t ]{{0,10}} [\w\[\] |]{{1,40}} )?      # a type annotation
      (?: := | => | == | != | = | : | , ) [\t ]{{0,10}} [rbuf]{{0,2}} )
    ( ["'`] )
    ( (?: \\. | (?!\2) [^\\\n] ){{1,2000}} )
    \2
    """
)
# password: value   (configuration files only, where values need no quotes)
_UNQUOTED = re.compile(
    rf"""(?imx)
    ^ ( [\t ]{{0,40}} (?:-[\t ]+)? (?:export[\t ]+)? ["']? [\w.-]{{0,80}}? {_NAMES}
        [\w.-]{{0,40}} ["']? [\t ]{{0,10}} [=:] [\t ]{{0,10}} )
    ( [^\s"'\[{{] [^\n]* ) $
    """
)
_URL_LOGIN = re.compile(r"(\b[A-Za-z][A-Za-z0-9+.-]{1,30}://)[^\s/\"'`]{0,300}@")
_BEARER = re.compile(r"(?i)(\bbearer[\t ]+)[A-Za-z0-9._~+/=-]{16,}")
_TOKENS = re.compile(
    r"\b(?:AKIA[0-9A-Z]{16}"
    r"|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{40,}"
    r"|xox[abprs]-[A-Za-z0-9-]{10,}"
    r"|sk-[A-Za-z0-9_-]{20,}"
    r"|[sr]k_live_[A-Za-z0-9]{16,}"
    r"|AIza[0-9A-Za-z_-]{35}"
    r"|eyJ[A-Za-z0-9_-]{8,2000}\.eyJ[A-Za-z0-9_-]{8,4000}\.[A-Za-z0-9_-]{8,2000})"
)
_KEY_BLOCK = re.compile(
    r"(-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----)"
    r"(.*?)(?=-----END|\Z)", re.DOTALL)


def redact(text: str, is_code: bool) -> str:
    text = _KEY_BLOCK.sub(
        lambda m: m[1] + "\n" * m[2].count("\n") + MASK, text)
    text = _URL_LOGIN.sub(lambda m: f"{m[1]}{MASK}@", text)
    text = _QUOTED.sub(lambda m: f"{m[1]}{m[2]}{MASK}{m[2]}", text)
    text = _BEARER.sub(lambda m: m[1] + MASK, text)
    text = _TOKENS.sub(MASK, text)
    if not is_code:
        text = _UNQUOTED.sub(lambda m: m[1] + MASK, text)
    return text
