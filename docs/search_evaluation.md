# Semantic search evaluation

`make search-eval` compares both search modes over the 158 seeded documents
through the live API as the demo admin. The eight queries cover four document
families, with one literal query and one paraphrase per family. The evaluator
uses the seeded document titles to determine family membership.

- **Keyword** returned a relevant document in the top five for 4 of 8 queries,
  with MRR@5 of 0.500 and precision@5 of 0.500.
- **Semantic** returned a relevant document first for all 8 queries, with MRR@5
  of 1.000 and precision@5 of 0.950.

The results come from a small, synthetic English corpus and measure retrieval
by document family. Performance on real case files remains unmeasured.
