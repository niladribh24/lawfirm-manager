"""Compare keyword and semantic retrieval over the seeded corpus via the live API."""
import argparse
import csv
from pathlib import Path
from statistics import mean

import httpx

ROOT = Path(__file__).resolve().parents[1]
# Each prefix labels the corresponding document family in the seed CSV.
QUERIES = (
    ("lease agreement", "Lease Agreement"),
    ("contract for renting commercial premises", "Lease Agreement"),
    ("first information report", "FIR No."),
    ("police record of a reported crime", "FIR No."),
    ("sale deed", "Sale Deed"),
    ("transfer ownership of real estate to a buyer", "Sale Deed"),
    ("software development agreement", "Software Development Agreement"),
    ("contract for building and delivering a custom application", "Software Development Agreement"),
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    with (ROOT / "data/users_plaintext.csv").open(encoding="utf-8", newline="") as file:
        admin = next(row for row in csv.DictReader(file) if row["role"] == "admin")
    with (ROOT / "data/csv/document.csv").open(encoding="utf-8", newline="") as file:
        documents = list(csv.DictReader(file))

    with httpx.Client(base_url=args.base_url, timeout=120) as client:
        login = client.post("/auth/login", data={key: admin[key] for key in ("username", "password")})
        login.raise_for_status()
        client.headers["Authorization"] = f"Bearer {login.json()['access_token']}"
        for mode in ("keyword", "semantic"):
            hits, reciprocal_ranks, precisions = [], [], []
            print(mode)
            for query, prefix in QUERIES:
                relevant = {int(d["doc_id"]) for d in documents if d["title"].startswith(prefix)}
                if not relevant:
                    raise ValueError(f"No seed documents for {prefix}")
                response = client.get("/search", params={"mode": mode, "q": query, "limit": 5})
                response.raise_for_status()
                matches = [d["doc_id"] in relevant for d in response.json()["documents"]]
                hits.append(any(matches))
                reciprocal_ranks.append(next((1 / r for r, match in enumerate(matches, 1) if match), 0))
                precisions.append(sum(matches) / 5)
                print(f"  {query}: {sum(matches)}/5 relevant")
            print(f"  Hit@5 {mean(hits):.3f} | MRR@5 {mean(reciprocal_ranks):.3f} | P@5 {mean(precisions):.3f}")


if __name__ == "__main__":
    main()
