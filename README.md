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

## Comprehensive Code Documentation

### 1. `server.py`

#### Module Overview & Configuration
- **Lines 1–19:** Shebang, module docstring, and standard library imports (`socket`, `threading`, `json`, `sqlite3`, `uuid`, `Decimal`, `datetime`).
- **Line 21:** `MAX_MESSAGE_SIZE = 10 * 1024 * 1024`: Defines a 10MB ceiling on incoming frames to block memory-exhaustion attacks.
- **Lines 24–33:** Configures `logging` with timestamps, thread names, log levels, and dual outputs (file `server.log` and stdout).

#### Function `recv_exact(sock, num_bytes)`
- **Lines 36–52:** Takes a socket and an integer byte count. Initializes a `bytearray()`. Loops until `len(buf) == num_bytes`. In each iteration, reads `sock.recv(num_bytes - len(buf))`. Handles non-blocking/timeout exceptions gracefully. Returns `bytes(buf)` on success or `None` if the socket closes prematurely.

#### Enum `MessageType`
- **Lines 55–62:** Enumerates valid protocol verbs: `SETTLEMENT`, `CONFIGURATION`, `UPDATE`, `HEARTBEAT`, `ERROR`, `ACK`.

#### Class `DatabaseManager`
- **Lines 65–70:** `__init__(self, db_path="pos_data.db")`: Sets the SQLite path, initializes a threading mutex (`self.lock`), and calls `_init_db()`.
- **Lines 72–114:** `_init_db(self)`: Opens a SQLite connection under lock and creates three persistent tables if they do not exist:
  - `settlements`: Stores `transaction_id` (PRIMARY KEY), `client_id`, `amount`, `currency`, `processing_fee`, `net_amount`, `confirmation_number`, `status`, and `processed_at`.
  - `configurations`: Stores `client_id` (PRIMARY KEY), `parameters` (JSON), `client_address`, and `updated_at`.
  - `updates`: Stores auto-incrementing ID, `update_id`, `client_id`, `update_type`, `payload` (JSON), and `received_at`.
- **Lines 116–125:** `get_settlement(self, transaction_id)`: Queries `settlements` by primary key to support idempotency checks. Returns a dictionary or `None`.
- **Lines 127–152:** `insert_settlement(self, record)`: Inserts a new settlement record. Catches `sqlite3.IntegrityError` if a duplicate primary key is inserted.
- **Lines 154–166:** `save_configuration(self, client_id, parameters, address)`: Uses SQLite `ON CONFLICT(client_id) DO UPDATE` to upsert terminal configuration.
- **Lines 168–176:** `insert_update(self, update_id, client_id, update_type, payload)`: Appends an update telemetry record.
- **Lines 178–202:** `get_statistics(self)`: Computes summary counts and retrieves the 10 most recent settlements and updates for telemetry dashboards.

#### Class `ClientConnection`
- **Lines 205–215:** Encapsulates a connected terminal: socket object, IP/port tuple, client ID string, connection timestamp, last heartbeat timestamp, active config dictionary, message counter, and a connection-level mutex lock.
- **Lines 217–220:** `update_heartbeat()`: Updates `self.last_heartbeat = datetime.now()` under lock.
- **Lines 222–226:** `is_alive(timeout_seconds=120)`: Returns `True` if `(now - last_heartbeat) < timeout_seconds`, else `False`.
- **Lines 228–239:** `get_info()`: Serializes connection metadata to a dictionary.

#### Class `MessageProcessor`
- **Lines 242–246:** `__init__(db_manager)`: Injects the `DatabaseManager` and sets up processor locking.
- **Lines 248–315:** `process_settlement(client, data)`:
  - Validates `transaction_id` and presence of `amount`.
  - Parses `amount` via `Decimal(str(raw_amount))`. Rejects non-numeric formats and amounts `<= 0`.
  - Queries `db.get_settlement(transaction_id)`. If present, returns a `"duplicate"` status response containing the original confirmation number (idempotency hit).
  - Calculates `processing_fee = (amount * Decimal("0.001")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)`.
  - Computes `net_amount = amount - processing_fee`.
  - Generates a UUID confirmation ID: `CONF_{uuid.uuid4().hex[:12].upper()}`.
  - Commits the record to SQLite and returns a JSON response with status `"success"`.
- **Lines 317–342:** `process_configuration(client, data)`: Updates in-memory client parameters, updates the SQLite `configurations` table, and returns the active server parameters.
- **Lines 344–363:** `process_update(client, data)`: Extracts payload, generates a unique `update_id`, inserts it into SQLite, and returns success.
- **Lines 365–372:** `process_heartbeat(client, data)`: Refreshes client heartbeat and returns server time and terminal uptime.
- **Lines 374–376:** `get_statistics()`: Proxies calls to `db.get_statistics()`.

#### Class `Server`
- **Lines 379–398:** `__init__(host, port, db_path)`: Configures bind address, initializes `DatabaseManager`, creates `MessageProcessor`, and maps `MessageType` enums to processor methods.
- **Lines 400–445:** `start()`:
  - Creates `AF_INET` / `SOCK_STREAM` socket with `SO_REUSEADDR`.
  - Binds and listens with a backlog of 128.
  - Spawns background daemon threads: `_cleanup_dead_clients` and `_print_statistics`.
  - Enters accept loop. For each client, sets a 120-second socket timeout, instantiates `ClientConnection`, registers it in `self.clients`, and spawns a dedicated worker thread `_handle_client`.
- **Lines 447–468:** `stop()`: Shuts down all connected sockets, clears the client registry, closes the server listening socket, and resets state.
- **Lines 470–522:** `_handle_client(client)`:
  - Reads length header: `length_bytes = recv_exact(client.socket, 4)`.
  - Converts bytes to big-endian integer.
  - Validates `0 < message_length <= MAX_MESSAGE_SIZE`.
  - Reads exact payload: `message_bytes = recv_exact(client.socket, message_length)`.
  - Deserializes JSON, dispatches to `_process_message()`, and returns response via `_send_response()`.
  - Handles `socket.timeout` by checking `client.is_alive()`. Cleans up client on disconnect.
- **Lines 524–549:** `_process_message(client, message)`: Dispatches message by type string to the registered handler. Catches unexpected exceptions and formats structured error responses.
- **Lines 551–562:** `_send_response(client, response)`: Encodes JSON, prefixes length as a 4-byte big-endian header, and executes atomic `client.socket.sendall(packet)` under `client.lock`.
- **Lines 564–572:** `_disconnect_client(client_id)`: Closes socket and unregisters client from `self.clients`.
- **Lines 574–588:** `_cleanup_dead_clients()`: Every 30 seconds, checks all clients and disconnects inactive ones whose heartbeat expired.
- **Lines 590–604:** `_print_statistics()`: Every 5 minutes, logs active connections and total processed settlements.
- **Lines 606–623:** `get_server_status()`: Assembles dictionary of runtime server metrics.
- **Lines 626–667:** Signal handling (`SIGINT`, `SIGTERM`) and CLI `main()` entrypoint.

---

### 2. `client.py` & `clien.py`

#### Module Overview & Helpers
- **Lines 1–35:** Imports, logging configuration, and `MAX_MESSAGE_SIZE = 10 * 1024 * 1024`.
- **Lines 37–53:** `recv_exact(sock, num_bytes)`: Exact byte framer identical to the server implementation.
- **Lines 56–61:** `MessageType` enum (`SETTLEMENT`, `CONFIGURATION`, `UPDATE`, `HEARTBEAT`).

#### Class `ServerClient`
- **Lines 64–74:** `__init__(host, port, timeout=30)`: Stores target server address, initializes socket reference, connection flags, and `self.lock = threading.Lock()` for thread safety.
- **Lines 76–91:** `connect()`: Establishes a TCP connection with timeout under lock.
- **Lines 93–108:** `disconnect()`: Sets `running = False`, executes socket shutdown/close, and marks client disconnected.
- **Lines 110–135:** `send_message(message_type, data)`: Formats standard envelope (`type`, `timestamp`, `data`), prepends 4-byte length header, and sends atomically with `self.socket.sendall(packet)` under `self.lock`.
- **Lines 137–167:** `receive_response()`: Under `self.lock`, reads 4-byte header, checks length bounds, reads exact payload bytes, and returns decoded JSON.
- **Lines 169–211:** `send_and_receive(message_type, data)`:
  - Acquires `self.lock`.
  - Serializes request and sends with `sendall()`.
  - Immediately reads length header and payload bytes from the socket.
  - Releases `self.lock` and returns decoded response.
  - **Why this is critical:** Ensures the heartbeat thread cannot interleave bytes or read responses meant for settlement requests.
- **Lines 213–242:** Helper methods: `send_settlement_message()`, `send_configuration_message()`, `send_update_message()`.
- **Lines 244–251:** `send_heartbeat()`: Sends `HEARTBEAT` message via `send_and_receive()` and validates receipt of `"alive"` status.
- **Lines 253–266:** `start_heartbeat(interval=30)`: Spawns background daemon thread `ClientHeartbeatThread` executing `send_heartbeat()` every 30 seconds.

#### Class `MessageHandler`
- **Lines 269–287:** `create_settlement_data(transaction_id, amount, account_from, account_to)`: Computes exact 0.1% processing fee and net amount using `Decimal` arithmetic.
- **Lines 289–300:** `create_config_data(...)`: Builds configuration dictionary with default connection limits and timeouts.
- **Lines 302–310:** `create_update_data(update_type, **kwargs)`: Builds update dictionary with unique update ID.

#### Interactive CLI & Entrypoint
- **Lines 313–384:** `interactive_mode(client)`: Provides a menu-driven terminal interface to trigger settlements, configs, updates, and heartbeats with numeric validation.
- **Lines 387–409:** CLI `main()` entrypoint.
- **`clien.py`:** An explicit alias that re-exports all classes and functions from `client.py` for backward compatibility.

---

### 3. `app.py`

#### Module Overview & Configuration
- **Lines 1–28:** Imports Flask, CORS, dataclasses, logging, and imports `ServerClient` from `client.py` (with fallback to `clien.py`).
- **Lines 31–36:** Initializes Flask application and applies `CORS(app, resources={r"/api/*": {"origins": "*"}})`.

#### Data Structures & `APIClientManager`
- **Lines 39–48:** `@dataclass class ClientInfo`: Holds metadata (`client_id`, `host`, `port`, `status`, `connected_at`, `last_activity`, `message_count`).
- **Lines 51–58:** `__init__()`: Stores active `ServerClient` instances, client metadata, and a rolling log of processed messages.
- **Lines 60–87:** `create_client(client_id, host, port)`: Instantiates a `ServerClient`, connects to the TCP server, registers connection in `self.clients`, and starts background heartbeat.
- **Lines 89–104:** `disconnect_client(client_id)`: Disconnects client and marks status `"disconnected"`.
- **Lines 106–166:** `send_message(client_id, message_type, data)`:
  - Looks up client by ID.
  - Maps message type string to `MessageType` enum.
  - Dispatches message using `client.send_and_receive(m_type, payload)`.
  - Updates terminal activity timestamp and appends transaction receipt to `message_history` (bounded to last 1000 records).
  - Returns server response to caller.
- **Lines 168–181:** Helper getters: `get_client_list()`, `get_client_info()`, `get_message_history()`.

#### REST API Endpoints & Dashboard
- **Lines 187–241:** `GET /`: Renders API documentation page.
- **Lines 244–256:** `GET /api/status`: Returns JSON containing overall health, active client counts, and message history count.
- **Lines 259–288:** `GET /api/clients` and `POST /api/clients`: Lists connected terminals or establishes a new socket connection.
- **Lines 291–305:** `GET /api/clients/<client_id>` and `DELETE /api/clients/<client_id>`: Inspects or disconnects a terminal.
- **Lines 308–329:** `POST /api/clients/<client_id>/messages`: Sends a transaction (e.g. settlement) to a terminal socket and returns the server's confirmed receipt.
- **Lines 332–341:** `GET /api/messages`: Returns paginated history of transactions and receipts.
- **Lines 344–500:** `GET /dashboard`: Renders interactive single-page dashboard with client connection forms, transaction dispatch forms, status meters, and auto-refreshing receipt logs.
- **Lines 503–512:** Safe production execution: Reads `FLASK_DEBUG`, `FLASK_HOST`, `FLASK_PORT` from environment variables, defaulting to `127.0.0.1:5000` with debug disabled.

---

### 4. `Socket.py`
- Exposes shared framing helpers and protocol constants: `recv_exact`, `MAX_MESSAGE_SIZE`, `MessageType`, and `ServerClient`.

---

### 5. `test_suite.py`

Consists of 23 automated tests divided across 4 test classes:
- **`TestClientMessageHandler` (5 tests):** Validates settlement fee calculations, Decimal precision for fractional amounts, configuration defaults/customs, and update structures.
- **`TestServerMessageProcessorAndDatabase` (8 tests):**
  - Settlement processing and SQLite database insertion verification.
  - Idempotency test: sends duplicate `transaction_id` and verifies duplicate detection.
  - Boundary test: verifies rejection of negative and zero amounts.
  - Missing field error test.
  - Configuration update and persistence test.
  - Update telemetry persistence test.
  - Heartbeat timestamp update test.
  - Connection liveness and timeout test (`is_alive`).
- **`TestFlaskAPI` (9 tests):** Validates all HTTP routes (`/`, `/dashboard`, `/api/status`, `/api/clients`, `/api/messages`), including missing field validations (400) and nonexistent client lookups (404).
- **`TestSocketIntegration` (1 test):** Binds a live `Server` on a dynamically allocated loopback port in a background thread, connects a live `ServerClient`, and executes end-to-end round-trips for `settlement`, `configuration`, `update`, and `heartbeat`.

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
