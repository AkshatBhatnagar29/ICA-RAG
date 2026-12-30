# AILA 2019

Source: Bhattacharya et al., *AILA 2019 Precedent & Statute Retrieval Task*, https://doi.org/10.5281/zenodo.4063986, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Obtained from the MTEB copies on Hugging Face, `mteb/AILA_statutes` and `mteb/AILA_casedocs`, which keep the 82 statutes and 186 judgments used in the answer key (the original has 197 and about 3,000).

Changes made: titles and dates were separated from the text, and the text was split into passages.

| File | Contents |
|---|---|
| `documents.jsonl.gz` | Statutes and judgments, split into passages |
| `vectors.npy` | One E5-small vector per passage, in the same order |
| `answer-key.json` | 50 questions with their relevant statutes and judgments |

Rebuild with `python scripts/build_aila_corpus.py <folder>`. Score search with `python scripts/evaluate_aila.py`.

Limits: mostly criminal, constitutional and service law, no Indian Contract Act, no Act or section numbers, and some laws have been replaced since 2019.
