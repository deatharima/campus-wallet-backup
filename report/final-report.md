# Campus Wallet, Receipt Backup and Recovery: Final Report

**Student:** Assylzhan, S23068328
**Course:** CSS4004
**RUN_ID:** CWFB-ASSYLZHAN-RUN01
**Repository:** https://github.com/deatharima/campus-wallet-backup
**Release tag:** `final-release` | **Tested commit:** `b3fc978` (tag `release-candidate`)

## 1. Problem and goal

Campus Wallet moves simulated student credits between accounts. Money must never be lost, created or sent twice, even when a client repeats a request, a worker crashes or a database node stops. Every transfer also needs a receipt that can be restored if the original file is lost.

The endterm delivered file upload, verified backup and restore. The final adds an atomic wallet, a double-entry ledger, idempotent transfers, receipts, a three-node YugabyteDB cluster, two backup workers and failure experiments. The endterm part still works inside the new system (section 6).

## 2. Architecture

```text
Client -> FastAPI -> YugabyteDB (yb1, yb2, yb3; replication factor 3)
             |         accounts, transfers, ledger_entries, files, backup_jobs
             |                         ^
             v                         | claim jobs, save status
           MinIO  <------------ backup-worker-1, backup-worker-2
           originals/  backups/  restored/
```

| Component | Role |
|---|---|
| FastAPI | Checks requests and runs the transfer transaction |
| YugabyteDB 2026.1.3.2 | Stores money, ledger, file catalogue and job queue. Each tablet has three copies |
| MinIO | Stores original, backup and restored files |
| Two workers | Create receipts, copy files and verify SHA-256 |
| Docker Compose | Starts everything on one laptop, with named volumes for data |

API, database and MinIO ports are published only on `127.0.0.1`. Secrets are kept in `.env`, which is not in Git.

## 3. Design decisions

### 3.1 Atomic transfer and double-entry ledger

One database transaction does all of this: lock both accounts, check the balance, update two balances, insert the transfer, insert one DEBIT and one CREDIT, and insert a pending receipt record. If any step fails, everything is rolled back. Accounts are always locked in the same order, so two opposite transfers do not block each other forever.

Result: a transfer of 25.00 changed Alice from 1000.00 to 975.00 and Bob from 100.00 to 125.00, with exactly two ledger entries (`b2-transfer.txt`).

### 3.2 Idempotency

The client sends an `Idempotency-Key`. The database has a unique constraint on `(run_id, idempotency_key)`. Repeating a key returns the saved transfer with HTTP 200. A new transfer returns 201. Using the same key with another amount or account returns 422.

The key is checked twice: before locking the accounts and again after. While a request waits for the lock, a parallel request with the same key may finish. Without the second check, the waiting request could see an empty balance and return an error instead of the finished transfer.

### 3.3 Concurrency and retries

`SELECT ... FOR UPDATE` locks the account rows, so a second transfer waits and then reads the new balance. The cluster runs with Read Committed isolation enabled. If the database reports a conflict or a lost connection, the API tries the whole transaction up to five times. This is safe because of the idempotency key. If it still fails, the client gets HTTP 503 and can repeat the same key.

### 3.4 Receipts and the consistency boundary

The worker builds the receipt JSON from the committed transfer. The object key and content are always the same for the same transfer, so a repeated attempt after a crash writes the same file and never creates a second payment.

YugabyteDB and MinIO do **not** share one transaction. The transfer is committed first and the file appears later. The status shows this: `RECEIPT_PENDING`, then `RECEIPT_READY`, and the file becomes `BACKED_UP` after verification.

### 3.5 Worker lease

A worker takes a job for 15 seconds (a lease). If it crashes, the lease ends and another worker takes the job. A worker can finish a job only if `worker_id` is still its own, so a late worker cannot overwrite a newer result. The worker refuses to start if its test delay is not shorter than the lease, because then two workers would take the job from each other forever.

## 4. Problems found and fixed

| Problem | Cause | Fix |
|---|---|---|
| One reference test failed | A repeated key returned 201, the test expected 200 | Return 200 for a repeated key |
| Parallel requests with one key could return "Insufficient balance" | The key was checked only before the lock | Second check after the lock and a new test |
| `yb2` and `yb3` restarted again and again with `Permission denied` | Docker created the new volumes as root, but the database runs as a normal user (uid 10001) | One-shot `yb-volumes` service gives the folders to the right user |
| One integration test failed after the failure experiments | Backup jobs were waiting in a long queue | Cause confirmed with SQL, test repeated on an empty queue (section 6) |

The first two problems were found in a code review and checked in a separate test environment before the fix.

## 5. Raft experiments

YugabyteDB splits tables into tablets. Each tablet has three copies and its **own** Raft leader, so there is no single leader for the whole database. A write needs a majority: two of three copies. `yb-admin` showed three masters in the ALIVE state and replication factor 3 (`b1-cluster.txt`).

![YugabyteDB UI with three running nodes and replication factor 3](figures/cluster-3-nodes.png)

*Figure 1. YugabyteDB UI before the experiments: three running nodes, replication factor 3, no under-replicated tablets.*

The script `db_failure_demo.py` sent transfers of 0.10 from four clients, stopped the nodes, started them again and checked the money.

| Measurement | One node down (`yb2`) | Two nodes down (`yb2`, `yb3`) |
|---|---|---|
| Requests: total / success / failed | 239 / 239 / 0 | 269 / 85 / 184 |
| While nodes were down | 126 success, 0 failed | 0 success, 136 failed |
| Median latency before the failure | 1780 ms | 921 ms |
| Longest time without a success | 7.1 s | 156.1 s |
| First success after the start command | not measured | 39.1 s |
| Money check | PASSED | PASSED |

**Tablet leaders during the one-node test:**

| Table | Before | `yb2` down | After recovery |
|---|---|---|---|
| accounts | yb1 | yb1 | yb1 |
| transfers | yb2 | yb1 | yb2 |
| ledger_entries | yb2 | yb3 | yb3 |
| files | yb1 | yb1 | yb1 |

**One node down.** The two leaders on `yb2` moved to other nodes. No request failed, but some waited up to 9.2 s while the node was stopping.

**Two nodes down.** One copy of three is not a majority, so no transfer was accepted. The API returned 503 and did not report a false success.

**Unknown results.** After recovery, the script repeated all 184 failed requests with the same keys. 182 were posted for the first time, and 2 had already been committed before: the database saved them, but the answer was lost. So 503 means "not confirmed", not "not done". The idempotency key made the repeat safe, and the balances matched exactly.

## 6. Other tests

| Test | Result | Evidence |
|---|---|---|
| Same key repeated | HTTP 200, same transfer, two ledger entries, balances unchanged | `b3-idempotency.txt` |
| Two transfers of 80 from a balance of 100 | One 201, one 409. Final balance 20.00 | `b3-race.txt` |
| Receipt and its backup | Same SHA-256 (`ca8c4314...`) | `b4-receipt.txt` |
| Original deleted and restored | Hashes match, `cmp` confirms identical files | `b4-restore.txt` |
| Worker killed during a job | Lease ended at 17:32:16 UTC, `worker-2` took the job about one second later and finished at 17:32:27. Attempts: 2 | `b5-worker-kill.txt` |
| Worker frozen, then resumed | Other worker finished the job. Late worker: `completion ignored` | `b5-worker-pause.txt` |
| Ledger reconciliation | 0 broken transfers. Opening balances calculated from the ledger are 1000.00 and 100.00 | `b7-reconciliation.txt` |
| Integration suite | 9 passed in 17.80 s | `b7-tests.txt` |

**Failed run.** The first run of the suite after the experiments gave 8 passed and 1 failed. The receipt was created after 1 second, but its backup was verified after 61 seconds, and the test waits 45. The workers were still processing backups from the failure experiment. All 700 jobs were later VERIFIED, and the suite passed on an empty queue without code changes.

## 7. Load test

50 transfers of 1.00 per level, all from one sender to one receiver.

| Clients | Requests/s | Median | p95 | Errors |
|---|---|---|---|---|
| 1 | 1.17 | 768 ms | 1241 ms | 0 |
| 5 | 2.74 | 1506 ms | 3499 ms | 0 |
| 10 | 2.87 | 2987 ms | 6608 ms | 0 |

From 5 to 10 clients the speed almost did not grow, but latency doubled. All transfers lock the same two accounts, so they run one after another and extra clients only wait longer. After the test the sender had exactly 150.00 less.

**Environment:** Windows 11, AMD Ryzen 5 3500U with Radeon Vega Mobile Gfx, 5.9 GB RAM. WSL2 Ubuntu 24.04.4 with 3.8 GB RAM and 8 logical CPUs. Docker 29.3.0, Compose v2.39.4, Python 3.12.16. This is less memory than the recommended 8 GB, so the numbers describe this laptop and not the limits of YugabyteDB.

## 8. Local deployment

The system was deployed from a clean clone of the GitHub repository at tag `release-candidate`, not from the working folder. One command starts everything: `docker compose --profile cluster up -d --build`. The real `.env` was copied by hand because it is not in Git. The named volumes from the earlier runs were reused.

The smoke test on this deployment passed: seven services running, `/health` returned `ok` and the RUN_ID, a new transfer returned 201, its receipt reached `BACKED_UP`, and a deleted file was restored with identical bytes.

Then all containers and the network were removed with `docker compose down` and created again. The data stayed the same:

| | Before redeploy | After redeploy |
|---|---|---|
| Accounts / transfers | 53 / 693 | 53 / 693 |
| Ledger entries / files | 1386 / 709 | 1386 / 709 |
| Sender / receiver balance | 749.20 / 350.80 | 749.20 / 350.80 |
| Total balance | 8900.00 | 8900.00 |

The data survives because it is stored in four named volumes: `yb1-data`, `yb2-data`, `yb3-data` and `minio-data`. A volume is not a backup: `docker compose down -v` or loss of the laptop would delete it. Evidence: `b8-deployment.txt`, `b8-logs.txt`.

The tag `final-release` adds only documents and evidence to the tested commit. Application code, Compose file, tests and scripts are the same.

## 9. Limitations

- All three database nodes run on one laptop. The system survives a container failure, but not the loss of the laptop.
- Docker volumes and the MinIO backups are on the same disk. This is not an off-site backup.
- The database and MinIO are not updated in one transaction, so a receipt can be late.
- The job queue is processed in order. After the two-node experiment, backups were up to about 10.5 minutes late. Both workers may also choose the same job. `FOR UPDATE SKIP LOCKED` could improve this.
- The database has no password protection or encryption. It is reachable only from the laptop.
- Read requests do not require a token.
- Downloading a deleted original returns 500. A 404 would be clearer.
- The load test uses one pair of accounts and 50 requests per level.

## 10. Contribution and AI assistance

This is an individual project. I prepared the endterm system and then extended the same project for the final. I set up the environment on my laptop, ran the three-node cluster with limited memory, and carried out every experiment: concurrent transfers, worker crashes, database node failures, load tests and a clean redeploy. I collected the logs, found where the system failed, applied and tested the fixes, and recorded the results, including one failed test run.

**AI assistance.** Claude (Anthropic) was used to review the code, write the fixes in section 4, write additional tests and the two experiment scripts, and help write this report. I applied the changes, ran every command and experiment on my own laptop, and checked the results.

## 11. Conclusion

The wallet kept correct balances in every experiment, including the loss of one and two database nodes. The project shows three things about distributed systems.

- **The majority decides.** With replication factor 3, the system worked without one node. Without two nodes it refused to write instead of reporting a false success.
- **Retries must be safe.** Two requests returned an error although the transfer was already saved. The idempotency key made it safe to repeat them without a second charge.
- **A crash should delay work, not lose it.** When a worker stopped, its lease ended and another worker finished the backup.

The main next steps are to run the nodes on separate machines and to let the workers process the queue in parallel.

## References

1. Campus Wallet, Receipt Backup and Recovery: Full Lab Tutorial, CSS4004 (reference code and instructions).
2. YugabyteDB Docker quick start: https://docs.yugabyte.com/stable/quick-start/docker/
3. YugabyteDB, Read Committed isolation level: https://docs.yugabyte.com/latest/architecture/transactions/read-committed
4. MinIO documentation: https://docs.min.io/

## Appendix A. Run manifest

Copy of `evidence/run_manifest.txt`.

```text
Student name / student ID: Assylzhan / S23068328
RUN_ID: CWFB-ASSYLZHAN-RUN01
Git repository: https://github.com/deatharima/campus-wallet-backup
Final commit hash (tested and deployed code): b3fc97819f7bde0c165a33f98add957d67b0730c
Note: final-release adds only documents and evidence to this commit
Endterm tag: endterm (also endterm-pre-defense)
Tags: release-candidate (tested commit), final-release (submission)

Host machine: Windows 11, AMD Ryzen 5 3500U with Radeon Vega Mobile Gfx, 5.9 GB RAM
Linux environment: WSL2 Ubuntu 24.04.4, 3.8 GB RAM, 8 logical CPUs
Docker / Docker Compose version: 29.3.0 / v2.39.4-desktop.1
Python (container): 3.12.16
YugabyteDB: 2026.1.3.2-b1, 3 nodes, replication factor 3
MinIO endpoint: http://localhost:9000
S3 bucket name: campus-wallet-student-files

Test start time: 2026-12-20 22:11 (UTC+05:00)
Test end time: 2026-12-20 23:06 (UTC+05:00)

Integration test result: 9 passed in 17.80 s (first run: 8 passed, 1 failed because of a backup backlog)
Worker-recovery test result: PASSED, killed worker's job finished by the other worker, attempts=2
DB-node failure test result: one node down 239/239 success; two nodes down 0 success while down; money check PASSED in both
Load-test result summary (50 requests each): 1 client 1.17 req/s, 5 clients 2.74 req/s, 10 clients 2.87 req/s, 0 errors

Known limitations: single host, less RAM than recommended, no shared transaction between database and MinIO, backup queue can fall behind

Local deployment record:
Docker Compose project name: campus-wallet-backup
Deployment source: clean clone at tag release-candidate
Deployment smoke-test results (health, transfer, restore): PASSED, 7 services running, HTTP 201, receipt BACKED_UP, restore identical (2026-12-20 23:19, UTC+05:00)
Redeploy result (data survived the restart): PASSED, 53 accounts, 693 transfers, 1386 ledger entries, 709 files, total 8900.00 before and after
```
