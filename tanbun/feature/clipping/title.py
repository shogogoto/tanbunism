"""同じ所有者の保存タイトルを、本文を変えず連番で区別する."""


def unique_title(title: str, occupied: set[str]) -> str:
    """長さ上限を維持し、既に使われている連番も避ける."""
    candidate = title
    number = 2
    while candidate in occupied:
        suffix = f" ({number})"
        candidate = title[: 120 - len(suffix)] + suffix
        number += 1
    return candidate
