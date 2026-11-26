"""Runs Task 1 + Task 2 (+ bonus) end to end.

Usage:
    docker run -p 6333:6333 qdrant/qdrant
    python demo.py [optional_path_to_a_real.pdf]
"""
import json
import sys
from pathlib import Path

from chunk_meta import build_chunks, describe_chunk, save_jsonl
import store

DATA = Path("data")
DATA.mkdir(exist_ok=True)


def make_sample_docs():
    """Synthetic markdown docs so the demo is reproducible without a PDF."""
    def doc(title, sections):
        out = [f"# {title}"]
        for name in sections:
            out.append(f"## {name}")
            for i in range(1, 7):
                out.append(
                    f"{name} rule {i}: employees must follow the {name.lower()} guideline number {i}. "
                    + "This paragraph describes the process, the approval steps, the documents "
                      "required and the expected timelines in detail. " * 3
                )
        return "\n\n".join(out)

    (DATA / "policy.md").write_text(
        doc("Company Policy", ["Leave Policy", "Travel Policy", "Security Policy", "Expense Policy"]) +
        "\n\n## Notice\n\nAnnual leave is 15 days per year for all full time employees.",
        encoding="utf-8")
    (DATA / "handbook.md").write_text(
        doc("Employee Handbook", ["Onboarding", "Benefits", "Conduct"]), encoding="utf-8")


def task1(pdf=None):
    print("=" * 60, "\nTASK 1 - metadata extraction\n" + "=" * 60)
    target = pdf or DATA / "policy.md"
    chunks = build_chunks(target)
    save_jsonl(chunks, "chunks.jsonl")
    print(f"{len(chunks)} chunks from {target} -> chunks.jsonl\n")
    for c in chunks[:3]:
        print(json.dumps({**c, "text": c["text"][:70] + "..."}, indent=2, ensure_ascii=False))
    print("\nCitations:")
    for c in chunks[:3]:
        print("  ", describe_chunk(c))


def task2():
    print("\n" + "=" * 60, "\nTASK 2 - stable ids & upserts\n" + "=" * 60)
    store.ensure_collection(recreate=True)
    store._save_manifest({})
    policy, handbook = DATA / "policy.md", DATA / "handbook.md"

    store.index_file(policy, force=True)
    store.index_file(handbook, force=True)
    run1 = store.count()

    store.index_file(policy, force=True)       # same content, same ids
    store.index_file(handbook, force=True)
    run2 = store.count()

    # change ONE paragraph (same word count so chunk boundaries do not shift)
    p = policy.read_text(encoding="utf-8")
    policy.write_text(p.replace("15 days", "20 days"), encoding="utf-8")
    r = store.index_file(policy, force=True)
    store.index_file(handbook, force=True)
    run3 = store.count()
    print(f"\nRun 1: {run1} points | Run 2 (no change): {run2} | "
          f"Run 3 (1 edit): {run3}, {r['replaced']} replaced")
    policy.write_text(p, encoding="utf-8")      # restore for repeat runs

    # delete one removed file by source filter
    store.delete_source("handbook.md")
    print(f"After deleting handbook.md by source filter: {store.count()} points "
          f"(policy.md chunks: {len(store.ids_for_source('policy.md'))})")

    # bonus: file-hash skip
    print("\nBonus - file hash skip:")
    store.index_file(policy, force=True)        # records the hash
    print(" ", store.index_file(policy))         # skipped


if __name__ == "__main__":
    make_sample_docs()
    task1(sys.argv[1] if len(sys.argv) > 1 else None)
    task2()
