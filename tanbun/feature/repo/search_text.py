"""埋め込み記号を無視した検索。保存値や正規表現そのものは変更しない."""


def q_plain_search_text(expression: str) -> str:
    """信頼済みのCypher式から検索比較用の文字列式を組み立てる."""
    for marker in ("{", "}", "`"):
        expression = f"replace({expression}, '{marker}', '')"
    return expression


def q_text_match(expression: str, query: str, operator: str = "CONTAINS") -> str:
    """記号付きの検索も保ちつつ、記号をまたぐ検索文字列にも一致させる."""
    raw = f"{expression} {operator} {query}"
    if operator == "=~":
        return raw
    plain = q_plain_search_text(query)
    return (
        f"({raw} OR ({plain} <> '' AND "
        f"{q_plain_search_text(expression)} {operator} {plain}))"
    )
