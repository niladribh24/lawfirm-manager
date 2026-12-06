"""Document Analysis (D8): a rule-based legal-document extractor plus the jobs that store its output.

nlp.extract  - pure text -> JSON extractor (no database, never reads data/nlp_gold.jsonl)
nlp.jobs     - runs the extractor for one document through the database write functions
"""
