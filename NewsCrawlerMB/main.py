from __future__ import annotations

import os
import sys

# Step 5 TF-IDF/NN 전 OpenBLAS 피크 메모리 완화 (라이브러리 로드 전 설정)
for _blas_key in (
    "OPENBLAS_NUM_THREADS",
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
):
    os.environ.setdefault(_blas_key, "1")

from news_crawler.pipeline import main


if __name__ == "__main__":
    sys.exit(main())
