# Demo — MongoDB replica-set failover

The three `mongod` nodes form replica set `rs0` (priority 2 on 27031, so it is normally primary).
All Mongo writes use retryable writes; ledger appends use `writeConcern: majority`, so an
acknowledged ledger block survives the loss of any one node.

## Automatic run

```bash
make demo-failover        # python demos/demo_failover.py
```

The script prints the member states, stops the current PRIMARY, waits for the election,
writes through the application (a GPS ping and a correction request that the ledger worker
ships), restarts the stopped node and shows it rejoin as SECONDARY.

## By hand (Docker)

```bash
docker exec coc-mongo1 mongosh --port 27031 -u root -p RootDemo2026 --quiet --eval 'rs.status().members.map(m => m.name + " " + m.stateStr)'
docker stop coc-mongo1                 # kill the primary
docker exec coc-mongo2 mongosh --port 27032 -u root -p RootDemo2026 --quiet --eval 'rs.status().members.map(m => m.name + " " + m.stateStr)'
# -> 27032 or 27033 is PRIMARY within ~10 s; the web app keeps working (open an item, run Verify)
docker start coc-mongo1                # it rejoins as SECONDARY, then takes PRIMARY back (priority 2)
```

## By hand (no-Docker fallback)

```bash
scripts/local_db.sh stop-node 27031
scripts/local_db.sh start-node
```

What to point out: no request fails during the election except at most one retried write; the
ledger is never forked because only a majority-acknowledged primary can append.
