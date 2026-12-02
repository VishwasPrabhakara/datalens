from langchain_core.documents import Document

from retrieval import FULL_SCHEMA_MAX_TABLES, SchemaRetriever


def test_small_schema_returns_every_table_without_embeddings():
    docs = [
        Document(page_content=f"TABLE t{i}", metadata={"table_name": f"t{i}"})
        for i in range(FULL_SCHEMA_MAX_TABLES)
    ]
    retriever = SchemaRetriever(docs, api_key="unused")
    assert retriever.retrieve("anything") == docs
