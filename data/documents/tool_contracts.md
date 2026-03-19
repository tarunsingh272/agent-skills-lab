# Tool Contracts

Available tools:

- `list_documents()`: list the local benchmark corpus.
- `search_documents(query, top_k=5)`: search local documents and return ranked hits with snippets.
- `read_document(path)`: read a specific local document from the corpus.
- `calculator(expression)`: evaluate arithmetic expressions safely.

Expected behavior:

- Search before reading when the task mentions a topic but not a file path.
- Use `calculator` for numeric deltas, percentages, or cost normalization.
- Cite file paths you actually used.
- Do not guess numeric values when a tool can verify them.

