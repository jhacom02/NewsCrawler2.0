
# 중복 제거 로직에 등장하는 핵심 이론 정리 v3

## 문서 목적

이 문서는 뉴스·문서 중복 제거 로직에 등장하는 핵심 이론을 전공자 수준으로 정리한 자료다. 특정 프로젝트의 파이프라인 설명보다는, 중복 제거를 구성하는 이론적 요소 자체를 설명한다. 특히 긴 본문 중복 제거에서 사용되는 `char n-gram TF-IDF + cosine similarity + NearestNeighbors` 구조를 중심으로, 각 방법의 개념, 작동 원리, 예시, 구현 코드, 성능 특성, 유의사항을 구체화한다.

중복 제거는 단일 알고리즘으로 해결되는 문제가 아니다. 일반적으로는 다음과 같은 여러 이론이 결합된다.

```text
Text normalization
→ exact hash deduplication
→ string similarity
→ set similarity
→ vector space representation
→ cosine similarity
→ candidate generation
→ graph grouping
→ representative selection
→ threshold decision
```

핵심 설계 철학은 다음과 같다.

```text
정확하고 싼 비교는 먼저 수행한다.
비싼 비교는 후보군을 줄인 뒤 수행한다.
문자열 직접 비교보다 벡터 공간 비교가 대량 문서에 유리하다.
중복 제거는 압축 문제가 아니라 정보 손실 최소화 문제다.
```

---

## 1. 문자열 정규화 Text Normalization

### 개념과 원리

문자열 정규화는 서로 다른 원천에서 수집된 텍스트를 비교 가능한 표준 형태로 변환하는 전처리 과정이다. 중복 제거에서 정규화는 알고리즘의 입력 공간을 안정화하는 역할을 한다. 같은 기사라도 HTML 태그, 기자명, 이메일, 사진 설명, 저작권 문구, 줄바꿈, 특수문자, 공백 패턴이 다르면 원문 문자열은 서로 다르게 보인다. 반대로 서로 다른 기사라도 동일한 boilerplate가 과도하게 남아 있으면 알고리즘은 두 기사를 불필요하게 유사하다고 판단할 수 있다.

이론적으로 정규화는 원문 문자열 \(x\)를 비교용 문자열 \(f(x)\)로 사상하는 함수다. 좋은 정규화 함수는 의미 보존성과 노이즈 제거 사이의 균형을 맞춰야 한다. 너무 약한 정규화는 같은 문서를 다르게 보이게 만들어 미탐 false negative을 증가시킨다. 반대로 너무 강한 정규화는 다른 문서를 지나치게 비슷하게 만들어 오탐 false positive을 증가시킨다.

중복 제거에서 정규화는 모든 후속 단계의 품질을 결정한다. 해시 기반 완전 중복 제거는 정규화된 문자열이 완전히 같아야 작동한다. TF-IDF 기반 유사도 계산도 boilerplate가 남아 있으면 흔한 문구에 의해 왜곡될 수 있다. 따라서 정규화는 단순 전처리가 아니라 중복 제거 모델의 입력 분포를 설계하는 단계에 가깝다.

### 예시

정규화 전 텍스트가 다음과 같다고 하자.

```text
홍길동 기자 = 국고채 3년물 금리가 상승했다.

사진=연합뉴스

무단전재 및 재배포 금지
```

정규화 후에는 비교에 필요한 본문만 남긴다.

```text
국고채 3년물 금리가 상승했다
```

이렇게 변환하면 기자명, 사진 설명, 저작권 문구 때문에 동일 기사 탐지가 실패하는 문제를 줄일 수 있다.

반대로 다음처럼 정규화가 과도하면 문제가 된다.

```text
국고채 3년물 금리가 3.24%로 상승했다
국고채 10년물 금리가 3.78%로 상승했다
```

숫자와 만기를 제거해버리면 두 문장은 모두 `국고채 금리가 상승했다`처럼 변해 서로 다른 정보가 중복으로 오판될 수 있다. 금융·시장 뉴스에서는 숫자, 만기, 금리, 금액, bp, 스프레드 등은 핵심 정보이므로 보존해야 한다.

### 구현 코드

```python
import re
from bs4 import BeautifulSoup

def normalize_text(text: str) -> str:
    if not text:
        return ""

    # HTML 제거
    text = BeautifulSoup(text, "html.parser").get_text(" ")

    # 이메일 제거
    text = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", " ", text)

    # 기자명 패턴 제거
    text = re.sub(r"[가-힣]{2,4}\s*기자", " ", text)

    # 저작권 및 재배포 금지 문구 제거
    boilerplate_patterns = [
        r"무단전재\s*및\s*재배포\s*금지",
        r"저작권자.*?무단.*?금지",
        r"Copyright.*?reserved",
    ]
    for pattern in boilerplate_patterns:
        text = re.sub(pattern, " ", text, flags=re.IGNORECASE)

    # 사진 설명 제거
    text = re.sub(r"사진\s*=\s*[^.\n]+", " ", text)

    # 반복 부호 및 공백 정리
    text = re.sub(r"[·ㆍ]{2,}", " ", text)
    text = re.sub(r"\s+", " ", text).strip()

    return text
```

### 성능 및 속도

정규화는 각 문서를 한 번씩 순회하는 과정이다. 전체 본문 길이를 \(L\)이라고 하면 시간복잡도는 대체로 \(O(L)\)이다. 문서 수가 \(n\), 평균 본문 길이가 \(m\)이면 전체 시간복잡도는 \(O(nm)\)이다. 대부분의 정규표현식 기반 정규화는 선형 스캔이므로 TF-IDF 벡터화나 최근접 이웃 탐색 대비 병목이 되는 경우는 많지 않다.

다만 정규표현식이 지나치게 복잡하면 문제가 된다. 특히 중첩 반복, 과도한 greedy 패턴, 넓은 범위의 `.*` 패턴은 backtracking을 유발할 수 있다. 대량 기사 처리에서는 정규표현식도 알고리즘 복잡도 관점에서 관리해야 한다.

### 유의사항

정규화에서 가장 중요한 것은 정보 보존이다. 숫자, 금리, bp, %, 조원, 달러, 만기, 발행액, 수요예측 배수, 스프레드, 기관명 등은 중복 판단에도 중요하고 후속 요약에도 중요하다. 이런 정보를 제거하면 같은 주제의 서로 다른 기사까지 중복으로 묶일 수 있다.

또한 원본 본문과 정규화 본문은 분리해 저장하는 것이 좋다. 원본은 추적과 요약에 필요하고, 정규화 본문은 중복 제거에 필요하다.

---

## 2. 해시 기반 완전 중복 제거 Cryptographic Hashing

### 개념과 원리

해시 함수는 임의 길이의 입력 문자열을 고정 길이의 해시값으로 변환하는 함수다. 중복 제거에서는 정규화된 본문에 SHA256 같은 암호학적 해시 함수를 적용해 완전히 동일한 본문을 빠르게 찾는다. 두 문서의 정규화 문자열이 완전히 같으면 해시값도 같다.

수학적으로 해시 함수는 다음과 같은 사상이다.

```text
h: {0,1}* → {0,1}^k
```

SHA256의 경우 \(k=256\)이다. 암호학적 해시 함수는 충돌 가능성이 극도로 낮게 설계되어 있다. 따라서 실무 중복 제거에서는 같은 SHA256 값을 가진 본문을 동일 본문으로 간주할 수 있다.

해시 기반 중복 제거는 exact duplicate 탐지에 해당한다. 즉, 두 문서가 문자 단위로 완전히 동일한지를 보는 방식이다. 근사 중복 near duplicate, 일부 수정된 기사, 문단 순서가 바뀐 기사, 매체별 표현이 조금 다른 기사는 잡지 못한다.

### 예시

두 기사의 정규화 본문이 다음과 같이 동일하다고 하자.

```text
국고채 금리가 상승하고 회사채 스프레드가 확대됐다
```

SHA256을 적용하면 같은 해시값이 나온다.

```text
article_a_hash = 9f8c...
article_b_hash = 9f8c...
```

이 경우 두 문서는 별도 유사도 계산 없이 완전 중복으로 처리할 수 있다.

그러나 다음 두 문장은 의미상 거의 같아도 해시는 완전히 다르게 나온다.

```text
국고채 금리가 상승하고 회사채 스프레드가 확대됐다
국고채 금리가 상승했으며 회사채 스프레드도 확대됐다
```

따라서 해시는 완전 중복 제거의 1차 필터로 적합하고, 유사 중복 제거에는 TF-IDF나 SimHash 같은 별도 방법이 필요하다.

### 구현 코드

```python
import hashlib
from collections import defaultdict

def body_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def exact_hash_dedupe(articles):
    buckets = defaultdict(list)

    for article in articles:
        normalized = article["normalized_body"]
        h = body_hash(normalized)
        article["body_hash"] = h
        buckets[h].append(article)

    duplicate_groups = []
    for h, group in buckets.items():
        if len(group) > 1:
            duplicate_groups.append(group)

    return duplicate_groups
```

### 성능 및 속도

해시 기반 중복 제거는 각 문서에 대해 해시를 한 번 계산하고 해시 테이블에 삽입하는 구조다. 전체 본문 길이를 \(L\)이라고 하면 시간복잡도는 \(O(L)\)이고, 기사 수 기준으로는 평균 \(O(n)\)에 가깝다. 공간복잡도는 해시 테이블 저장을 위해 \(O(n)\)이다.

완전 동일 본문을 먼저 제거하면 후속 TF-IDF 벡터화 대상 문서 수가 줄어든다. 따라서 해시 중복 제거는 정확도뿐 아니라 성능 개선에도 기여한다.

### 유의사항

해시 방식은 정규화 품질에 매우 민감하다. 정규화가 약하면 같은 기사라도 해시가 달라지고, 정규화가 과하면 서로 다른 기사도 같은 문자열로 수렴할 수 있다. 또한 해시는 일부 편집된 본문을 잡지 못하므로 완전 중복 제거 단계로만 사용해야 한다.

---

## 3. SequenceMatcher 기반 문자열 유사도

### 개념과 원리

`SequenceMatcher`는 Python `difflib`에 포함된 문자열 시퀀스 유사도 알고리즘이다. 기본 아이디어는 두 시퀀스에서 가장 긴 연속 매칭 블록 matching block을 찾고, 그 블록의 좌우 부분을 재귀적으로 다시 비교해 전체 매칭량을 산출하는 것이다. 완전한 편집거리 edit distance는 아니지만, 문자열의 순서와 연속성을 반영한다.

`SequenceMatcher.ratio()`는 대략 다음 구조로 계산된다.

```text
ratio = 2M / T
```

여기서 \(M\)은 두 문자열 사이에서 매칭된 문자 수의 합이고, \(T\)는 두 문자열 길이의 합이다. 값은 0과 1 사이이며 1에 가까울수록 유사하다.

중요한 점은 `SequenceMatcher`가 같은 위치의 글자를 단순 비교하는 방식이 아니라는 점이다. 예를 들어 `금융통화위원회`와 `통화위원회금융`은 위치가 달라도 `통화위원회`라는 긴 공통 블록이 있으므로 유사도가 0이 아니다. 두 문자열 길이가 모두 7이고, 공통 매칭 블록 길이가 5라면 단순 계산상 `2 × 5 / 14 = 0.714` 수준의 유사도가 나온다.

### 예시

```text
A = "금융통화위원회"
B = "통화위원회금융"
```

두 문자열은 글자 집합이 같지만 순서가 다르다. `SequenceMatcher`는 `통화위원회`라는 연속 공통 구간을 찾아낸다. 따라서 유사도는 0이 아니라 약 0.71 수준으로 나온다.

```python
from difflib import SequenceMatcher

a = "금융통화위원회"
b = "통화위원회금융"

score = SequenceMatcher(None, a, b).ratio()
print(score)
```

긴 문단에서 같은 표현이 여러 번 나오는 경우에는 작동 방식이 더 복잡하다. 예를 들어 다음 두 문단을 보자.

```text
A = "금리가 상승했다. 환율이 상승했다. 유가가 상승했다."
B = "환율이 상승했다. 금리가 상승했다. 유가가 상승했다."
```

`상승했다`가 여러 번 등장하므로 가능한 매칭 후보가 많다. `SequenceMatcher`는 반복 표현을 모두 동일하게 단순 가산하는 것이 아니라, 전체적으로 가장 긴 공통 매칭 블록을 만들 수 있는 조합을 찾는다. 순서가 유지되는 반복 표현은 유사도를 높이지만, 문단 순서가 크게 바뀌면 같은 표현이 많아도 유사도가 제한적으로 나올 수 있다.

### 구현 코드

```python
from difflib import SequenceMatcher

def sequence_similarity(a: str, b: str, *, autojunk: bool = True) -> float:
    return SequenceMatcher(None, a, b, autojunk=autojunk).ratio()

print(sequence_similarity("금융통화위원회", "통화위원회금융"))

a = "금리 상승 환율 상승 유가 상승"
b = "유가 상승 환율 상승 금리 상승"

print(sequence_similarity(a, b))
```

토큰 단위로 비교하고 싶으면 문자열이 아니라 토큰 리스트를 넣을 수 있다.

```python
from difflib import SequenceMatcher

tokens_a = "금리 상승 환율 상승 유가 상승".split()
tokens_b = "유가 상승 환율 상승 금리 상승".split()

score = SequenceMatcher(None, tokens_a, tokens_b).ratio()
print(score)
```

### 성능 및 속도

짧은 제목 비교에서는 빠르게 동작한다. 하지만 긴 본문에 대해 모든 기사쌍을 비교하면 성능이 급격히 나빠진다. 기사 수가 \(n\)이면 전수 비교는 \(O(n^2)\)이고, 각 문자열 길이가 \(m\)이면 개별 비교도 부담이 크다.

기사 1,200건이면 비교쌍은 다음과 같다.

```text
1,200 × 1,199 / 2 = 719,400쌍
```

각 쌍마다 긴 본문 전체를 비교하면 실무적으로 매우 느리다. 따라서 `SequenceMatcher`는 제목처럼 짧은 문자열 비교에는 적합하지만, 본문 중복 제거의 주 알고리즘으로는 부적합하다.

### 유의사항

`SequenceMatcher`는 순서와 연속성에 민감하다. 같은 단어가 포함되어 있어도 문단 순서가 바뀌면 유사도가 낮아질 수 있다. 반대로 흔한 문구가 길게 반복되면 실제 의미가 달라도 유사도가 높아질 수 있다.

또 하나 중요한 점은 `autojunk` 휴리스틱이다. 긴 시퀀스에서 특정 요소가 지나치게 자주 등장하면 popular element로 간주되어 매칭 기준점에서 제외될 수 있다. 문자열을 그대로 넣으면 요소는 글자 하나가 된다. 한국어 긴 본문에서는 `다`, `이`, `가`, 공백 같은 글자가 매우 자주 등장할 수 있다. 토큰 리스트를 넣으면 `금리`, `상승`, `밝혔다` 같은 단어 단위로 반복 판단이 이루어진다.

따라서 긴 본문에서는 `SequenceMatcher` 단독 사용보다 TF-IDF 기반 벡터 유사도가 더 안정적이다.

---

## 4. Jaccard Similarity

### 개념과 원리

Jaccard similarity는 두 집합의 교집합 크기를 합집합 크기로 나눈 값이다. 텍스트 중복 제거에서는 문장을 토큰 집합으로 변환한 뒤, 두 문서가 얼마나 많은 토큰을 공유하는지 측정하는 데 사용한다.

공식은 다음과 같다.

```text
J(A, B) = |A ∩ B| / |A ∪ B|
```

값은 0과 1 사이이며, 1이면 두 집합이 완전히 같고 0이면 공통 토큰이 없다는 뜻이다. Jaccard는 토큰의 순서를 고려하지 않는다. 따라서 단어 순서가 바뀐 제목이나 짧은 문장 비교에 강하다.

### 예시

```text
A = "국고채 금리 상승 회사채 스프레드 확대"
B = "회사채 스프레드 확대 국고채 금리 상승"
```

두 문장은 단어 순서는 다르지만 토큰 집합은 같다.

```text
A_tokens = {국고채, 금리, 상승, 회사채, 스프레드, 확대}
B_tokens = {회사채, 스프레드, 확대, 국고채, 금리, 상승}
```

따라서 Jaccard similarity는 1이다.

### 구현 코드

```python
import re

def tokenize(text: str) -> set[str]:
    return set(re.findall(r"[가-힣A-Za-z0-9]+", text))

def jaccard_similarity(a: str, b: str) -> float:
    set_a = tokenize(a)
    set_b = tokenize(b)

    if not set_a and not set_b:
        return 1.0
    if not set_a or not set_b:
        return 0.0

    return len(set_a & set_b) / len(set_a | set_b)
```

### 성능 및 속도

Jaccard similarity는 토큰화 후 집합 연산을 수행하므로 개별 비교는 비교적 빠르다. 그러나 모든 문서쌍에 대해 적용하면 여전히 \(O(n^2)\) 문제가 발생한다. 제목처럼 짧은 문자열에는 적합하지만 긴 본문 전체를 전수 비교하는 방식으로 사용하면 비효율적이다.

### 유의사항

Jaccard는 토큰 빈도와 중요도를 반영하지 않는다. `금리`가 10번 나오든 1번 나오든 집합에서는 한 번만 반영된다. 또한 `기자`, `밝혔다`, `시장`처럼 흔한 단어도 자동으로 낮게 가중되지 않는다. 긴 본문 비교에서는 TF-IDF보다 정보량이 부족할 수 있다.

---

## 5. TF-IDF Term Frequency-Inverse Document Frequency

### 개념과 원리

TF-IDF는 문서를 벡터 공간에 표현하기 위한 정보검색 기법이다. 문서 내에서 자주 등장하는 토큰에 높은 가중치를 주되, 전체 문서 집합에서 흔하게 등장하는 토큰의 중요도는 낮춘다. 즉, 단순 빈도 term frequency와 희소성 inverse document frequency를 결합한 가중치다.

TF는 특정 문서 \(d\)에서 토큰 \(t\)가 얼마나 자주 등장하는지를 나타낸다. IDF는 전체 문서 집합 \(D\)에서 토큰 \(t\)가 얼마나 드문지를 나타낸다.

일반적인 형태는 다음과 같다.

```text
tfidf(t, d, D) = tf(t, d) × idf(t, D)
idf(t, D) = log(N / df(t))
```

여기서 \(N\)은 전체 문서 수, \(df(t)\)는 토큰 \(t\)가 등장한 문서 수다. scikit-learn은 smoothing과 normalization을 포함한 변형식을 사용한다.

TF-IDF의 핵심은 문서를 구분하는 표현에 더 높은 가중치를 부여하는 것이다. 뉴스에서는 `기자`, `밝혔다`, `관계자`, `시장` 같은 표현이 여러 기사에 자주 등장한다. 이런 표현은 문서 구분력이 낮다. 반면 `CRS`, `수요예측`, `국고채 30년`, `PF 브릿지론`, `스프레드 확대` 같은 표현은 특정 기사군을 구분하는 데 더 유용하다.

### 예시

세 개의 문서가 있다고 하자.

```text
문서 A: 국고채 금리 상승 회사채 스프레드 확대
문서 B: 국고채 금리 상승 원화 약세
문서 C: PF 브릿지론 캐피탈 유동성 리스크
```

단순 빈도만 보면 `금리`, `상승` 같은 단어가 중요해 보인다. 그러나 전체 문서 집합에서 `국고채`, `스프레드`, `PF`, `브릿지론` 같은 표현은 특정 문서군을 더 잘 구분한다. TF-IDF는 이런 구분력을 수치화한다.

TF-IDF를 적용하면 각 문서는 다음과 같은 고차원 벡터로 변환된다.

```text
feature = [국고채, 금리, 회사채, 스프레드, PF, 브릿지론, CRS]

문서 A = [0.30, 0.25, 0.28, 0.35, 0.00, 0.00, 0.00]
문서 B = [0.31, 0.24, 0.00, 0.00, 0.00, 0.00, 0.00]
문서 C = [0.00, 0.05, 0.00, 0.00, 0.40, 0.38, 0.00]
```

문서 A와 B는 국고채·금리 축에서 일부 유사하지만, A와 C는 거의 다른 방향의 벡터가 된다.

### 구현 코드

```python
from sklearn.feature_extraction.text import TfidfVectorizer

docs = [
    "국고채 금리 상승 회사채 스프레드 확대",
    "국고채 금리 상승 원화 약세",
    "PF 브릿지론 캐피탈 유동성 리스크",
]

vectorizer = TfidfVectorizer(
    analyzer="char",
    ngram_range=(3, 5),
    max_features=50000,
    min_df=1,
)

X = vectorizer.fit_transform(docs)

print(X.shape)  # (문서 수, feature 수)
print(type(X))  # scipy sparse matrix
```

### 성능 및 속도

TF-IDF 벡터화의 시간은 문서 수와 각 문서에서 추출되는 토큰 수에 비례한다. 문서 수를 \(n\), 평균 토큰 수를 \(m\), vocabulary size를 \(v\)라고 하면 토큰 추출과 가중치 계산은 대략 \(O(nm)\) 구조다. 결과는 sparse matrix로 저장되므로 고차원 벡터라도 대부분의 0을 저장하지 않는다.

`max_features`를 크게 잡으면 표현력은 좋아지지만 메모리와 계산량이 늘어난다. `min_df`를 높이면 너무 드문 토큰을 제거해 메모리 사용량을 줄일 수 있지만 고유 표현 일부를 잃을 수 있다.

### 유의사항

TF-IDF는 의미 semantic similarity를 직접 이해하지 않는다. 표현이 완전히 다르지만 의미가 같은 문서는 낮은 유사도로 평가될 수 있다. 반대로 같은 보도자료를 조금만 수정한 기사는 높은 유사도로 잘 탐지한다. 따라서 TF-IDF는 의미 중복 탐지보다 표면적 near duplicate 탐지에 적합하다.

또한 IDF는 전체 문서 집합에 의존한다. 특정 카테고리만 따로 벡터화할지, 전체 기사에 대해 한 번에 벡터화할지에 따라 가중치가 달라질 수 있다. 전체 문서 기준으로 벡터화하면 카테고리 간 공통 표현의 가중치가 낮아지고, 카테고리별로 벡터화하면 해당 카테고리 내부의 세밀한 차이를 더 잘 반영할 수 있다.

---

## 6. Character n-gram

### 개념과 원리

Character n-gram은 텍스트를 단어가 아니라 연속된 문자 조각으로 분해하는 방식이다. \(n\)-gram은 길이 \(n\)의 연속 부분 문자열이다. 예를 들어 `국고채금리상승`이라는 문자열의 3-gram은 다음과 같다.

```text
국고채
고채금
채금리
금리상
리상승
```

4-gram은 다음과 같다.

```text
국고채금
고채금리
채금리상
금리상승
```

5-gram은 다음과 같다.

```text
국고채금리
고채금리상
채금리상승
```

`ngram_range=(3, 5)`는 3글자, 4글자, 5글자 조각을 모두 feature 후보로 사용한다는 뜻이다.

한국어 뉴스에서는 단어 단위 tokenization보다 char n-gram이 실용적이다. 한국어는 조사, 어미, 띄어쓰기 변화가 많다. 예를 들어 다음 문장들은 표면적으로 조금씩 다르지만 유사한 의미와 패턴을 갖는다.

```text
국고채 금리가 상승했다
국고채금리가 상승했다
국고채 금리 상승세
국고채 금리는 상승 흐름을 보였다
```

단어 기준으로 자르면 `금리가`, `금리`, `금리는`이 다른 토큰으로 취급될 수 있다. 하지만 char n-gram은 `국고채`, `금리`, `금리상`, `상승` 같은 공통 조각을 포착한다.

### 예시

두 문서가 있다고 하자.

```text
A: 국고채 금리가 상승하고 회사채 스프레드가 확대됐다
B: 국고채금리 상승에 회사채 스프레드 확대 우려가 커졌다
```

단어 tokenization은 띄어쓰기와 어미 차이에 민감하다. 그러나 char n-gram은 두 문서에서 다음 조각들을 공통으로 찾는다.

```text
국고채
금리상
회사채
스프레드
확대
```

따라서 두 문서는 비슷한 TF-IDF 벡터로 변환된다.

### 구현 코드

```python
from sklearn.feature_extraction.text import TfidfVectorizer

texts = [
    "국고채 금리가 상승했다",
    "국고채금리가 상승했다",
    "국고채 금리 상승세",
]

vectorizer = TfidfVectorizer(
    analyzer="char",
    ngram_range=(3, 5),
    min_df=1,
)

X = vectorizer.fit_transform(texts)
features = vectorizer.get_feature_names_out()

print(features[:30])
```

### 성능 및 속도

char n-gram은 단어 tokenization보다 feature 후보 수가 많아질 수 있다. 길이 \(m\)의 문자열에서 단일 n에 대해 생성되는 n-gram 수는 대략 \(m-n+1\)개다. `ngram_range=(3,5)`이면 3-gram, 4-gram, 5-gram을 모두 생성하므로 문서당 feature 후보 수가 늘어난다.

다만 결과 행렬은 sparse matrix로 저장되므로 실제 메모리는 관리 가능하다. `max_features`, `min_df`를 통해 feature 수를 제한하는 것이 중요하다.

### 유의사항

char n-gram은 의미 단위가 아니라 문자 패턴을 본다. boilerplate가 많이 남아 있으면 실제로 다른 기사도 비슷하게 보일 수 있다. 정규화와 boilerplate 제거가 중요한 이유다.

또한 n 값 선택이 중요하다. 너무 짧은 n-gram은 흔한 조각이 많아 오탐이 늘 수 있고, 너무 긴 n-gram은 표현 변화에 약해진다. 한국어 뉴스 중복 제거에서는 3~5가 균형적이다.

---

## 7. Cosine Similarity

### 개념과 원리

Cosine similarity는 두 벡터의 방향 유사도를 측정하는 지표다. 문서를 TF-IDF 벡터로 표현한 뒤, 두 문서 벡터가 얼마나 비슷한 방향을 가리키는지 계산한다.

공식은 다음과 같다.

```text
cos(A, B) = (A · B) / (||A|| ||B||)
```

여기서 \(A · B\)는 두 벡터의 내적이고, \(||A||\), \(||B||\)는 각 벡터의 L2 norm이다. 값이 1에 가까울수록 두 벡터의 방향이 같고, 0에 가까울수록 무관하다.

문서 유사도에서 cosine similarity가 자주 사용되는 이유는 문서 길이에 비교적 둔감하기 때문이다. 긴 문서는 단순 빈도 총량이 크지만, cosine은 벡터의 크기보다 방향을 본다. 즉, 짧은 기사와 긴 기사라도 같은 주제·같은 표현 구조를 공유하면 높은 유사도를 가질 수 있다.

### 예시

다음 세 문서가 있다고 하자.

```text
A: 국고채 금리 상승 회사채 스프레드 확대
B: 국고채 금리 상승 회사채 스프레드 확대 우려
C: PF 브릿지론 캐피탈 유동성 리스크
```

A와 B는 공통 feature가 많기 때문에 TF-IDF 벡터 방향이 비슷하다. A와 C는 핵심 feature가 거의 다르므로 벡터 방향이 다르다.

```text
cos(A, B) ≈ 0.90 이상
cos(A, C) ≈ 낮음
```

중복 제거에서는 threshold를 설정한다.

```text
similarity >= 0.88 → 중복 후보
similarity < 0.88 → 비중복
```

### 구현 코드

```python
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

docs = [
    "국고채 금리 상승 회사채 스프레드 확대",
    "국고채 금리 상승 회사채 스프레드 확대 우려",
    "PF 브릿지론 캐피탈 유동성 리스크",
]

vectorizer = TfidfVectorizer(analyzer="char", ngram_range=(3, 5))
X = vectorizer.fit_transform(docs)

sim_matrix = cosine_similarity(X)

print(sim_matrix)
```

### 성능 및 속도

Cosine similarity는 sparse matrix 연산으로 계산할 수 있어 문자열 직접 비교보다 훨씬 빠르다. 하지만 모든 문서쌍에 대해 유사도를 계산하면 여전히 \(O(n^2)\) 구조가 된다. `cosine_similarity(X)`는 \(n \times n\) 행렬을 생성하기 때문에 문서 수가 커질수록 메모리 사용량도 \(O(n^2)\)로 증가한다.

따라서 대량 문서에서는 전체 similarity matrix를 생성하기보다 `NearestNeighbors`로 각 문서별 상위 k개 유사 후보만 추출하는 방식이 적합하다.

### 유의사항

Cosine similarity는 문장 순서나 논리 구조를 고려하지 않는다. 같은 단어 또는 문자 조각을 많이 공유하면 유사도가 높아질 수 있다. 따라서 같은 정책 발표를 다루는 분석 기사와 단순 속보 기사도 유사하게 평가될 수 있다. 정보 손실을 줄이려면 threshold를 보수적으로 설정해야 한다.

---

## 8. NearestNeighbors k-Nearest Neighbor Search

### 개념과 원리

NearestNeighbors는 각 데이터 포인트에 대해 가장 가까운 이웃 \(k\)개를 찾는 방법이다. 중복 제거에서는 각 기사 벡터에 대해 전체 기사 중 가장 유사한 후보만 추출하는 데 사용한다. 핵심 목적은 모든 기사쌍을 비교하지 않고 후보군을 제한하는 것이다.

`metric="cosine"`을 사용하면 cosine distance 기준으로 가까운 이웃을 찾는다. scikit-learn에서 반환하는 값은 similarity가 아니라 distance다.

```text
cosine distance = 1 - cosine similarity
cosine similarity = 1 - cosine distance
```

예를 들어 distance가 0.08이면 similarity는 0.92다.

```text
similarity = 1 - 0.08 = 0.92
```

### 예시

기사 1,200건이 있고 `n_neighbors=10`으로 설정한다고 하자.

전수 비교 후보 수는 다음과 같다.

```text
1,200 × 1,199 / 2 = 719,400쌍
```

NearestNeighbors 후보 수는 대략 다음 수준이다.

```text
1,200 × 10 = 12,000개 후보
```

자기 자신, 중복 pair, threshold 미달 pair를 제외하면 실제 중복 후보는 더 줄어든다.

`algorithm="brute"`라는 이름 때문에 결국 전수 비교 아니냐고 생각할 수 있다. 하지만 여기서의 brute는 Python for-loop로 긴 문자열을 72만 번 비교하는 방식이 아니다. sparse TF-IDF 행렬에 대해 최적화된 벡터 연산을 수행하는 방식이다. 고차원 sparse vector에서는 tree 기반 탐색이 잘 작동하지 않는 경우가 많아 brute 방식이 오히려 현실적인 선택이다.

### 구현 코드

```python
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.neighbors import NearestNeighbors

docs = [
    "국고채 금리 상승 회사채 스프레드 확대",
    "국고채금리 상승에 회사채 스프레드 확대 우려",
    "PF 브릿지론 캐피탈 유동성 리스크",
]

vectorizer = TfidfVectorizer(
    analyzer="char",
    ngram_range=(3, 5),
    max_features=50000,
    min_df=1,
)
X = vectorizer.fit_transform(docs)

k = min(10, len(docs))

nn = NearestNeighbors(
    metric="cosine",
    algorithm="brute",
    n_neighbors=k,
)

nn.fit(X)
distances, indices = nn.kneighbors(X)

threshold = 0.88
pairs = set()

for i, neighbors in enumerate(indices):
    for distance, j in zip(distances[i], neighbors):
        if i == j:
            continue

        similarity = 1 - distance

        if similarity >= threshold:
            pair = tuple(sorted((i, j)))
            pairs.add(pair)

print(pairs)
```

### 성능 및 속도

NearestNeighbors는 후보군을 \(O(nk)\) 수준으로 제한한다. 여기서 \(k\)는 각 문서별 nearest neighbor 수다. k를 10으로 고정하면 기사 수가 늘어나도 후속 threshold 검증 단계는 거의 선형적으로 증가한다.

엄밀히 말하면 `algorithm="brute"`는 내부적으로 거리 계산을 수행하므로 고차원 데이터에서 완전한 sublinear search는 아니다. 그러나 긴 문자열을 Python 레벨에서 반복 비교하는 것과는 성능 차이가 크다. 벡터화된 sparse matrix 연산은 C/NumPy/SciPy 레벨에서 최적화되어 있기 때문이다.

### 유의사항

NearestNeighbors 결과에는 자기 자신이 포함된다. 자기 자신은 distance 0, similarity 1이므로 반드시 제외해야 한다.

또한 A의 이웃으로 B가 나오고, B의 이웃으로 A가 나올 수 있다. 같은 pair를 중복 처리하지 않으려면 다음처럼 정렬된 tuple로 관리한다.

```python
pair = tuple(sorted((i, j)))
```

`n_neighbors`가 너무 낮으면 큰 중복 클러스터에서 일부 중복을 놓칠 수 있다. 너무 높으면 후보 수가 늘어나 속도가 느려진다. 일반적으로 10에서 시작하고, 중복이 많이 남으면 20으로 높이는 방식이 적절하다.

---

## 9. char n-gram TF-IDF + cosine similarity + NearestNeighbors 결합 구조

### 개념과 원리

이 결합 구조는 대량 문서의 near duplicate detection을 위한 실용적 접근이다. 각 구성 요소의 역할은 명확히 분리된다.

```text
char n-gram TF-IDF  = 한국어 본문을 문자 조각 기반 중요도 벡터로 변환
cosine similarity   = 두 기사 벡터의 방향 유사도를 계산
NearestNeighbors    = 모든 기사쌍을 보지 않고 가장 유사한 후보만 추출
```

즉, 이 방식은 다음 세 가지 전환을 수행한다.

```text
문자열 직접 비교 → 벡터 공간 비교
전수 비교 → 후보군 비교
단순 빈도 비교 → 중요도 가중 비교
```

긴 본문을 직접 비교하면 순서, 반복 표현, 길이, boilerplate, 문단 구조에 민감하고 느리다. 반면 TF-IDF 벡터는 본문을 특징 공간에 투영하고, cosine similarity는 벡터 방향을 비교하며, NearestNeighbors는 후보군을 제한한다.

### 예시

다음 세 문서를 생각해보자.

```text
A: 국고채 금리가 상승하고 회사채 스프레드가 확대됐다
B: 국고채금리 상승에 회사채 스프레드 확대 우려가 커졌다
C: PF 브릿지론 캐피탈 유동성 리스크가 부각됐다
```

1단계에서 char n-gram을 추출한다.

```text
A, B 공통 조각:
국고채
금리상
회사채
스프레드
확대

C 고유 조각:
브릿지론
캐피탈
유동성
리스크
```

2단계에서 TF-IDF 가중치를 계산한다. `국고채`, `회사채`, `스프레드`, `브릿지론` 같은 조각은 문서 구분에 기여한다.

3단계에서 cosine similarity를 계산한다.

```text
similarity(A, B) = 높음
similarity(A, C) = 낮음
similarity(B, C) = 낮음
```

4단계에서 NearestNeighbors는 A의 가장 가까운 이웃으로 B를 반환하고, C는 threshold 미만이면 중복으로 보지 않는다.

### 구현 코드

```python
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.neighbors import NearestNeighbors

def find_tfidf_duplicate_pairs(
    docs: list[str],
    threshold: float = 0.88,
    n_neighbors: int = 10,
    max_features: int = 50000,
    ngram_range: tuple[int, int] = (3, 5),
    min_df: int = 2,
):
    if len(docs) <= 1:
        return []

    vectorizer = TfidfVectorizer(
        analyzer="char",
        ngram_range=ngram_range,
        max_features=max_features,
        min_df=min_df,
    )

    X = vectorizer.fit_transform(docs)

    k = min(n_neighbors, len(docs))

    nn = NearestNeighbors(
        metric="cosine",
        algorithm="brute",
        n_neighbors=k,
    )
    nn.fit(X)

    distances, indices = nn.kneighbors(X)

    pairs = {}

    for i, neighbor_indices in enumerate(indices):
        for distance, j in zip(distances[i], neighbor_indices):
            if i == j:
                continue

            similarity = 1 - distance

            if similarity >= threshold:
                pair = tuple(sorted((i, j)))

                # 같은 pair가 여러 번 나오면 더 높은 similarity를 보존
                pairs[pair] = max(pairs.get(pair, 0.0), similarity)

    return [
        {"i": i, "j": j, "similarity": sim}
        for (i, j), sim in pairs.items()
    ]
```

### 성능 및 속도

기사 수가 1,200건이라고 하자. 전수 비교는 약 719,400쌍이다. 반면 `n_neighbors=10`이면 후보는 최대 약 12,000개다. 이는 비교 후보 수를 약 98% 이상 줄인다.

```text
전수 비교 후보: 719,400쌍
NearestNeighbors 후보: 약 12,000개
```

또한 비교 방식 자체도 다르다. 기존 방식은 Python 레벨에서 긴 문자열을 직접 비교한다. 개선 방식은 sparse matrix 기반 벡터 연산을 사용한다. 따라서 속도 개선은 후보 수 감소와 벡터화 연산 최적화가 결합된 결과다.

### 유의사항

이 결합 구조는 의미적 동의어를 깊게 이해하지 않는다. 예를 들어 `유동성 경색`과 `자금 조달 여건 악화`처럼 의미는 비슷하지만 표면 표현이 다르면 유사도가 낮을 수 있다. 반대로 같은 정책 발표를 다룬 여러 기사처럼 표면 표현이 많이 겹치지만 분석 관점이 다른 기사들은 유사도가 높게 나올 수 있다.

따라서 threshold는 보수적으로 시작해야 한다. 정보 손실이 중요한 도메인에서는 중복이 일부 남는 것보다 정상 기사를 잘못 제거하는 것이 더 위험하다.

---

## 10. Sparse Matrix

### 개념과 원리

Sparse matrix는 대부분의 원소가 0인 행렬을 효율적으로 저장하는 자료구조다. TF-IDF 벡터는 고차원이다. feature가 50,000개 있어도 한 기사에 실제 등장하는 n-gram은 일부에 불과하다. 따라서 대부분의 원소는 0이다.

dense matrix는 모든 원소를 저장하지만 sparse matrix는 0이 아닌 값의 위치와 값만 저장한다. scikit-learn의 `TfidfVectorizer`는 기본적으로 sparse matrix를 반환한다.

### 예시

문서-토큰 행렬이 다음과 같다고 하자.

```text
          국고채  금리  PF  CRS  스프레드
문서 A      0.3   0.2  0   0    0.4
문서 B      0.2   0.3  0   0    0.3
문서 C      0     0.1  0.5 0    0
```

실제 feature가 50,000개라면 대부분은 0이다. sparse matrix는 0이 아닌 값만 저장한다.

### 구현 코드

```python
from sklearn.feature_extraction.text import TfidfVectorizer
from scipy.sparse import issparse

docs = [
    "국고채 금리 상승 회사채 스프레드 확대",
    "PF 브릿지론 캐피탈 유동성 리스크",
]

vectorizer = TfidfVectorizer(analyzer="char", ngram_range=(3, 5))
X = vectorizer.fit_transform(docs)

print(type(X))
print(issparse(X))  # True

# 피해야 할 코드
# dense_X = X.toarray()
```

### 성능 및 속도

문서 수를 \(n\), feature 수를 \(v\)라고 하면 dense matrix는 \(O(nv)\) 메모리를 요구한다. 반면 sparse matrix는 non-zero 원소 수를 \(z\)라고 할 때 \(O(z)\)에 가깝다. TF-IDF 기반 중복 제거에서는 \(z \ll nv\)인 경우가 대부분이다.

### 유의사항

가장 중요한 주의사항은 `.toarray()`를 호출하지 않는 것이다. sparse matrix를 dense matrix로 변환하면 메모리 사용량이 급증한다. 기사 수와 feature 수가 늘어나면 작은 테스트에서는 보이지 않던 메모리 병목이 발생한다.

---

## 11. Union-Find Disjoint Set Union

### 개념과 원리

Union-Find는 서로소 집합 disjoint set을 관리하는 자료구조다. 중복 제거에서는 유사하다고 판단된 기사쌍들을 연결해 중복 그룹을 구성하는 데 사용한다.

중복 관계는 단순한 1:1 관계가 아니다. A와 B가 유사하고, B와 C가 유사하다면 A와 C의 직접 유사도가 threshold를 넘지 않더라도 같은 중복 그룹으로 묶는 것이 자연스럽다.

주요 연산은 두 가지다.

```text
find(x): x가 속한 집합의 대표 원소를 찾음
union(a, b): a와 b가 속한 집합을 합침
```

경로 압축 path compression과 union by rank 또는 size를 적용하면 거의 상수 시간에 가깝게 동작한다.

### 예시

```text
A-B similarity = 0.91
B-C similarity = 0.90
D-E similarity = 0.93
```

Union-Find를 적용하면 다음 그룹이 만들어진다.

```text
Group 1: A, B, C
Group 2: D, E
```

### 구현 코드

```python
class UnionFind:
    def __init__(self, items):
        self.parent = {x: x for x in items}
        self.rank = {x: 0 for x in items}

    def find(self, x):
        if self.parent[x] != x:
            self.parent[x] = self.find(self.parent[x])
        return self.parent[x]

    def union(self, a, b):
        root_a = self.find(a)
        root_b = self.find(b)

        if root_a == root_b:
            return

        if self.rank[root_a] < self.rank[root_b]:
            self.parent[root_a] = root_b
        elif self.rank[root_a] > self.rank[root_b]:
            self.parent[root_b] = root_a
        else:
            self.parent[root_b] = root_a
            self.rank[root_a] += 1

    def groups(self):
        result = {}
        for x in self.parent:
            root = self.find(x)
            result.setdefault(root, []).append(x)
        return list(result.values())
```

### 성능 및 속도

Union-Find는 매우 빠르다. path compression과 union by rank를 사용하면 \(m\)번의 연산에 대한 시간복잡도는 \(O(m \alpha(n))\)로 알려져 있다. \(\alpha(n)\)은 inverse Ackermann function으로 실무적인 입력 크기에서는 사실상 상수다.

### 유의사항

Union-Find는 연결 관계를 전이적으로 확장한다. 이로 인해 chaining 문제가 생길 수 있다. 예를 들어 A-B, B-C, C-D가 각각 threshold를 조금 넘으면 A와 D가 직접적으로는 별로 유사하지 않아도 같은 그룹으로 묶일 수 있다. threshold를 너무 낮게 잡으면 큰 오탐 그룹이 생길 수 있다.

---

## 12. 대표 원소 선택 Representative Selection

### 개념과 원리

중복 그룹이 형성되면 그룹 안에서 하나의 대표 문서를 선택해야 한다. 대표 원소 선택은 알고리즘적 중복 제거와 도메인 판단이 만나는 지점이다. 단순히 임의의 문서를 남기면 정보 품질이 낮은 기사가 대표로 선택될 수 있다.

대표 원소 선택은 그룹 내 각 문서에 점수 함수를 정의하고, 그 점수가 가장 높은 문서를 유지하는 방식으로 볼 수 있다.

```text
score(article) = f(source_quality, body_length, title_specificity, original_order)
```

중복 제거의 목표가 정보 손실 최소화라면 대표 문서는 신뢰도, 정보량, 구체성을 기준으로 선택되어야 한다.

### 예시

| article_id | source | source score | body length | title length | order |
|---|---|---:|---:|---:|---:|
| A | 일반 매체 | 0 | 2,100 | 28 | 1 |
| B | 전문 매체 | 5 | 1,900 | 25 | 2 |
| C | 경제지 | 4 | 2,500 | 35 | 3 |

source score를 최우선으로 보면 B가 대표다. body length를 최우선으로 보면 C가 대표다. 어떤 기준을 우선할지는 도메인 목적에 따라 달라진다.

### 구현 코드

```python
def select_representative(group, source_priority: dict[str, int]):
    def key(article):
        source_score = source_priority.get(article["source_domain"], 0)
        body_len = len(article.get("normalized_body") or "")
        title_len = len(article.get("title") or "")
        original_order = article.get("search_order", 10**9)

        return (
            source_score,
            body_len,
            title_len,
            -original_order,
        )

    return max(group, key=key)
```

### 성능 및 속도

대표 원소 선택은 각 중복 그룹을 한 번 순회하는 작업이다. 전체 문서 수를 \(n\)이라고 하면 시간복잡도는 \(O(n)\)이다. 중복 탐지 단계에 비해 매우 가볍다.

### 유의사항

대표 선택 기준은 결과 품질에 직접적인 영향을 준다. source priority만 지나치게 강조하면 더 긴 분석 기사를 제거할 수 있고, body length만 강조하면 신뢰도가 낮은 매체가 남을 수 있다. 따라서 대표 문서 선택 기준은 결과 검토와 함께 조정해야 한다.

---

## 13. Threshold 기반 이진 분류

### 개념과 원리

중복 제거의 최종 판단은 유사도 점수를 기준으로 중복 여부를 결정하는 이진 분류 문제다.

```text
if similarity >= threshold:
    duplicate = True
else:
    duplicate = False
```

threshold는 오탐 false positive과 미탐 false negative 사이의 균형점이다. threshold를 낮추면 더 많은 문서를 중복으로 제거하지만 정상 문서까지 제거할 위험이 커진다. threshold를 높이면 확실한 중복만 제거하지만 중복이 남을 가능성이 커진다.

### 예시

| similarity | threshold=0.88 판단 | threshold=0.92 판단 |
|---:|---|---|
| 0.95 | 중복 | 중복 |
| 0.90 | 중복 | 비중복 |
| 0.86 | 비중복 | 비중복 |

### 구현 코드

```python
def is_duplicate(similarity: float, threshold: float = 0.88) -> bool:
    return similarity >= threshold
```

### 성능 및 속도

threshold 비교 자체는 \(O(1)\)이다. 성능 문제는 유사도 점수를 얼마나 많이 계산하느냐에서 발생한다. 따라서 threshold 방식은 candidate generation과 결합되어야 실용적이다.

### 유의사항

중복 제거에는 절대적 정답 threshold가 없다. 데이터 특성, 정규화 품질, n-gram 설정, feature 수, 카테고리 구성에 따라 적정 threshold가 달라진다. 정보 손실이 중요한 도메인에서는 보수적 threshold에서 시작하는 것이 적절하다.

---

## 14. 후보군 축소 Candidate Generation 또는 Blocking

### 개념과 원리

대량 문서 중복 제거에서는 전체 pair를 모두 비교하지 않고, 중복 가능성이 높은 후보쌍만 먼저 생성한다. 이를 candidate generation 또는 blocking이라고 한다. 전체 비교 비용을 낮추기 위한 핵심 아이디어다.

중복 제거는 일반적으로 다음 두 단계로 나뉜다.

```text
1. Candidate Generation: 유사할 가능성이 있는 pair만 빠르게 찾음
2. Candidate Verification: 후보 pair에 대해 정밀 유사도 기준 적용
```

TF-IDF + NearestNeighbors 구조에서는 NearestNeighbors가 candidate generation 역할을 하고, cosine similarity threshold가 candidate verification 역할을 한다.

### 예시

1,200개 문서 전체 pair는 약 719,400개다. 그러나 각 문서당 유사 후보 10개만 생성하면 후보는 최대 약 12,000개 수준이다. 이 후보 중 threshold 이상인 pair만 실제 중복으로 판단한다.

### 구현 코드

```python
def generate_candidate_pairs(distances, indices, threshold: float):
    pairs = set()

    for i, neighbors in enumerate(indices):
        for distance, j in zip(distances[i], neighbors):
            if i == j:
                continue

            similarity = 1 - distance
            if similarity < threshold:
                continue

            pair = tuple(sorted((i, j)))
            pairs.add(pair)

    return pairs
```

### 성능 및 속도

candidate generation은 후속 검증 대상 수를 \(O(nk)\) 수준으로 제한한다. \(k\)를 고정하면 문서 수가 증가해도 후보 검증은 거의 선형으로 증가한다.

### 유의사항

candidate generation은 recall과 속도 사이의 trade-off를 갖는다. k가 너무 작으면 중복 후보를 놓칠 수 있고, k가 너무 크면 속도 이점이 줄어든다. 중복 클러스터가 큰 데이터에서는 k=10이 부족할 수 있다.

---

## 15. 종합 비교

| 이론 | 주 용도 | 장점 | 한계 |
|---|---|---|---|
| 문자열 정규화 | 비교 입력 안정화 | 오탐·미탐 동시 감소 | 과도한 정규화 시 정보 손실 |
| 해시 | 완전 동일 본문 제거 | 매우 빠름, 오탐 거의 없음 | near duplicate 탐지 불가 |
| SequenceMatcher | 짧은 제목 유사도 | 순서 기반 유사도 반영 | 긴 본문 대량 비교에 느림 |
| Jaccard | 토큰 집합 유사도 | 순서 변화에 강함 | 빈도·중요도 반영 약함 |
| TF-IDF | 문서 벡터화 | 특징적 표현 가중 | 의미 이해는 제한적 |
| char n-gram | 한국어 표면 패턴 포착 | 형태소 분석기 불필요 | boilerplate에 민감 |
| cosine similarity | 벡터 방향 유사도 | 문서 길이 차이에 강함 | 문장 순서 반영 약함 |
| NearestNeighbors | 후보군 축소 | 전수 비교 회피 | k가 낮으면 미탐 가능 |
| sparse matrix | 고차원 벡터 저장 | 메모리 효율적 | dense 변환 시 병목 |
| union-find | 중복 그룹화 | 전이적 중복 처리 | chaining 오탐 가능 |
| representative selection | 대표 문서 선택 | 정보 품질 보존 | 기준 설계가 주관적 |
| thresholding | 중복 판정 | 단순·해석 가능 | 데이터별 튜닝 필요 |

---

## 16. 결론

중복 제거는 단일 알고리즘이 아니라 여러 이론의 조합이다. 완전 동일 본문은 해시로 빠르게 제거하고, near duplicate는 TF-IDF 벡터와 cosine similarity로 탐지한다. 전수 비교 비용을 줄이기 위해 NearestNeighbors로 후보군을 제한하고, 유사 pair는 Union-Find로 그룹화한다. 마지막으로 대표 문서 선정 기준을 적용해 정보 가치가 높은 문서만 유지한다.

긴 본문 중복 제거에서는 특히 다음 조합이 실용적이다.

```text
char n-gram TF-IDF
+ cosine similarity
+ NearestNeighbors
```

이 조합은 한국어 문서의 띄어쓰기·어미 변화에 비교적 강하고, 흔한 표현의 가중치를 낮추며, 모든 문서쌍을 비교하지 않고 유사 후보만 추출한다.

핵심 설계 원리는 다음과 같다.

```text
문자열 직접 비교보다 벡터 공간 비교가 대량 문서에 적합하다.
전수 비교보다 후보군 비교가 확장성에 유리하다.
단순 빈도보다 TF-IDF 중요도 가중이 중복 판단에 안정적이다.
중복 제거의 목표는 문서 수 축소가 아니라 정보 손실 최소화다.
```

---

## 17. NewsCrawlerMB `body_dedupe` 적용 점검

본 절은 위 이론이 NewsCrawlerMB의 [`steps/body_dedupe.py`](NewsCrawlerMB/steps/body_dedupe.py)에 어떻게 반영되었는지, 그리고 그 구현의 예상 시간복잡도를 정리한다.

### 판정

v3의 본문 중복 제거 핵심 파이프라인은 `body_dedupe`에 **잘 적용**되어 있다. 문서 예시의 sklearn 코드와 구현 디테일만 다르다.

구현 순서:

```text
정규화
→ failed/low-quality 제외
→ SHA256 exact
→ (카테고리별) char n-gram TF-IDF
→ L2 정규화 벡터의 내적 = cosine
→ inverted index 기반 top-k 후보
→ threshold
→ Union-Find
→ 대표 문서 선택
```

### 이론 ↔ 구현 대응

| v3 요소 | `body_dedupe` | 상태 |
|---|---|---|
| 정규화 (HTML·기자·저작권·사진·공백) | `normalize_body_for_dedupe` | 적용 (regex; BeautifulSoup 미사용) |
| 숫자·%·만기 등 핵심 정보 보존 | `NON_CONTENT_PATTERN`이 숫자·`%`·`.`·`-` 유지 | 적용 |
| SHA256 exact | `compute_body_hash` → hash 그룹 | 적용 |
| char n-gram TF-IDF | 기본 `char`, ngram 3–5, IDF + L2 | 적용 |
| cosine similarity | 벡터 L2 정규화 후 내적 = cosine | 적용 |
| top-k 후보 (NearestNeighbors) | inverted index + top-k | 적용 (sklearn NN 아님) |
| threshold (기본 0.88) | `BODY_TFIDF_COSINE_THRESHOLD` | 적용 |
| Union-Find | path compression + union by rank | 적용 |
| 대표 선택 | press priority → body 길이 → title 길이 → search_order | 적용 |
| sparse 표현 | `dict[int, float]` + feature hashing | 적용 (scipy sparse 아님) |
| SequenceMatcher / Jaccard | 본문 단계에 없음 | 의도적 (제목 단계 `title_dedupe` 전용) |

### 문서 예시 코드와의 차이 (의도적 구현 선택)

- sklearn `TfidfVectorizer` / `NearestNeighbors` 대신 pure Python 구현과 Adler32 feature hashing을 사용한다. feature 차원은 \(v \le 16384\)로 클램프한다.
- 벡터화 입력은 본문 앞 **2000자**만 사용한다 (`_TFIDF_TEXT_CAP`). 원문 `body`는 AI 요약용으로 유지하고, live drop 시에만 `None`으로 해제한다.
- TF-IDF는 전역이 아니라 **카테고리별**로 수행한다 (blocking).
- 피크 메모리 완화를 위해 카테고리 처리 후 `gc.collect()`, 중간 `del`, dropped body 해제를 수행한다.

Feature hashing은 명시적 vocabulary 대비 충돌 가능성이 있으나, 일일 뉴스 규모와 메모리 한도에서는 실용적이다. cosine은 L2 정규화된 sparse 벡터의 내적으로 계산하므로 sklearn cosine과 동일한 기하학을 따른다.

### 예상 시간복잡도

기호:

| 기호 | 의미 |
|---|---|
| \(n\) | hash 생존 후 카테고리 내 문서 수 |
| \(m\) | 평균 정규화 길이 (\(m \le 2000\)) |
| \(t\) | 문서당 n-gram 수, \(t=\Theta(m)\) (`ngram_range=(3,5)` 기준) |
| \(z\) | 문서 벡터 nonzero 개수 |
| \(v\) | feature 상한 (\(\le 16384\)) |
| \(k\) | nearest neighbor 수 (기본 10) |
| \(\bar{L}\) | feature당 평균 posting list 길이 |
| \(C\) | 카테고리 수 |

| 단계 | 복잡도 |
|---|---|
| 정규화 + SHA256 | \(O(nm)\) |
| exact hash 그룹핑 | 평균 \(O(n)\) |
| TF-IDF (2-pass n-gram + IDF) | \(O(nt)=O(nm)\) |
| inverted top-k cosine | 기대 \(O(n z \bar{L})\), \(\bar{L} \ll n\)일 때 전수 비교보다 작음. 최악(공통 feature 과다) \(O(n^2 z)\) |
| top-k 추출 | \(O(n \cdot s \log k)\), \(s\)는 점수 후보 수 (\(\le n\)) |
| Union-Find + 대표 선택 | \(O(nk\,\alpha(n)+n)\) |

카테고리별로 수행하므로 전체는 대략 다음과 같다.

\[
\sum_{c=1}^{C} O\!\left(n_c m + n_c z \bar{L}_c + n_c k \log k\right)
\]

\(k\)가 고정되고 n-gram이 문서를 잘 구분하면 \(\bar{L}\)이 작아져 실질적으로 **\(O(nm + nk)\) 근처**가 된다. 이는 본문 SequenceMatcher 전수 비교 \(O(n^2 m)\)보다 훨씬 작다.

일일 운영 규모 예: \(n \sim 10^2\!-\!10^3\), \(m \le 2000\), \(k=10\)이면 TF-IDF 구축과 inverted similarity가 지배 항이며, pair 후보는 최대 약 \(O(nk)\) 수준으로 제한된다.
