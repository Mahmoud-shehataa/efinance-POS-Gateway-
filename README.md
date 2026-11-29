<<<<<<< HEAD
<p align="center">
  <img src="static/logo.png" alt="eFinance Logo" width="360">
</p>

# Point of Sale (POS) Client-Server Communication & Settlement Gateway

A robust, enterprise-grade, thread-safe POS transaction processing system. This project provides a stateful TCP socket server for handling financial settlements, POS terminal configurations, firmware updates, and liveness heartbeats, backed by persistent SQLite storage and an asynchronous Flask REST API and management dashboard.

---

## Table of Contents
1. [Project Overview](#project-overview)
2. [Architecture](#architecture)
3. [End-to-End System Flow](#end-to-end-system-flow)
4. [Engineering Challenges & Solutions](#engineering-challenges--solutions)
5. [Comprehensive Code Documentation](#comprehensive-code-documentation)
   - [server.py](#1-serverpy)
   - [client.py & clien.py](#2-clientpy--clienpy)
   - [app.py](#3-apppy)
   - [Socket.py](#4-socketpy)
   - [test_suite.py](#5-test_suitepy)
6. [Setup and Execution Guide](#setup-and-execution-guide)

---

## Project Overview

In electronic payment ecosystems (EMV / ISO 8583 standards), POS terminals require reliable, deterministic, and secure communication channels with central settlement hosts. This repository implements:
- **TCP Socket Server (`server.py`)**: A multi-threaded socket server with 4-byte big-endian length-prefixed framing, SQLite ACID persistence, exact decimal currency calculations, and idempotency guarantees.
- **POS Client (`client.py`)**: A thread-safe terminal client featuring atomic request-response correlation (`send_and_receive`), automated background heartbeats, and interactive payment testing.
- **Flask REST API & Management Dashboard (`app.py`)**: A web interface and JSON API enabling remote terminal connection management, transaction dispatching, and live receipt inspection.
- **Automated Test Suite (`tests/test_suite.py`)**: 23 automated unit and integration tests verifying framing, decimal precision, idempotency, DoS prevention, and end-to-end socket messaging.


## Architecture

The system decouples the front-facing HTTP management interface from the high-throughput, low-latency binary socket protocol used by physical/virtual POS terminals.

```mermaid
flowchart TD
    subgraph Clients["Clients & Terminals"]
        Browser["Web Browser (Dashboard)"]
        Curl["HTTP / REST API Clients"]
        Terminal["POS Terminal (client.py)"]
    end

    subgraph WebLayer["Management Layer (app.py)"]
        Flask["Flask REST API (:5000)"]
        ClientMgr["APIClientManager"]
        DashboardUI["HTML/JS Dashboard"]
    end

    subgraph CoreEngine["POS Settlement Host (server.py)"]
        Listener["TCP Socket Server (:8080)"]
        WorkerThreads["Client Connection Workers"]
        Framing["recv_exact & Length Framer"]
        Processor["MessageProcessor"]
    end

    subgraph Storage["Persistence & Integrity"]
        SQLite[("SQLite DB (pos_data.db)")]
        TableSettlements[("Table: settlements")]
        TableConfigs[("Table: configurations")]
        TableUpdates[("Table: updates")]
    end

    Browser -->|HTTP GET /dashboard| Flask
    Curl -->|JSON REST Requests| Flask
    Flask --> ClientMgr
    ClientMgr -->|TCP Socket Connection| Listener
    Terminal -->|TCP Socket Connection| Listener

    Listener --> WorkerThreads
    WorkerThreads --> Framing
    Framing --> Processor
    Processor --> SQLite
    SQLite --> TableSettlements
    SQLite --> TableConfigs
    SQLite --> TableUpdates
```

---

## End-to-End System Flow

### 1. Settlement Processing & Idempotency Flow
This diagram illustrates how financial transactions are sent, validated, deduplicated, and committed.

```mermaid
sequenceDiagram
    autonumber
    participant Terminal as POS Terminal (client.py)
    participant Server as Socket Server (server.py)
    participant Processor as MessageProcessor
    participant DB as SQLite (pos_data.db)

    Terminal->>Server: [4B Length Header] + JSON {type: "settlement", data: {transaction_id, amount}}
    Server->>Server: recv_exact(4) -> validate length <= MAX_MESSAGE_SIZE (10MB)
    Server->>Server: recv_exact(length) -> parse JSON
    Server->>Processor: process_settlement(client, data)
    Processor->>DB: Query settlements WHERE transaction_id = ?
    alt Transaction Already Exists (Duplicate / Replay)
        DB-->>Processor: Existing record found
        Processor-->>Server: status: "duplicate" (idempotency hit)
    else New Transaction
        Processor->>Processor: Decimal(amount), Fee = amount * 0.001, Net = amount - Fee
        Processor->>Processor: Generate UUID Confirmation ID
        Processor->>DB: INSERT INTO settlements (...)
        DB-->>Processor: Commit OK
        Processor-->>Server: status: "success", confirmation_number, net_amount
    end
    Server->>Terminal: [4B Length Header] + Response JSON
```

### 2. Thread-Safe Heartbeat & Request Synchronization
How atomic `send_and_receive` prevents stream interleaving between background heartbeats and settlement operations.

```mermaid
sequenceDiagram
    autonumber
    participant HB as Background Heartbeat Thread
    participant Main as Terminal Main Thread
    participant Lock as client.lock (Mutex)
    participant Socket as TCP Socket Stream
    participant Server as Settlement Server

    Note over HB, Main: Both threads want to access the same TCP socket
    Main->>Lock: Acquire Lock
    Main->>Socket: sendall(Settlement Request)
    Note over HB: Heartbeat timer fires, attempts to acquire Lock -> BLOCKS
    Main->>Socket: recv_exact(Response)
    Main->>Lock: Release Lock
    Note over Main: Settlement response consumed cleanly

    HB->>Lock: Acquire Lock (Unblocked)
    HB->>Socket: sendall(Heartbeat Request)
    HB->>Socket: recv_exact(Heartbeat Response)
    HB->>Lock: Release Lock
    Note over HB: Heartbeat response consumed; buffer is clean
```

---

## Engineering Challenges & Solutions

### 1. Floating-Point Inaccuracy in Financial Calculations
- **Problem:** Python's standard `float` uses IEEE 754 binary representation. For transactions such as `$19.99`, a `0.1%` fee resulted in `0.019989999999999997` instead of `$0.02`, and a net amount of `19.97000999999999848`. In payment reconciliation, fractions of cents cause balance mismatches.
- **Solution:** Re-engineered all monetary values using Python's `decimal.Decimal` module with strict `ROUND_HALF_UP` quantizing. Negative and zero amounts are rejected before processing.

### 2. Duplicate Transactions & Replay Attacks
- **Problem:** If a terminal re-transmits a payload due to network jitter, the original system created a duplicate settlement record and double-counted fees.
- **Solution:** Added a primary key constraint on `transaction_id` in SQLite and implemented an idempotency verification check in `MessageProcessor.process_settlement()`. If an existing transaction is received, the server returns the original confirmation and receipt with a `"duplicate"` status without double-charging.

### 3. TCP Stream Fragmentation & Partial Reads
- **Problem:** TCP is an unstructured byte stream. Calling `sock.recv(4)` under packet fragmentation is not guaranteed to return 4 bytes; receiving 1 to 3 bytes corrupts the length integer calculation. Similarly, `sock.send()` may transmit only partial bytes.
- **Solution:** Created the `recv_exact(sock, num_bytes)` utility, which continuously polls the socket until the exact required number of bytes are assembled. Replaced `sock.send()` with `sock.sendall()`.

### 4. Remote Denial of Service (DoS) via Unbounded Buffer Allocation
- **Problem:** An attacker sending a malicious 4-byte header `\x7F\xFF\xFF\xFF` (2GB) would force `sock.recv()` to attempt allocating 2 gigabytes of heap memory per connection, causing out-of-memory crashes.
- **Solution:** Enforced `MAX_MESSAGE_SIZE = 10 * 1024 * 1024` (10 MB). Any header specifying a length outside `(0, MAX_MESSAGE_SIZE]` is rejected and the socket is dropped immediately.

### 5. Multi-Thread Socket Stream Corruptions
- **Problem:** The terminal client runs a background heartbeat thread while the main thread sends settlements. Without synchronization, both threads executed `socket.send()` concurrently, interleaving payload bytes. Furthermore, unread heartbeat responses accumulated in the OS buffer, desynchronizing request-response pairs.
- **Solution:** Added a `threading.Lock` across all socket I/O in `ServerClient` and implemented `send_and_receive()` to guarantee atomic request transmission and response consumption under the lock.

### 6. Volatile Memory & Data Loss on Restart
- **Problem:** Settlements and terminal configurations were previously stored in in-memory Python lists and dicts (`self.settlement_history = []`). A host restart erased all financial history.
- **Solution:** Created `DatabaseManager` using SQLite with WAL mode, parameterized queries, and ACID transaction commits.

### 7. Security Hardening on Web API
- **Problem:** Flask was set to `debug=True` on `0.0.0.0`, exposing the interactive Werkzeug console to the local network (Remote Code Execution risk).
- **Solution:** Disabled debug mode by default, bound the server to `127.0.0.1` by default, configured environment variable overrides (`FLASK_DEBUG`, `FLASK_HOST`, `FLASK_PORT`), and restricted CORS.

---

## Setup and Execution Guide

### Prerequisites
- Python 3.10+ installed.
- Required dependencies installed in virtual environment (`flask`, `flask-cors`, `requests`, `sockets`).

### 1. Run the Automated Test Suite
Verify that all system components, framing, financial calculations, and database interactions are operational:

```powershell
.\env\Scripts\python.exe test_suite.py
```

Expected output:
```text
Ran 23 tests in 1.367s

OK
```

### 2. Start the POS Backend Server
Starts the TCP server on port 8080:

```powershell
.\env\Scripts\python.exe server.py
```
*When prompted, press Enter to accept defaults (`localhost`, port `8080`).*

### 3. Start the Web Management API & Dashboard
Starts the Flask server on `http://127.0.0.1:5000`:

```powershell
.\env\Scripts\python.exe app.py
```

- **Interactive Dashboard:** [http://127.0.0.1:5000/dashboard](http://127.0.0.1:5000/dashboard)
- **API Documentation:** [http://127.0.0.1:5000/](http://127.0.0.1:5000/)
- **System Status API:** [http://127.0.0.1:5000/api/status](http://127.0.0.1:5000/api/status)

### 4. Run the Interactive Terminal Client (Optional)
Simulates a physical terminal sending transactions:

```powershell
.\env\Scripts\python.exe client.py
```
*Select option `1` to send a settlement, `2` for configuration, `3` for update, or `4` for heartbeat.*
=======
# efinance-POS-Gateway-
A robust, enterprise-grade, thread-safe POS transaction processing system.
>>>>>>> a71f505e481080087f2c8af0ef2d23d7c52fbe95
