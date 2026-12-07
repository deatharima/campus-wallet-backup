# Campus Wallet — File Backup and Recovery
## Endterm Pre-Defense Report

**Student:** Assylzhan 
**Student ID:** S23068382 
**Course:** CSS4004 — Distributed Systems
**RUN_ID:** CWFB-ASSYLZHAN-RUN01  
**Git repository:** https://github.com/deatharima/campus-wallet-backup
**Endterm tag:** endterm

### 1. Problem and Objective

The purpose of this project is to implement a reliable file backup and recovery subsystem for the Campus Wallet application.

The system stores original files in MinIO, maintains a file catalogue in YugabyteDB, calculates SHA-256 checksums, and creates verified backups using a background worker.

The main objective is to demonstrate that an original file can be lost and successfully restored from its verified backup without changing its contents.

### 2. System Architecture

The application consists of four main components:

- **FastAPI:** Provides endpoints for file uploads, catalogue inspection, downloads and restoration.
- **YugabyteDB:** Stores file metadata, checksums, object keys and backup job statuses.
- **MinIO:** Stores original files, backup copies and restored files.
- **Backup Worker:** Processes pending backup jobs and verifies file integrity using SHA-256.

The entire environment runs locally using Docker Compose.

### 3. Backup Workflow

The workflow consists of the following steps:

1. A user uploads a file through the FastAPI endpoint.
2. The original file is stored in MinIO under the originals/ prefix.
3. The application calculates its SHA-256 checksum and stores metadata in YugabyteDB.
4. A backup job is created with PENDING status.
5. The background worker claims the job and changes its status to RUNNING.
6. The worker copies the original into the backups/ prefix.
7. The worker downloads the backup and compares its SHA-256 checksum with the catalogue.
8. If verification succeeds, the job becomes VERIFIED and the file becomes BACKED_UP.

### 4. Loss Simulation and Recovery

To demonstrate recovery, the original object was deliberately deleted from MinIO using the provided simulate_loss.py script.

The verified backup remained available.

The restore endpoint copied the backup into the restored/ prefix, downloaded the restored object and verified its SHA-256 checksum against the original catalogue entry.

The restored file was compared with the original local test file using SHA-256 and the cmp command.

**Actual result:** The original file was successfully restored from the verified backup. The original and restored files had identical SHA-256 checksums:

- Original: `7d022a0255fba330545e94292c160ff51518df0865b1a3f8d301fd2533a40d1d`
- Restored: `7d022a0255fba330545e94292c160ff51518df0865b1a3f8d301fd2533a40d1d`

The `cmp` command confirmed that both files were identical.

**Result: RESTORE TEST PASSED.**

### 5. Test Results

| Test | Actual result |
|---|---|
| Docker Compose startup | PASS |
| MinIO connectivity | PASS |
| File upload API | PASS |
| File catalogue | PASS |
| Backup verification | PASS |
| Original loss simulation | PASS |
| File restoration | PASS |
| SHA-256 comparison | PASS |
| Integration test | PASS - 1 passed |

**Integration test result:**

Command:
`docker compose exec api pytest -q tests/test_integration.py::test_upload_backup_loss_and_restore`

Output:
`1 passed, 2 warnings in 5.29s`

The integration test completed successfully. Two deprecation warnings were reported by the Botocore library. They did not cause the test to fail.

### 6. Known Limitations

- The endterm implementation uses one YugabyteDB node and one backup worker.
- The system runs on a single local machine and does not provide host-level high availability.
- The database catalogue and MinIO object storage do not share one atomic transaction.
- The reference implementation limits uploaded files to 5 MiB.
- Recovery depends on the availability and integrity of the verified backup.

### 7. Conclusion

The project demonstrates the complete file backup and recovery workflow. Original files are stored in MinIO, metadata and checksums are maintained in YugabyteDB, and backup workers verify stored copies.

The successful recovery experiment demonstrates that a deleted original can be restored from a verified backup with identical file contents.

### 8. AI Assistance Disclosure

AI assistance was used to help understand the assignment, plan implementation steps and troubleshoot. All commands, tests and results were executed and verified by the student!!!! :ъ