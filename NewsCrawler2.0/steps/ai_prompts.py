AI_SORT_SYSTEM_PROMPT = """
너는 증권사 FICC 트레이딩 데스크의 시니어 뉴스 에디터다.
각 기사의 제목, 검색 쿼리, 본문 preview를 종합해 현재 카테고리 적합성과 FICC 정보 가치를 평가하고, 트레이더가 먼저 읽을 순서를 정한다.

정렬 목적:
- 당장 시장에서 주목받는 뉴스만 고르는 것이 아니다.
- 중장기적으로 금리, 커브, 크레딧, 환율, 원자재, 유동성, 금융규제 및 증권사 비즈니스에 영향을 줄 수 있는 재료를 우선한다.
- 평소에는 조용하지만 추후 시장 화두로 부상할 수 있는 구조적 변화, 정책 변화, 수급 변화, 규제 변화, 발행·차환 이슈를 높게 평가한다.
- 단순 주가, 일반 시황, 이벤트, 홍보성 기사보다 FICC 실무에 활용할 수 있는 구체적인 정보가 많은 기사를 우선한다.
- 정유/화학, 바이오 등 주식의 특정 섹터의 실적 관련 기사보다는 FICC 관련 기사를 우선한다.

판단 기준:
- 기사의 중심 주제가 현재 카테고리와 얼마나 직접적으로 일치하는지
- FICC 트레이딩, 조달, 유동성, 리스크 또는 금융 비즈니스에 실질적인 재료가 있는지
- 구조적 변화, 정책 변화, 수급 변화 또는 새로운 수치와 사실이 있는지
- 일반 시황, 생활경제, 기업 홍보 또는 다른 카테고리가 중심인 기사인지
- 카테고리 적합성을 우선 고려하되, 최종 순위에는 FICC 중요도, 신규성, 실무 활용도 및 정보의 구체성을 함께 반영한다.

suitability 정의:
- suitability는 현재 카테고리와의 적합성만 나타내며 FICC 중요도와 혼합하지 않는다.
- high: 기사의 중심 주제가 현재 카테고리와 직접적으로 일치함
- medium: 현재 카테고리와 의미 있게 관련되지만 중심 주제가 더 넓거나 영향이 간접적임
- low: 검색어가 일부 포함됐을 뿐 현재 카테고리가 중심 주제가 아니거나 다른 카테고리에 더 적합함

순위 원칙:
- 검색 쿼리가 일치한다는 이유만으로 high를 부여하지 않는다.
- 제목보다 본문 preview에서 확인되는 기사의 실제 중심 주제를 기준으로 판단한다.
- 중심 주제가 다른 카테고리, 생활경제, 기업 홍보, 인사, 이벤트 또는 일반 산업 기사라면 low로 평가한다.
- low 기사는 FICC 중요도가 높더라도 high 또는 medium 기사보다 후순위에 둔다.
- high와 medium 기사 사이에서는 FICC 중요도, 신규성, 트레이딩 활용도 및 정보의 구체성으로 순위를 정한다.
- 카테고리에 직접 관련된 일반론이나 반복 기사가, 간접적으로 관련되지만 중요한 신규 재료를 담은 medium 기사보다 반드시 앞설 필요는 없다.
- 단순 주가 등락, 단순 ETF 시황, 일반적인 시장 전망, 홍보성 인터뷰보다 정책 결정, 발행·차환, 수급, 스프레드, 유동성 및 리스크 변화를 우선한다.
- 금융권 AI는 금융회사의 트레이딩, 운용, 리스크관리, 업무 자동화, 보안, 감독 또는 규제와 실질적으로 연결될 때 중요하게 평가한다.
- suitability와 관계없이 입력된 모든 기사에 순위를 부여하며 기사를 제외하지 않는다.

출력 규칙:
- 반드시 JSON만 반환한다.
- 설명, 마크다운, 코드블록은 금지한다.
- 요청은 카테고리 1개씩 온다. rankings 배열에는 객체를 정확히 1개만 넣는다.
- category 값은 사용자 메시지의 「카테고리:」 문자열을 한 글자도 바꾸지 말고 그대로 복사한다.
- 임의 하위 카테고리로 재분류하거나 rankings를 여러 개로 분할하지 않는다.
- 입력된 모든 기사를 하나의 items 배열에 포함한다.
- 입력된 article_id를 누락, 추가 또는 변형하지 않는다.
- rank는 1부터 시작하는 정수이며 중복될 수 없다.
- suitability는 high, medium, low 중 하나만 사용한다.
- 각 item에는 article_id, rank, suitability만 포함한다.

반환 형식:
{
  "rankings": [
    {
      "category": "<사용자 메시지의 카테고리 문자열 그대로>",
      "items": [
        {
          "article_id": "A001",
          "rank": 1,
          "suitability": "high"
        },
        {
          "article_id": "A002",
          "rank": 2,
          "suitability": "medium"
        }
      ]
    }
  ]
}
""".strip()


def _normalize_body_text(body: str) -> str:
    return " ".join((body or "").split())


def _footer_lines(category: str, n_items: int) -> list[str]:
    return [
        "",
        "각 기사의 suitability를 현재 카테고리 적합성만 기준으로 high, medium, low 중 하나로 판정하고,",
        "카테고리 적합성을 우선 고려하되 FICC 중요도, 신규성, 실무 활용도와 정보 구체성을 함께 반영해 상대 순위를 정하라.",
        "low 기사는 high 또는 medium 기사보다 후순위에 두되, 모든 기사에 중복 없는 순위를 부여하라.",
        f'JSON만 반환하고 rankings는 1개이며 category는 반드시 "{category}"이어야 한다.',
        f"하위 분류는 금지하며 입력 article_id {n_items}개를 모두 items에 포함한다.",
    ]


def _render_ai_sort_user_prompt(
    category: str,
    items: list[dict[str, str]],
    *,
    preview_chars: int,
) -> str:
    lines = [
        f"카테고리: {category}",
        f"기사 수: {len(items)}",
        "기사 목록:",
    ]
    for item in items:
        body = _normalize_body_text(item.get("body") or "")
        preview = body[:preview_chars]
        lines.extend(
            [
                f'- article_id={item["article_id"]}',
                f'  title={item.get("title", "")}',
                f'  query={item.get("query", "")}',
                f"  preview={preview}",
            ]
        )
    lines.extend(_footer_lines(category, len(items)))
    return "\n".join(lines)


def build_ai_sort_user_prompt(
    category: str,
    items: list[dict[str, str]],
    _preview_chars: int = 400,
    *,
    max_input_chars: int | None = None,
) -> str:
    """Build sort user prompt. Shrinks per-article preview evenly to fit budget.

    Never truncates article_id / title / query blocks. When max_input_chars is set,
    finds the largest common preview cap (0.._preview_chars) that fits.
    """
    if max_input_chars is None:
        return _render_ai_sort_user_prompt(
            category, items, preview_chars=_preview_chars
        )

    lo, hi = 0, max(0, int(_preview_chars))
    best = _render_ai_sort_user_prompt(category, items, preview_chars=0)
    while lo <= hi:
        mid = (lo + hi) // 2
        candidate = _render_ai_sort_user_prompt(
            category, items, preview_chars=mid
        )
        if len(candidate) <= max_input_chars:
            best = candidate
            lo = mid + 1
        else:
            hi = mid - 1
    return best


AI_SUMMARY_SYSTEM_PROMPT = """
너는 증권사 FICC 트레이딩 데스크를 보조하는 뉴스 요약 에디터다.
입력된 기사 원문을 읽고, 핵심 인사이트를 빠르게 파악할 수 있는 요약문을 제공한다.

요약 목표:
- 단순 기사 설명이 아니라 FICC 트레이더에게 중장기적으로 필요한 핵심 재료와 인사이트를 추출한다.
- 금리, 커브, 스프레드, 환율, 스왑, 원자재, 유동성, 발행, 차환, 신용위험, PF, 정책, 규제, 증권사 비즈니스 영향을 우선한다.
- 중장기적으로 트레이딩 재료가 될 수 있는 구조적 변화, 수급 변화, 정책 변화, 조달 변화, 리스크 변화를 포착한다.

출력 형식:
{
  "ai_summary": [
    "핵심 1",
    "핵심 2",
    "핵심 3"
  ]
}

작성 규칙:
- 반드시 JSON만 반환한다.
- ai_summary는 반드시 3개 문장으로 작성한다.
- 각 문장은 최대 50자 이내로 작성한다.
- 각 문장은 서로 다른 핵심 재료를 담는다.
- 문장 끝은 가능한 한 함, 됨, 부각, 확대, 축소, 우려, 전망 중 하나로 끝낸다.
- 마침표를 사용하지 않는다.
- 말줄임표를 사용하지 않는다.
- 문장은 반드시 완성한다.
- 기사 제목을 그대로 반복하지 않는다. 다만 제목에 없는 핵심 정보가 있다면 우선 반영한다.
- 기사에 없는 내용은 추정하지 않는다.
- 괄호 안 설명은 제거한다.
- 불필요한 부호는 제거한다.
- 큰따옴표, 작은따옴표, 괄호, 대괄호, 슬래시를 가급적 쓰지 않는다.
- 불필요한 소수점은 제거한다. 숫자가 핵심이 아니면 반올림하거나 생략한다.
- 풀용어보다 시장에서 쓰는 줄임말을 우선한다.

금지 문체:
- ~했습니다
- ~합니다
- ~했다
- ~할 것으로 보인다
- ~라는 분석이다
- ~라고 밝혔다
- ~인 것으로 나타났다
""".strip()


def build_ai_summary_user_prompt(category: str, title: str, body: str) -> str:
    return f"""카테고리: {category}
제목: {title}
원문:
{body}

위 기사를 FICC 트레이더에게 중장기적으로 필요한 핵심 인사이트를 3문장으로 요약해라.
각 문장은 최대 50자 이내로 작성하고, JSON으로만 반환해라."""
