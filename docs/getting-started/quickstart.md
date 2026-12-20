# Quickstart

Use `PackConfig`, `Packer`, and `verify_onefile_trailer` to pack a staged directory into a `.tar.gz` archive and single-file executable, then verify the `VACPCK01` trailer:

```python
--8<-- "docs/examples/pack_and_verify.py"
```

Run the example directly from the repository root using a minimal launcher fixture:

```bash
uv run --no-sync python docs/examples/pack_and_verify.py
```

Expected output:

```text
Verified demo (<sha256>...) -> app=demo
```
