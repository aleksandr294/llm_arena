## Design
In `ExperimentRunner._claim`, after the atomic claim, load the experiment's organization. If missing or inactive, roll back (undoing the claim and attempt count) and skip with a log line. Results stay pending; reactivation lets a redelivery or retry run them. No migration.
