# Upgrade and rollback

`agentflow-health` keeps its generated store under the resolved `--out` path,
which defaults to `.agentflow-health/` relative to the current working
directory. Confirmed definitions are user-authored state. Back them up before
upgrading:

```bash
cp -R .agentflow-health/workflows /path/to/backup/workflows
git pull --ff-only
make setup
```

## Validate before rescanning

Release 1 closes the source-definition schema. Comments, trailing commas,
unknown fields, invalid node objects, and references that violate the declared
contract now fail visibly instead of being printed and dropped.

```bash
for definition in .agentflow-health/workflows/*.json; do
  uv run agentflow-health validate-definition "$definition" || exit 1
done

uv run agentflow-health doctor --profile ~/.hermes/profiles/daily
uv run agentflow-health scan --profile ~/.hermes/profiles/daily
```

The Release 1 manifest changes are additive. A newly confirmed multi-process
definition can replace several generated `single-*` workflow IDs; this is a
topology regrouping, not deleted execution evidence. The dashboard reconciles a
missing old selection to the newest valid run and explains the fallback.

## Roll back

1. Stop the local server.
2. Check out the prior known-good repository revision.
3. Run `make setup` for that revision.
4. Restore the backed-up `workflows/` directory if you changed definitions.
5. Rescan into a new output directory when comparing versions; do not silently
   point an older binary at a store whose schema it cannot read.

```bash
git switch --detach <known-good-commit>
make setup
uv run agentflow-health scan \
  --profile ~/.hermes/profiles/daily \
  --out /tmp/agentflow-health-rollback
uv run agentflow-health serve --out /tmp/agentflow-health-rollback
```

Snapshot history is append-only local evidence. Rolling back code does not
require deleting profile state, global LinkedIn state, or historical snapshots.
Never migrate or delete those automatically as part of a debugger rollback.
