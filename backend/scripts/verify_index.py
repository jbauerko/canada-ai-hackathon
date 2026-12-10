"""Build the guideline index and verify retrieval quality.

Run: .venv/Scripts/python.exe scripts/verify_index.py
"""
import sys

sys.path.insert(0, ".")

from app.rag import ensure_index, retrieve  # noqa: E402


def main() -> int:
    n = ensure_index()
    print(f"[index] collection size: {n} chunks")

    queries = [
        "What follow-up and therapy should a patient receive after a heart attack at discharge?",
        "How long should dual antiplatelet therapy continue after acute coronary syndrome?",
        "What are the CCS stages of myocardial infarction severity?",
        "What physical activity should a post-ACS patient start with?",
    ]
    ok = True
    for q in queries:
        print(f"\nQ: {q}")
        results = retrieve(q)
        if not results:
            print("  !! no results")
            ok = False
            continue
        for r in results[:2]:
            print(f"  [{r['relevance']:.3f}] {r['source']} ({r['section']})")
            print(f"      {r['text'][:100]!r}")
    print("\nVERIFY OK" if ok else "\nVERIFY FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
