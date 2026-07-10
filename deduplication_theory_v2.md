
# 중복 제거 로직에 등장하는 핵심 이론 정리

## 1. 문자열 정규화 Text Normalization

### 개념과 원리

문자열 정규화는 서로 다른 원천에서 수집된 텍스트를 비교 가능한 표준 형태로 변환하는 전처리 과정이다. 중복 제거에서 정규화는 알고리즘의 입력 공간을 안정화하는 역할을 한다. 동일한 기사라도 HTML 태그, 기자명, 이메일, 사진 설명, 저작권 문구, 줄바꿈, 특수문자, 공백 패턴이 다르면 원문 문자열은 달라진다. 반대로 서로 다른 기사라도 언론사 boilerplate가 과도하게 남아 있으면 불필요하게 유사하게 보일 수 있다.

이론적으로 정규화는 원문 문자열 \(x\)를 비교용 문자열 \(f(x)\)로 사상하는 함수로 볼 수 있다. 좋은 정규화 함수는 의미 보존성과 노이즈 제거 사이의 균형을 맞춰야 한다. 즉, 중복 판단에 필요한 핵심 정보는 보존하면서 비교에 방해되는 표현은 제거해야 한다. 중복 제거에서는 정규화가 부족하면 미탐 false negative이 늘고, 정규화가 과하면 오탐 false positive이 늘어난다.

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

이렇게 변환하면 같은 기사에 붙은 기자명이나 저작권 문구 차이 때문에 중복 탐지가 실패하는 문제를 줄일 수 있다.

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

    # 저작권, 재배포 금지 boilerplate 제거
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

정규화는 각 문서를 한 번씩 순회하는 과정이므로 시간복잡도는 문서 총 길이를 \(L\)이라고 할 때 \(O(L)\)이다. 기사 수가 \(n\), 평균 본문 길이가 \(m\)이면 전체 시간복잡도는 \(O(nm)\)이다. 대부분의 정규화 연산은 정규표현식 기반 선형 스캔이므로 이후 TF-IDF, 최근접 이웃 탐색 대비 병목이 되는 경우는 많지 않다.

다만 정규표현식이 지나치게 복잡하거나 backtracking이 심한 패턴을 사용하면 성능이 급격히 악화될 수 있다. 따라서 greedy 패턴, 중첩 반복 패턴, 범위가 넓은 `.*` 사용은 주의해야 한다.

### 유의사항

정규화에서 가장 중요한 것은 의미 보존이다. 예를 들어 숫자, 금리, bp, %, 조원, 달러, 만기, 발행액, 수요예측 배수 등은 중복 판단뿐 아니라 후속 요약 단계에서도 중요하므로 제거해서는 안 된다. 또한 언론사명이나 기자명을 무조건 제거하면 본문 비교에는 유리하지만, 원문 추적이나 디버깅에는 불리할 수 있다. 따라서 원본 `body`와 정규화된 `normalized_body`를 분리해 저장하는 것이 바람직하다.

---

## 2. 해시 기반 완전 중복 제거 Cryptographic Hashing

### 개념과 원리

해시 함수는 임의 길이의 입력 문자열을 고정 길이의 해시값으로 변환하는 함수다. 중복 제거에서는 정규화된 본문에 대해 SHA256 같은 암호학적 해시 함수를 적용해 완전히 동일한 본문을 빠르게 식별한다. 두 문서의 정규화 문자열이 완전히 같다면 해시값도 같다.

수학적으로 해시 함수는 다음과 같은 사상이다.

```text
h: {0,1}* → {0,1}^k
```

여기서 \(k\)는 해시 비트 길이다. SHA256의 경우 \(k=256\)이다. 암호학적 해시 함수는 충돌 가능성이 극도로 낮도록 설계되어 있으므로, 실무 중복 제거에서는 같은 SHA256 값을 가진 본문을 동일 본문으로 간주할 수 있다.

### 예시

두 기사의 정규화 본문이 다음과 같이 동일하다고 하자.

```text
국고채 금리가 상승하고 회사채 스프레드가 확대됐다
```

두 기사에 대해 SHA256을 적용하면 동일한 해시값이 나온다.

```text
article_a_hash = 9f8c...
article_b_hash = 9f8c...
```

이 경우 별도 유사도 계산 없이 완전 중복으로 처리할 수 있다.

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

해시 기반 중복 제거는 각 문서에 대해 해시를 한 번 계산하고 해시 테이블에 삽입하는 구조다. 시간복잡도는 전체 본문 길이를 \(L\)이라 할 때 \(O(L)\)이고, 기사 수 기준으로는 평균 \(O(n)\)에 가깝다. 공간복잡도는 해시 테이블 저장을 위해 \(O(n)\)이다.

완전 동일 본문을 먼저 제거하면 후속 TF-IDF 벡터화 대상 문서 수가 줄어든다. 따라서 해시 중복 제거는 정확도뿐 아니라 전체 파이프라인 성능 개선에도 기여한다.

### 유의사항

해시 방식은 near duplicate를 잡지 못한다. 본문 끝의 저작권 문구 하나, 기자명 하나, 문장 하나만 달라도 해시값은 완전히 달라진다. 따라서 해시는 완전 중복 제거에는 강하지만 유사 중복 제거에는 부적합하다. 또한 해시 비교의 정확도는 정규화 품질에 의존한다. 정규화가 부실하면 동일 기사라도 해시가 달라지고, 정규화가 과하면 다른 기사가 같은 본문처럼 변할 수 있다.

---

## 3. SequenceMatcher 기반 문자열 유사도

### 개념과 원리

`SequenceMatcher`는 Python `difflib`에 포함된 문자열 시퀀스 유사도 알고리즘이다. 기본 아이디어는 두 시퀀스에서 가장 긴 공통 부분열 matching block을 반복적으로 찾고, 전체 길이 대비 공통 부분의 비중을 유사도로 산출하는 것이다. 완전한 편집거리 edit distance는 아니지만, 문자열의 순서와 연속성을 반영하기 때문에 제목처럼 짧은 텍스트의 유사도 계산에 유용하다.

`SequenceMatcher.ratio()`는 대략 다음 구조로 계산된다.

```text
ratio = 2M / T
```

여기서 \(M\)은 두 문자열 사이에서 매칭된 문자 수의 합이고, \(T\)는 두 문자열 길이의 합이다. 값은 0과 1 사이이며, 1에 가까울수록 유사하다.

### 예시

```text
A = "금통위 앞두고 회사채 시장 숨고르기"
B = "금통위 앞두고 회사채 시장 숨고르기…투자자 단기물 이동"
```

두 제목은 앞부분이 거의 동일하므로 `SequenceMatcher` 유사도가 높게 나온다. 제목 중복 제거 단계에서는 이 값을 threshold와 비교해 중복 여부를 판단할 수 있다.

### 구현 코드

```python
from difflib import SequenceMatcher

def sequence_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()

title_a = "금통위 앞두고 회사채 시장 숨고르기"
title_b = "금통위 앞두고 회사채 시장 숨고르기 투자자 단기물 이동"

score = sequence_similarity(title_a, title_b)

if score >= 0.8:
    print("duplicate candidate")
```

### 성능 및 속도

짧은 제목 비교에서는 빠르게 동작한다. 그러나 긴 본문에 대해 모든 기사쌍을 비교하면 성능이 급격히 나빠진다. 기사 수가 \(n\)일 때 전수 비교는 \(O(n^2)\)이고, 각 문자열 길이가 \(m\)이면 비교 자체도 가볍지 않다. 따라서 본문 1,200건을 전수 비교하면 약 719,400쌍에 대해 긴 문자열 유사도 계산이 발생한다.

이 때문에 `SequenceMatcher`는 제목 중복 제거에는 적합하지만 본문 중복 제거의 주 알고리즘으로 사용하기에는 부적합하다. 본문에서는 TF-IDF 같은 벡터 기반 방식으로 후보군을 줄인 후, 애매한 후보쌍에 대해서만 보조적으로 사용하는 것이 바람직하다.

### 유의사항

`SequenceMatcher`는 문자열의 순서와 연속성을 강하게 반영한다. 같은 내용을 다루더라도 문장 순서가 바뀌거나 표현이 크게 달라지면 유사도가 낮게 나올 수 있다. 반대로 제목이 비슷하지만 실제 기사 내용이 다른 경우에는 오탐이 발생할 수 있다. 따라서 제목 기준 중복 제거에서는 `SequenceMatcher`만 단독으로 쓰기보다 token 기반 Jaccard similarity와 함께 사용하는 것이 안정적이다.

---

## 4. Jaccard Similarity

### 개념과 원리

Jaccard similarity는 두 집합의 교집합 크기를 합집합 크기로 나눈 값이다. 텍스트 중복 제거에서는 문장을 토큰 집합으로 변환한 뒤, 두 문서가 얼마나 많은 토큰을 공유하는지 측정하는 데 사용한다.

공식은 다음과 같다.

```text
J(A, B) = |A ∩ B| / |A ∪ B|
```

값은 0과 1 사이이며, 1이면 두 집합이 완전히 동일하고 0이면 공통 토큰이 없다는 의미다.

Jaccard는 토큰의 등장 순서를 고려하지 않는다. 따라서 단어 순서가 조금 달라도 같은 토큰을 공유하면 높은 유사도를 얻을 수 있다.

### 예시

```text
A = "국고채 금리 상승 회사채 스프레드 확대"
B = "회사채 스프레드 확대 국고채 금리 상승"
```

두 문장은 단어 순서는 다르지만 토큰 집합은 거의 같다.

```text
A_tokens = {국고채, 금리, 상승, 회사채, 스프레드, 확대}
B_tokens = {회사채, 스프레드, 확대, 국고채, 금리, 상승}
```

따라서 Jaccard similarity는 1에 가깝다.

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

score = jaccard_similarity(
    "국고채 금리 상승 회사채 스프레드 확대",
    "회사채 스프레드 확대 국고채 금리 상승"
)
```

### 성능 및 속도

Jaccard similarity는 두 텍스트를 토큰 집합으로 바꾼 뒤 집합 연산을 수행하므로 비교 자체는 비교적 빠르다. 하지만 모든 기사쌍에 대해 수행하면 여전히 \(O(n^2)\) 문제가 발생한다. 제목처럼 짧은 문자열에는 부담이 작지만, 긴 본문에 대해서는 토큰화와 집합 생성 비용이 누적된다.

따라서 본문 중복 제거에서는 Jaccard를 전수 비교 방식으로 사용하기보다는 TF-IDF로 후보군을 좁힌 뒤 보조 지표로 활용하는 편이 적절하다.

### 유의사항

Jaccard는 토큰 빈도와 중요도를 반영하지 않는다. 예를 들어 `금리`가 10번 등장하든 1번 등장하든 집합에서는 한 번만 반영된다. 또한 `기자`, `밝혔다`, `시장`처럼 흔한 단어도 특별히 낮게 가중되지 않는다. 따라서 긴 본문 유사도 계산에서는 TF-IDF보다 정보량이 부족할 수 있다.

---

## 5. TF-IDF Term Frequency-Inverse Document Frequency

### 개념과 원리

TF-IDF는 문서를 벡터 공간에 표현하기 위한 정보검색 기법이다. 문서 내에서 자주 등장하는 토큰에 높은 가중치를 주되, 전체 문서 집합에서 흔하게 등장하는 토큰의 중요도는 낮춘다. 즉, 단순 빈도 term frequency와 희소성 inverse document frequency를 결합한 가중치다.

TF는 특정 문서 \(d\)에서 토큰 \(t\)가 등장하는 빈도다. IDF는 전체 문서 집합 \(D\)에서 해당 토큰이 얼마나 드문지를 나타낸다.

일반적인 형태는 다음과 같다.

```text
tfidf(t, d, D) = tf(t, d) × idf(t, D)
idf(t, D) = log(N / df(t))
```

여기서 \(N\)은 전체 문서 수, \(df(t)\)는 토큰 \(t\)가 등장한 문서 수다. scikit-learn은 smoothing과 normalization을 포함한 변형식을 사용한다.

TF-IDF의 핵심은 흔한 단어의 영향력을 낮추고 문서를 구분하는 특징적 단어의 영향력을 높이는 것이다. 뉴스에서는 `기자`, `밝혔다`, `관계자`, `시장` 같은 표현보다 `CRS`, `수요예측`, `국고채`, `PF`, `스프레드` 같은 표현이 문서 구분에 더 중요하다.

### 예시

세 개의 기사 집합이 있다고 하자.

```text
문서 A: 국고채 금리 상승 회사채 스프레드 확대
문서 B: 국고채 금리 상승 원화 약세
문서 C: PF 브릿지론 캐피탈 유동성 리스크
```

`금리`는 A와 B에 등장하므로 어느 정도 중요하지만, `국고채`, `스프레드`, `PF`, `브릿지론` 등은 특정 문서군을 더 잘 구분한다. TF-IDF는 이러한 구분력을 수치화해 각 문서를 고차원 벡터로 변환한다.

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
```

### 성능 및 속도

TF-IDF 벡터화의 시간은 문서 수와 각 문서에서 추출되는 토큰 수에 비례한다. 문서 수를 \(n\), 평균 토큰 수를 \(m\), vocabulary size를 \(v\)라고 하면 대략 \(O(nm)\) 수준에서 토큰 추출과 가중치 계산이 일어난다. 결과 행렬은 sparse matrix로 저장되기 때문에 대부분의 원소가 0인 고차원 벡터도 효율적으로 처리할 수 있다.

`max_features`를 크게 잡으면 표현력은 좋아지지만 메모리와 계산량이 늘어난다. `min_df`를 높이면 너무 드문 토큰을 제거해 메모리 사용량을 줄일 수 있지만, 특정 기사만의 고유 표현을 잃을 수 있다.

### 유의사항

TF-IDF는 의미 semantic similarity를 직접 이해하지 않는다. 표현이 완전히 다르지만 의미가 같은 문서는 낮은 유사도로 평가될 수 있다. 반대로 동일한 보도자료를 조금만 수정한 기사는 높은 유사도로 잘 탐지한다. 따라서 TF-IDF는 의미 중복 탐지보다는 표면적 near duplicate 탐지에 적합하다.

또한 TF-IDF는 전체 문서 집합을 기준으로 IDF를 계산하므로, 수집된 문서군의 구성에 따라 가중치가 달라진다. 특정 카테고리 기사만 따로 벡터화할지, 전체 기사에 대해 한 번에 벡터화할지도 결과에 영향을 줄 수 있다.

---

## 6. Character n-gram

### 개념과 원리

Character n-gram은 텍스트를 단어가 아니라 연속된 문자 조각으로 분해하는 방식이다. \(n\)-gram은 길이 \(n\)의 연속 부분 문자열을 의미한다. 예를 들어 `국고채금리상승`이라는 문자열의 3-gram은 `국고채`, `고채금`, `채금리`, `금리상`, `리상승`이다.

한국어는 조사, 어미, 띄어쓰기 변형이 많기 때문에 단어 단위 tokenization이 불안정할 수 있다. character n-gram은 형태소 분석기 없이도 유사한 표현을 상당히 잘 포착한다. 특히 뉴스 중복 제거처럼 문장 표면 패턴이 유사한 문서를 찾는 문제에서는 강력한 실용적 선택이다.

### 예시

다음 세 문장은 의미와 표면 패턴이 매우 유사하다.

```text
국고채 금리가 상승했다
국고채금리가 상승했다
국고채 금리 상승세
```

단어 기준으로는 띄어쓰기와 어미 차이 때문에 토큰이 달라질 수 있다. 반면 char 3~5gram은 `국고채`, `금리`, `금리상`, `상승`과 같은 겹치는 문자 조각을 많이 생성한다. 따라서 TF-IDF 벡터가 유사하게 형성된다.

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

print(features[:20])
```

### 성능 및 속도

char n-gram은 단어 tokenization보다 feature 수가 많아질 수 있다. 특히 ngram 범위를 넓히면 생성되는 특징 수가 증가한다. 예를 들어 길이 \(m\)의 문서에서 단일 n에 대해 생성되는 n-gram 수는 대략 \(m-n+1\)개다. ngram_range=(3,5)이면 3gram, 4gram, 5gram을 모두 생성하므로 문서당 feature 후보 수가 늘어난다.

하지만 sparse matrix로 저장되기 때문에 실제 메모리 사용량은 관리 가능하다. `max_features`, `min_df` 설정으로 feature 수를 제어하는 것이 중요하다.

### 유의사항

char n-gram은 의미 단위가 아니라 문자 패턴을 본다. 따라서 우연히 같은 문구가 많이 반복되거나 boilerplate가 많이 남아 있으면 실제로 다른 기사도 유사하다고 판단할 수 있다. 정규화와 boilerplate 제거가 중요한 이유다. 또한 너무 짧은 n-gram을 쓰면 공통 조각이 과도하게 많아져 오탐이 늘 수 있고, 너무 긴 n-gram을 쓰면 표현 변화에 약해진다. 한국어 뉴스 중복 제거에서는 3~5가 균형적이다.

---

## 7. Cosine Similarity

### 개념과 원리

Cosine similarity는 두 벡터의 방향 유사도를 측정하는 지표다. 문서를 TF-IDF 벡터로 표현한 뒤, 두 문서 벡터가 얼마나 비슷한 방향을 가리키는지 계산한다.

공식은 다음과 같다.

```text
cos(A, B) = (A · B) / (||A|| ||B||)
```

여기서 \(A · B\)는 두 벡터의 내적이고, \(||A||\), \(||B||\)는 각 벡터의 L2 norm이다. 값이 1에 가까울수록 두 벡터의 방향이 같고, 0에 가까울수록 무관하다.

Cosine similarity가 문서 비교에 적합한 이유는 문서 길이에 비교적 둔감하기 때문이다. 같은 주제를 다룬 짧은 기사와 긴 기사는 토큰 빈도 총량은 다르지만, TF-IDF 벡터의 방향은 비슷할 수 있다.

### 예시

```text
기사 A: 국고채 금리 상승 회사채 스프레드 확대
기사 B: 국고채 금리 상승 회사채 스프레드 확대 우려
기사 C: PF 브릿지론 캐피탈 유동성 리스크
```

A와 B는 같은 토큰 구조를 공유하므로 cosine similarity가 높다. A와 C는 핵심 토큰이 거의 다르므로 유사도가 낮다.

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

Cosine similarity는 sparse matrix 연산으로 계산할 수 있어 문자열 직접 비교보다 훨씬 빠르다. 하지만 모든 문서쌍에 대해 유사도를 계산하면 여전히 \(O(n^2)\) 구조가 된다. 따라서 기사 수가 많을 때는 전체 cosine similarity matrix를 무조건 생성하지 않고, NearestNeighbors 같은 후보군 축소 방식을 함께 사용하는 것이 바람직하다.

특히 `cosine_similarity(X)`는 \(n \times n\) 행렬을 만들기 때문에 n이 커질수록 메모리 사용량도 \(O(n^2)\)로 증가한다. 1,200건 정도는 가능하지만 향후 데이터가 커질 경우 비효율적이다.

### 유의사항

Cosine similarity는 벡터 방향을 보기 때문에 동일한 비율의 토큰 구성을 가진 문서를 유사하다고 본다. 그러나 문장 순서나 논리 구조는 고려하지 않는다. 같은 단어를 많이 공유하지만 내용의 관점이 다른 기사도 유사하게 평가될 수 있다. 따라서 중복 판단 threshold는 보수적으로 시작하는 것이 좋다.

---

## 8. NearestNeighbors k-Nearest Neighbor Search

### 개념과 원리

NearestNeighbors는 각 데이터 포인트에 대해 가장 가까운 이웃 k개를 찾는 알고리즘이다. 중복 제거에서는 각 기사 벡터에 대해 전체 기사 중 가장 유사한 후보만 추출하는 데 사용한다. 목적은 모든 기사쌍을 비교하는 전수 비교를 피하는 것이다.

`metric="cosine"`을 사용하면 cosine distance 기준으로 가까운 이웃을 찾는다. scikit-learn에서 반환하는 값은 similarity가 아니라 distance다.

```text
cosine similarity = 1 - cosine distance
```

따라서 distance가 0.05이면 similarity는 0.95다.

### 예시

기사 1,200건이 있고 `n_neighbors=10`으로 설정하면 각 기사마다 가장 가까운 10개 기사만 후보로 가져온다. 전수 비교는 약 719,400쌍이지만, nearest neighbor 후보는 최대 약 12,000개 수준이다.

```text
전수 비교 후보 수 = 1,200 × 1,199 / 2 = 719,400
NearestNeighbors 후보 수 ≈ 1,200 × 10 = 12,000
```

### 구현 코드

```python
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.neighbors import NearestNeighbors

docs = [
    "국고채 금리 상승 회사채 스프레드 확대",
    "국고채 금리 상승 회사채 스프레드 확대 우려",
    "PF 브릿지론 캐피탈 유동성 리스크",
]

vectorizer = TfidfVectorizer(analyzer="char", ngram_range=(3, 5))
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
    for dist, j in zip(distances[i], neighbors):
        if i == j:
            continue

        similarity = 1 - dist
        if similarity >= threshold:
            pair = tuple(sorted((i, j)))
            pairs.add(pair)

print(pairs)
```

### 성능 및 속도

NearestNeighbors는 데이터 구조와 metric에 따라 다양한 알고리즘을 사용할 수 있다. 고차원 sparse TF-IDF 벡터에서는 tree 기반 방법이 효과적이지 않은 경우가 많아 `algorithm="brute"`가 일반적으로 사용된다. 이름은 brute지만 scikit-learn 내부의 최적화된 벡터 연산과 sparse matrix 연산을 활용하므로 Python 레벨 문자열 전수 비교보다 훨씬 빠르다.

후보 수는 대략 \(O(nk)\)로 제한된다. k가 10이면 각 문서당 최대 10개 이웃만 보므로 후속 threshold 비교와 union 작업은 가볍다.

### 유의사항

NearestNeighbors 결과에는 자기 자신이 포함된다. 자기 자신은 similarity 1.0이므로 반드시 제외해야 한다. 또한 A의 이웃으로 B가 나오고 B의 이웃으로 A가 나오는 중복 pair가 발생할 수 있으므로 정렬된 tuple로 중복 pair를 제거해야 한다.

`n_neighbors`가 너무 낮으면 큰 중복 클러스터에서 일부 중복을 놓칠 수 있다. 너무 높으면 후보 수가 증가해 속도가 느려진다. 일반적으로 10에서 시작하고 중복이 많이 남으면 20으로 높이는 방식이 적절하다.

---

## 9. Sparse Matrix

### 개념과 원리

Sparse matrix는 대부분의 원소가 0인 행렬을 효율적으로 저장하는 자료구조다. TF-IDF 벡터는 고차원이다. 예를 들어 feature가 50,000개 있어도 한 기사에 실제 등장하는 n-gram은 일부에 불과하다. 따라서 대부분의 원소는 0이다.

dense matrix는 모든 원소를 저장하지만, sparse matrix는 0이 아닌 값의 위치와 값만 저장한다. scikit-learn의 `TfidfVectorizer`는 기본적으로 sparse matrix를 반환한다.

### 예시

문서-토큰 행렬이 다음과 같다고 하자.

```text
          국고채  금리  PF  CRS  스프레드
문서 A      0.3   0.2  0   0    0.4
문서 B      0.2   0.3  0   0    0.3
문서 C      0     0.1  0.5 0    0
```

실제 feature가 50,000개라면 대부분은 0이다. sparse matrix는 0이 아닌 값만 저장해 메모리 사용량을 줄인다.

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

sparse matrix는 메모리 효율성이 매우 높다. 문서 수가 \(n\), feature 수가 \(v\)일 때 dense matrix는 \(O(nv)\) 메모리를 요구한다. 반면 sparse matrix는 non-zero 원소 수를 \(z\)라고 하면 \(O(z)\)에 가깝다.

TF-IDF 기반 중복 제거에서 sparse matrix를 유지하면 벡터화, nearest neighbor 탐색, cosine 계산을 훨씬 효율적으로 수행할 수 있다.

### 유의사항

가장 중요한 주의사항은 `.toarray()`를 호출하지 않는 것이다. sparse matrix를 dense matrix로 변환하면 메모리 사용량이 급증한다. 작은 테스트에서는 문제가 없어 보일 수 있지만, 기사 수와 feature 수가 증가하면 쉽게 메모리 병목이 발생한다.

또한 `max_features`와 `min_df`를 적절히 설정해야 한다. feature 수를 과도하게 늘리면 sparse matrix라 하더라도 메모리와 계산량이 증가한다.

---

## 10. Union-Find Disjoint Set Union

### 개념과 원리

Union-Find는 서로소 집합 disjoint set을 관리하는 자료구조다. 중복 제거에서는 유사하다고 판단된 기사쌍들을 연결해 중복 그룹을 구성하는 데 사용한다.

중복 관계는 단순한 1:1 관계가 아니다. A와 B가 유사하고, B와 C가 유사하면 A와 C의 직접 유사도가 threshold를 넘지 않더라도 같은 중복 그룹으로 묶는 것이 자연스럽다. Union-Find는 이러한 연결 요소 connected components를 효율적으로 구성한다.

주요 연산은 두 가지다.

```text
find(x): x가 속한 집합의 대표 원소를 찾음
union(a, b): a와 b가 속한 집합을 합침
```

경로 압축 path compression과 union by rank 또는 size를 적용하면 거의 상수 시간에 가깝게 동작한다.

### 예시

다음과 같은 유사 pair가 있다고 하자.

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

이후 각 그룹에서 대표 기사 하나만 유지하고 나머지는 중복으로 제거한다.

### 구현 코드

```python
class UnionFind:
    def __init__(self, items):
        self.parent = {x: x for x in items}
        self.rank = {x: 0 for x in items}

    def find(self, x):
        if self.parent[x] != x:
            self.parent[x] = self.find(self.parent[x])  # path compression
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


article_ids = ["A", "B", "C", "D", "E"]
uf = UnionFind(article_ids)

uf.union("A", "B")
uf.union("B", "C")
uf.union("D", "E")

print(uf.groups())
```

### 성능 및 속도

Union-Find는 매우 빠르다. path compression과 union by rank를 사용하면 \(m\)번의 연산에 대한 시간복잡도는 \(O(m \alpha(n))\)로 알려져 있다. 여기서 \(\alpha(n)\)은 inverse Ackermann function으로, 실무적인 입력 크기에서는 사실상 상수로 볼 수 있다.

따라서 중복 후보 pair가 수천~수만 개 수준이어도 union 작업은 병목이 되지 않는다.

### 유의사항

Union-Find는 연결 관계를 전이적으로 확장한다. 즉, A-B, B-C가 중복이면 A-C 유사도가 낮더라도 같은 그룹에 묶일 수 있다. 이 전이성은 중복 클러스터 구성에는 유용하지만, threshold를 너무 낮게 잡으면 서로 약하게 연결된 기사들이 큰 그룹으로 합쳐지는 chaining 문제가 발생할 수 있다. 따라서 cosine threshold와 nearest neighbor 수를 보수적으로 설정해야 한다.

---

## 11. 대표 원소 선택 Representative Selection

### 개념과 원리

중복 그룹이 형성되면 그룹 안에서 하나의 대표 문서를 선택해야 한다. 대표 원소 선택은 알고리즘적 중복 제거와 도메인 판단이 만나는 지점이다. 단순히 임의의 문서를 남기면 정보 품질이 낮은 기사가 대표로 선택될 수 있다.

대표 원소 선택은 그룹 내 각 기사에 대해 점수 함수를 정의하고, 그 점수가 가장 높은 기사를 유지하는 방식으로 볼 수 있다.

```text
score(article) = f(press_priority, body_length, title_length, original_order)
```

중복 제거의 목적은 정보 손실을 최소화하는 것이므로 신뢰도 높은 언론사, 긴 본문, 구체적인 제목을 우선하는 것이 합리적이다.

### 예시

중복 그룹에 세 기사가 있다고 하자.

| article_id | press | priority | body length | title length | order |
|---|---|---:|---:|---:|---:|
| A | 일반 매체 | 0 | 2,100 | 28 | 1 |
| B | 연합인포맥스 | 5 | 1,900 | 25 | 2 |
| C | 한국경제 | 4 | 2,500 | 35 | 3 |

priority press를 최우선으로 보면 B가 대표가 된다. body length를 최우선으로 보면 C가 대표가 된다. FICC 트레이딩 관점에서는 신뢰도 높은 전문 매체를 남기는 것이 중요하므로 priority를 우선 기준으로 둔다.

### 구현 코드

```python
def select_representative(group, priority_press: dict[str, int]):
    def key(article):
        press_score = priority_press.get(article["source_domain"], 0)
        body_len = len(article.get("normalized_body") or "")
        title_len = len(article.get("title") or "")
        original_order = article.get("search_order", 10**9)

        # original_order는 낮을수록 우선이므로 음수 처리
        return (
            press_score,
            body_len,
            title_len,
            -original_order,
        )

    return max(group, key=key)
```

### 성능 및 속도

대표 원소 선택은 각 중복 그룹을 한 번 순회하는 작업이다. 전체 기사 수를 \(n\)이라고 하면 시간복잡도는 \(O(n)\)이다. 중복 탐지 알고리즘에 비해 매우 가벼운 단계다.

### 유의사항

대표 원소 선택 기준은 도메인 목적에 맞게 설계해야 한다. 뉴스 중복 제거에서는 가장 긴 기사나 가장 먼저 수집된 기사가 항상 최선이 아니다. FICC 트레이딩 프로젝트에서는 연합인포맥스, 더벨, 인베스트조선 등 전문 매체의 정보 가치가 높을 수 있으므로 priority press를 반영하는 것이 합리적이다.

다만 priority press만 지나치게 우선하면 더 긴 원문이나 더 구체적인 분석 기사를 제거할 수 있다. 따라서 대표 기사 선정 결과를 `duplicate_of`, `body_tfidf_score`, `drop_reason`과 함께 저장해 사후 검증 가능성을 확보해야 한다.

---

## 12. Threshold 기반 이진 분류

### 개념과 원리

중복 제거의 최종 판단은 유사도 점수를 기준으로 중복 여부를 결정하는 이진 분류 문제로 볼 수 있다.

```text
if similarity >= threshold:
    duplicate = True
else:
    duplicate = False
```

threshold는 오탐 false positive과 미탐 false negative 사이의 균형점이다. threshold를 낮추면 더 많은 기사를 중복으로 제거하지만 정상 기사까지 제거할 위험이 커진다. threshold를 높이면 확실한 중복만 제거하지만 유사 중복이 남을 가능성이 커진다.

### 예시

| similarity | threshold=0.88 판단 | threshold=0.92 판단 |
|---:|---|---|
| 0.95 | 중복 | 중복 |
| 0.90 | 중복 | 비중복 |
| 0.86 | 비중복 | 비중복 |

0.90 유사도 기사는 threshold 0.88에서는 제거되지만, threshold 0.92에서는 유지된다.

### 구현 코드

```python
def is_duplicate(similarity: float, threshold: float = 0.88) -> bool:
    return similarity >= threshold

for sim in [0.95, 0.90, 0.86]:
    print(sim, is_duplicate(sim, 0.88))
```

### 성능 및 속도

threshold 비교 자체는 \(O(1)\)이다. 성능 문제는 유사도 점수를 얼마나 많이 계산하느냐에서 발생한다. 따라서 threshold 방식의 효율성은 NearestNeighbors 같은 후보군 축소 전략과 결합될 때 극대화된다.

### 유의사항

중복 제거에는 절대적 정답 threshold가 없다. 기사 데이터의 특성, 정규화 품질, n-gram 설정, 카테고리 구성에 따라 적정 threshold가 달라진다. 따라서 초기에는 보수적 threshold로 시작하고, 결과 JSON을 샘플링해 점진적으로 조정해야 한다.

---

## 13. 후보군 축소 Candidate Generation

### 개념과 원리

대량 문서 중복 제거에서는 전체 pair를 모두 비교하지 않고, 중복 가능성이 높은 후보쌍만 먼저 생성한다. 이를 candidate generation 또는 blocking이라고 한다. 전체 비교 비용을 낮추기 위한 핵심 아이디어다.

중복 제거는 일반적으로 다음 두 단계로 나뉜다.

```text
1. Candidate Generation: 유사할 가능성이 있는 pair만 빠르게 찾음
2. Candidate Verification: 후보 pair에 대해 정밀 유사도 기준 적용
```

TF-IDF + NearestNeighbors 구조에서 NearestNeighbors가 candidate generation 역할을 하고, cosine similarity threshold가 candidate verification 역할을 한다.

### 예시

1,200개 기사 전체 pair는 약 719,400개다. 그러나 각 기사당 유사 후보 10개만 생성하면 후보는 최대 12,000개 수준이다. 이 후보 중 threshold 이상인 pair만 실제 중복으로 판단한다.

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

candidate generation은 \(O(nk)\) 수준으로 후보 수를 제한한다. 여기서 \(k\)는 각 문서별 nearest neighbor 수다. k를 고정하면 기사 수가 증가해도 후속 검증 단계는 선형에 가깝게 증가한다.

### 유의사항

candidate generation은 recall과 속도 사이의 trade-off를 갖는다. k가 너무 작으면 중복 후보를 놓칠 수 있고, k가 너무 크면 속도 이점이 줄어든다. 중복 클러스터가 큰 데이터에서는 k=10이 부족할 수 있으므로, 중복이 많이 남는다면 k=20으로 조정할 수 있다.

---

## 14. 종합 비교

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

## 15. 결론

중복 제거는 단일 알고리즘이 아니라 여러 이론의 조합이다. 완전 동일 본문은 해시로 빠르게 제거하고, near duplicate는 TF-IDF 벡터와 cosine similarity로 탐지한다. 전수 비교 비용을 줄이기 위해 NearestNeighbors로 후보군을 제한하고, 유사 pair는 Union-Find로 그룹화한다. 마지막으로 대표 기사 선정 기준을 적용해 정보 가치가 높은 문서만 유지한다.

핵심 설계 원리는 다음과 같다.

```text
정확한 것은 먼저 싸게 제거한다.
비싼 비교는 후보군을 줄인 뒤 수행한다.
유사도는 점수일 뿐이므로 threshold와 사후 검증이 필요하다.
중복 제거의 최종 목표는 단순 압축이 아니라 정보 다양성과 품질 보존이다.
```
