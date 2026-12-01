"""切り抜きは文書タイトルを含まない断片でもよい."""

from tanbun.feature.parsing.check.domain import DocumentInspection, inspect_document


def inspect_memo(text: str) -> DocumentInspection:
    """検査時だけ仮のルートを補う。保存・コピーする本文には加えない."""
    if text.lstrip().startswith("# "):
        return inspect_document(text)
    document = (
        "# 切り抜き\n" + "\n".join(f"  {line}" for line in text.splitlines()) + "\n"
    )
    return inspect_document(document)
