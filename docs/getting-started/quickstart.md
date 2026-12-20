# Quickstart

Use `archive_distribution`, `assemble_onefile`, and `verify_onefile_trailer` to pack a staged directory and verify the resulting `VACPCK01` trailer:

```python
--8<-- "docs/examples/pack_and_verify.py"
```

Run the example directly from the repository root without needing Go installed:

```bash
uv run --no-sync python docs/examples/pack_and_verify.py
```
