# Contract search evaluation

`scripts/evaluate_contracts.py` scores contract search on 116 questions about three
contracts. The PDFs and question files live in the project's `data/` folder, which is
not in this repository:

    python scripts/evaluate_contracts.py --data path/to/data [--rerank]

`corrections.json` replaces the expected quote of 10 questions. Those quotes do not
occur in the PDFs (broken quotation marks, "..." inside a quote, or wording that differs
from the document), so no search could ever score on them. Use `--original-key` to score
without the corrections.
