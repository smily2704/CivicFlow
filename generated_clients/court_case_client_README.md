# Generated client: `court_case_client.py`

* Workflow session: `smoke`
* Generated: 2026-12-07T12:27:43
* Operations: 6

## Run

```powershell
python court_case_client.py --base-url http://127.0.0.1:8000
```

The process exits with code `0` only when every step succeeded.

## Execution order

1. `POST /demo-api/session`
2. `GET /demo-api/cases/search`
3. `GET /demo-api/cases/{case_id}`
4. `GET /demo-api/cases/{case_id}/history`
5. `GET /demo-api/cases/{case_id}/orders/latest`
6. `POST /demo-api/cases/{case_id}/notes`

## Evidence-backed parameter bindings

| Operation | Parameter | Source operation | Source JSON path | Confidence | Evidence traces |
|---|---|---|---|---|---|
| `GET /demo-api/cases/search` | `query:sid` | `POST /demo-api/session` | `$.session_id` | OBSERVED | tr_fc41de216815, tr_a1abaaf07d0d |
| `GET /demo-api/cases/{case_id}` | `path:case_id` | `GET /demo-api/cases/search` | `$.results[0].case_id` | OBSERVED | tr_a1abaaf07d0d, tr_3d8ecf34d817 |
| `GET /demo-api/cases/{case_id}` | `query:sid` | `POST /demo-api/session` | `$.session_id` | OBSERVED | tr_fc41de216815, tr_3d8ecf34d817 |
| `GET /demo-api/cases/{case_id}/history` | `path:case_id` | `GET /demo-api/cases/{case_id}` | `$.case_id` | OBSERVED | tr_3d8ecf34d817, tr_a1abaaf07d0d, tr_d34ca6292e77 |
| `GET /demo-api/cases/{case_id}/history` | `query:sid` | `POST /demo-api/session` | `$.session_id` | OBSERVED | tr_fc41de216815, tr_d34ca6292e77 |
| `GET /demo-api/cases/{case_id}/orders/latest` | `path:case_id` | `GET /demo-api/cases/{case_id}/history` | `$.case_id` | OBSERVED | tr_d34ca6292e77, tr_3d8ecf34d817, tr_a1abaaf07d0d, tr_2e13cfd14851 |
| `GET /demo-api/cases/{case_id}/orders/latest` | `query:sid` | `POST /demo-api/session` | `$.session_id` | OBSERVED | tr_fc41de216815, tr_2e13cfd14851 |
| `POST /demo-api/cases/{case_id}/notes` | `body:$.case_id` | `GET /demo-api/cases/{case_id}/orders/latest` | `$.case_id` | OBSERVED | tr_2e13cfd14851, tr_d34ca6292e77, tr_3d8ecf34d817, tr_a1abaaf07d0d |
| `POST /demo-api/cases/{case_id}/notes` | `body:$.order_id` | `GET /demo-api/cases/{case_id}/orders/latest` | `$.order_id` | OBSERVED | tr_2e13cfd14851, tr_4715e1da630b |
| `POST /demo-api/cases/{case_id}/notes` | `path:case_id` | `GET /demo-api/cases/{case_id}/orders/latest` | `$.case_id` | OBSERVED | tr_2e13cfd14851, tr_d34ca6292e77, tr_3d8ecf34d817, tr_a1abaaf07d0d |
| `POST /demo-api/cases/{case_id}/notes` | `query:sid` | `POST /demo-api/session` | `$.session_id` | OBSERVED | tr_fc41de216815, tr_4715e1da630b |

## Notes

- Timeouts, HTTP error handling and JSON extraction failures are built in.
- `EXPECTED_KEYS` records the response shape observed at capture time;
  mismatches are reported as `schema_ok: false` during replay (schema drift signal).
- This client was generated from observed traffic only; review before production use.
