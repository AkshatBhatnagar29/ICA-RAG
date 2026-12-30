# Indian contract law

The sections in force of three Acts: the Indian Contract Act 1872 (192 sections), the Specific Relief Act 1963 (46) and the Sale of Goods Act 1930 (66).

Source: the consolidated Acts published by the Government of India on [India Code](https://www.indiacode.nic.in), taken from the PDF copies in `GSMS-B/indian-law-indian-contract-act-1872`, `GSMS-B/indian-law-the-specific-relief-act-1963` and `GSMS-B/indian-law-sale-of-goods-act-1930` on Hugging Face. Their file dates are June 2021, December 2020 and May 2024.

Changes made: each section is stored on its own. Repealed sections, editors' footnotes, amendment brackets and chapter headings were left out. The text is read from the PDFs because the JSON files beside them run sections 233 to 238 of the Contract Act together.

| File | Contents |
|---|---|
| `documents.jsonl.gz` | One record per section, split into passages |
| `vectors.npy` | One E5-small vector per passage, in the same order |
| `glossary.json` | Everyday words and the words the Acts use for them, added to a question before searching |
| `questions.json` | 65 questions written for this project, with the section that answers each one. Search was adjusted on the 40 in `tuning` and only checked on the 25 in `check` |

Rebuild with `python scripts/build_contract_law_corpus.py <folder with the PDFs>`. Score search with `python scripts/evaluate_contract_law.py`.

Limits: no court judgments, no schedules, and no amendments made after the PDFs were published. Sections 5 and 55 of the Contract Act include the Uttar Pradesh amendments.
