# incident-pager

Internal on-call alert ingestion, escalation queue, and operator CLI.

## CLI usage

```sh
python3 -m pager.cli list-incidents [--service SERVICE]
python3 -m pager.cli ack INCIDENT_ID --actor ENGINEER
```
