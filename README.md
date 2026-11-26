# Week 6 - Day 3 (Second Half): Chunk metadata + stable IDs

## Run
```
pip install -r requirements.txt
docker run -p 6333:6333 qdrant/qdrant
python demo.py                 # uses generated sample docs
python demo.py path/to/policy.pdf   # Task 1 on a real PDF
```

## Why random IDs create duplicates on re-indexing
1. A random id (uuid4) is new on every run, so the DB cannot tell that a chunk was already stored.
2. Re-indexing the same file therefore inserts every chunk again as a brand new point.
3. Old points are never overwritten, so the collection doubles in size and search returns the same text repeatedly.
4. A stable id (uuid5 of source:page:chunk_index) is identical each run, so upsert overwrites the existing point instead.

Note: ids built from `source:page:chunk_index` are position based. If an edit shifts chunk
boundaries, later chunks get new content under the same id (they are detected through
`content_hash` and replaced). A SHA-256 of the content as the id avoids this.
