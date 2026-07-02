"""Toy retriever for scanner tests."""

import chromadb
from sentence_transformers import SentenceTransformer

CHUNK_SIZE = 512


def build_index(docs):
    client = chromadb.Client()
    collection = client.create_collection("docs")
    model = SentenceTransformer("all-MiniLM-L6-v2")
    for i, doc in enumerate(docs):
        chunks = [doc[j : j + CHUNK_SIZE] for j in range(0, len(doc), CHUNK_SIZE)]
        for k, chunk in enumerate(chunks):
            embedding = model.encode(chunk).tolist()
            collection.add(ids=[f"{i}-{k}"], embeddings=[embedding], documents=[chunk])
    return collection


def retrieve(collection, query, k=4):
    results = collection.query(query_texts=[query], n_results=k)
    return results["documents"][0]
