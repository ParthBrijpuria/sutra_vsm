# schemas/

JSON Schemas shared by both engines and by our Pydantic models. A role or task that wants structured output passes one of these as `RunSpec.json_schema`. Claude gets it via `--json-schema`; Codex (0b) will get it via `--output-schema <file>`.

- `summary.schema.json`: a minimal `{summary, files_changed}` report, used by the live schema test.
