
<p align="center">
  <img src="static/logo.png" alt="eFinance Logo" width="360">
</p>

# Point of Sale (POS) Client-Server Communication & Settlement Gateway

A robust, enterprise-grade, thread-safe POS transaction processing system. This project provides a stateful TCP socket server for handling financial settlements, POS terminal configurations, firmware updates, and liveness heartbeats, backed by persistent SQLite storage and an asynchronous Flask REST API and management dashboard.

![alt text](image.png)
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

=======
