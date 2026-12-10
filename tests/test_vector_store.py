from app.core.vector_store import QdrantUnavailable, VectorStore, point_id_for


def test_upsert_search_and_delete_by_document_hash():
    store = VectorStore([":memory:"])
    store.ensure_collection("unit_test_col", dim=4, shards=1, replication=1)
    store.upsert(
        "unit_test_col",
        [
            (point_id_for("unit_test_col", "hashA", 0), [1.0, 0.0, 0.0, 0.0],
             {"doc_hash": "hashA", "doc_id": "A", "text": "motor flood"}),
            (point_id_for("unit_test_col", "hashB", 0), [0.0, 1.0, 0.0, 0.0],
             {"doc_hash": "hashB", "doc_id": "B", "text": "home theft"}),
        ],
    )
    assert store.count("unit_test_col") == 2
    hits = store.search("unit_test_col", [1.0, 0.0, 0.0, 0.0], limit=1)
    assert hits[0]["payload"]["doc_id"] == "A"
    store.delete_document("unit_test_col", "hashA")
    assert store.count("unit_test_col") == 1


def test_point_ids_are_deterministic():
    assert point_id_for("c", "h", 3) == point_id_for("c", "h", 3)
    assert point_id_for("c", "h", 3) != point_id_for("c", "h", 4)


def test_unreachable_nodes_raise_clean_error():
    store = VectorStore(["http://127.0.0.1:1"], timeout_s=1)
    assert store.ping() is False
    try:
        store.search("x", [0.0], 1)
    except QdrantUnavailable:
        return
    raise AssertionError("expected QdrantUnavailable")
