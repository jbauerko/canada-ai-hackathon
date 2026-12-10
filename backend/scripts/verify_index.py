"""Build the guideline index and verify retrieval quality.

Run: .venv/Scripts/python.exe scripts/verify_index.py [--rebuild]
--rebuild drops and re-indexes (use after adding corpus documents).
"""
import sys

sys.path.insert(0, ".")
if hasattr(sys.stdout, "reconfigure"):  # Windows console: allow UTF-8 chunk text
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from app.rag import ensure_index, retrieve  # noqa: E402


def main() -> int:
    rebuild = "--rebuild" in sys.argv
    n = ensure_index(force=rebuild)
    print(f"[index] collection size: {n} chunks")

    queries = [
        "What follow-up and therapy should a patient receive after a heart attack at discharge?",
        "How long should dual antiplatelet therapy continue after acute coronary syndrome?",
        "What are the CCS stages of myocardial infarction severity?",
        "What physical activity should a post-ACS patient start with?",
        "What is the recommended time from first medical contact to primary PCI in STEMI?",
        "When should fibrinolysis be used instead of primary PCI?",
        "What antithrombotic therapy is recommended during primary PCI?",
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
