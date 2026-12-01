"""切り抜きでの行内帰結表記。元のResourceの解析・保存形式は変更しない."""


def conclusion_parts(text: str) -> list[str]:  # noqa: C901 - lexical state for protected text
    """埋め込み・引用・数式・URLの外にある未エスケープの -> を分割する."""
    cuts = []
    braces, quoted, math, url = 0, False, False, False
    cursor = 0
    while cursor < len(text):
        char = text[cursor]
        if char == "\\":
            cursor += 2
            continue
        if char.isspace():
            url = False
        if text.startswith(("https://", "http://"), cursor):
            url = True
        if char == "`" and not braces and not math:
            quoted = not quoted
        elif char == "$" and not braces and not quoted:
            math = not math
        elif char == "{" and not quoted and not math:
            braces += 1
        elif char == "}" and braces:
            braces -= 1
        if (
            text.startswith("->", cursor)
            and (cursor == 0 or text[cursor - 1] != "<")
            and not (braces or quoted or math or url)
        ):
            cuts.append(cursor)
            cursor += 1
        cursor += 1
    if not cuts:
        return [text]
    starts = [0, *(cut + 2 for cut in cuts)]
    ends = [*cuts, len(text)]
    parts = [text[start:end].strip() for start, end in zip(starts, ends, strict=True)]
    return parts if all(parts) else [text]


def memo_title(title: str) -> str:
    """Resourceの見出し記号を出力時に重ねない."""
    normalized = title.strip()
    while normalized.startswith("#"):
        normalized = normalized.lstrip("#").lstrip()
    return normalized or "切り抜き"
