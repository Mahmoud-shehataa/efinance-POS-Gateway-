#!/usr/bin/env python3
"""
POS Server for Client Communication
Handles settlement, configuration, update messages and heartbeats with:
- SQLite persistence (ACID durability)
- Decimal-accurate financial calculations
- Idempotent settlement processing
- Safe TCP length-prefixed framing and bounds checking
"""

import socket
import threading
import json
import time
import logging
import sqlite3
import uuid
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from datetime import datetime
from enum import Enum
from typing import Dict, Any, List, Optional
import sys
import os

# Maximum payload size (10 MB) to prevent DoS memory exhaustion
MAX_MESSAGE_SIZE = 10 * 1024 * 1024

# Ensure logs directory exists
os.makedirs('logs', exist_ok=True)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(threadName)s - %(name)s :\n %(levelname)s: %(message)s',
    handlers=[
        logging.FileHandler(os.path.join('logs', 'server.log')),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


def recv_exact(sock: socket.socket, num_bytes: int) -> Optional[bytes]:
    """
    Safely read exactly num_bytes from a TCP stream.
    Guarantees full buffer acquisition regardless of IP fragmentation.
    Returns None if connection is closed before acquiring all bytes.
    """
    buf = bytearray()
    while len(buf) < num_bytes:
        try:
            chunk = sock.recv(num_bytes - len(buf))
            if not chunk:
                return None
            buf.extend(chunk)
        except (socket.timeout, BlockingIOError):
            continue
        except socket.error:
            return None
    return bytes(buf)


class MessageType(Enum):
    """Message types supported by server"""
    SETTLEMENT = "settlement"
    CONFIGURATION = "configuration"
    UPDATE = "update"
    HEARTBEAT = "heartbeat"
    ERROR = "error"
    ACK = "acknowledgment"


class DatabaseManager:
    """Manages SQLite persistent storage for POS settlements and configurations"""

    def __init__(self, db_path: str = "pos_data.db"):
        self.db_path = db_path
        self.lock = threading.Lock()
        self._init_db()

    def _execute(self, query: str, params: tuple = ()) -> sqlite3.Cursor:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                cur = conn.cursor()
                cur.execute(query, params)
                return cur
        finally:
            conn.close()

    def _init_db(self):
        with self.lock:
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            try:
                with conn:
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS settlements (
                            transaction_id TEXT PRIMARY KEY,
                            client_id TEXT NOT NULL,
                            amount TEXT NOT NULL,
                            currency TEXT NOT NULL,
                            processing_fee TEXT NOT NULL,
                            net_amount TEXT NOT NULL,
                            confirmation_number TEXT NOT NULL,
                            status TEXT NOT NULL,
                            processed_at TEXT NOT NULL
                        )
                    """)
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS configurations (
                            client_id TEXT PRIMARY KEY,
                            parameters TEXT NOT NULL,
                            client_address TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        )
                    """)
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS updates (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            update_id TEXT NOT NULL,
                            client_id TEXT NOT NULL,
                            update_type TEXT NOT NULL,
                            payload TEXT NOT NULL,
                            received_at TEXT NOT NULL
                        )
                    """)
            finally:
                conn.close()

    def get_settlement(self, transaction_id: str) -> Optional[Dict[str, Any]]:
        with self.lock:
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            try:
                cur = conn.cursor()
                cur.execute("SELECT * FROM settlements WHERE transaction_id = ?", (transaction_id,))
                row = cur.fetchone()
                return dict(row) if row else None
            finally:
                conn.close()

    def insert_settlement(self, record: Dict[str, Any]) -> bool:
        with self.lock:
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            try:
                with conn:
                    conn.execute("""
                        INSERT INTO settlements (
                            transaction_id, client_id, amount, currency,
                            processing_fee, net_amount, confirmation_number, status, processed_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        record["transaction_id"],
                        record["client_id"],
                        str(record["amount"]),
                        record["currency"],
                        str(record["processing_fee"]),
                        str(record["net_amount"]),
                        record["confirmation_number"],
                        record["status"],
                        record["processed_at"]
                    ))
                return True
            except sqlite3.IntegrityError:
                return False
            finally:
                conn.close()

    def save_configuration(self, client_id: str, parameters: Dict[str, Any], address: str):
        with self.lock:
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            try:
                with conn:
                    conn.execute("""
                        INSERT INTO configurations (client_id, parameters, client_address, updated_at)
                        VALUES (?, ?, ?, ?)
                        ON CONFLICT(client_id) DO UPDATE SET
                            parameters = excluded.parameters,
                            client_address = excluded.client_address,
                            updated_at = excluded.updated_at
                    """, (client_id, json.dumps(parameters), address, datetime.now().isoformat()))
            finally:
                conn.close()

    def insert_update(self, update_id: str, client_id: str, update_type: str, payload: Dict[str, Any]):
        with self.lock:
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            try:
                with conn:
                    conn.execute("""
                        INSERT INTO updates (update_id, client_id, update_type, payload, received_at)
                        VALUES (?, ?, ?, ?, ?)
                    """, (update_id, client_id, update_type, json.dumps(payload), datetime.now().isoformat()))
            finally:
                conn.close()

    def get_statistics(self) -> Dict[str, Any]:
        with self.lock:
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            try:
                cur = conn.cursor()
                cur.execute("SELECT COUNT(*) FROM settlements")
                total_settlements = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM configurations")
                total_configs = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM updates")
                total_updates = cur.fetchone()[0]

                cur.execute("SELECT * FROM settlements ORDER BY processed_at DESC LIMIT 10")
                recent_settlements = [dict(row) for row in cur.fetchall()]

                cur.execute("SELECT * FROM updates ORDER BY received_at DESC LIMIT 10")
                recent_updates = [dict(row) for row in cur.fetchall()]

                return {
                    "total_settlements": total_settlements,
                    "total_configurations": total_configs,
                    "total_updates": total_updates,
                    "recent_settlements": recent_settlements,
                    "recent_updates": recent_updates
                }
            finally:
                conn.close()


class ClientConnection:
    """Represents a connected client with thread-safe attributes"""

    def __init__(self, socket_obj: socket.socket, address: tuple, client_id: str):
        self.socket = socket_obj
        self.address = address
        self.client_id = client_id
        self.connected_at = datetime.now()
        self.last_heartbeat = datetime.now()
        self.config: Dict[str, Any] = {}
        self.message_count = 0
        self.lock = threading.Lock()

    def update_heartbeat(self):
        """Update last heartbeat time"""
        with self.lock:
            self.last_heartbeat = datetime.now()

    def is_alive(self, timeout_seconds: int = 120) -> bool:
        """Check if client is still alive based on heartbeat"""
        with self.lock:
            time_diff = (datetime.now() - self.last_heartbeat).total_seconds()
            return time_diff < timeout_seconds

    def get_info(self) -> Dict[str, Any]:
        """Get client information"""
        with self.lock:
            return {
                "client_id": self.client_id,
                "address": f"{self.address[0]}:{self.address[1]}",
                "connected_at": self.connected_at.isoformat(),
                "last_heartbeat": self.last_heartbeat.isoformat(),
                "message_count": self.message_count,
                "config": self.config
            }


class MessageProcessor:
    """Processes messages with Decimal precision, persistence, and idempotency"""

    def __init__(self, db_manager: Optional[DatabaseManager] = None):
        self.db = db_manager or DatabaseManager()
        self.lock = threading.Lock()

    def process_settlement(self, client: ClientConnection, data: Dict[str, Any]) -> Dict[str, Any]:
        """Process settlement message safely with decimal precision & deduplication"""
        try:
            transaction_id = data.get("transaction_id")
            raw_amount = data.get("amount")

            if not transaction_id or raw_amount is None:
                return {
                    "status": "error",
                    "message": "Missing required fields: transaction_id, amount"
                }

            # Decimal validation
            try:
                amount = Decimal(str(raw_amount))
            except (InvalidOperation, ValueError, TypeError):
                return {
                    "status": "error",
                    "message": "Invalid amount format. Must be a valid numeric value."
                }

            if amount <= Decimal("0"):
                return {
                    "status": "error",
                    "message": f"Invalid amount: {amount}. Amount must be strictly greater than zero."
                }

            # Check for duplicate transaction (Idempotency)
            existing = self.db.get_settlement(transaction_id)
            if existing:
                logger.warning(f"Duplicate settlement attempt for {transaction_id}")
                return {
                    "status": "duplicate",
                    "transaction_id": transaction_id,
                    "message": "Transaction already settled (idempotency hit)",
                    "processed_amount": float(existing["amount"]),
                    "processing_fee": float(existing["processing_fee"]),
                    "net_amount": float(existing["net_amount"]),
                    "confirmation_number": existing["confirmation_number"]
                }

            # Financial Fee Calculation using exact Decimals (0.1% fee)
            processing_fee = (amount * Decimal("0.001")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            net_amount = amount - processing_fee

            # Unique confirmation number (UUID-backed, eliminating 1-sec collisions)
            confirmation_number = f"CONF_{uuid.uuid4().hex[:12].upper()}"

            settlement_record = {
                "transaction_id": transaction_id,
                "client_id": client.client_id,
                "amount": amount,
                "currency": data.get("currency", "USD"),
                "processing_fee": processing_fee,
                "net_amount": net_amount,
                "confirmation_number": confirmation_number,
                "status": "processed",
                "processed_at": datetime.now().isoformat()
            }

            self.db.insert_settlement(settlement_record)
            logger.info(f"Processed settlement {transaction_id} for ${amount} (Fee: ${processing_fee})")

            return {
                "status": "success",
                "transaction_id": transaction_id,
                "processed_amount": float(amount),
                "processing_fee": float(processing_fee),
                "net_amount": float(net_amount),
                "confirmation_number": confirmation_number
            }

        except Exception as e:
            logger.error(f"Settlement processing error: {e}")
            return {
                "status": "error",
                "message": f"Settlement processing failed: {str(e)}"
            }

    def process_configuration(self, client: ClientConnection, data: Dict[str, Any]) -> Dict[str, Any]:
        """Process and persist configuration message"""
        try:
            client_id = data.get("client_id", client.client_id)
            parameters = data.get("parameters", {})

            # Update in-memory connection config
            client.config.update(parameters)

            # Persist to SQLite
            addr_str = f"{client.address[0]}:{client.address[1]}"
            self.db.save_configuration(client_id, parameters, addr_str)
            logger.info(f"Updated and persisted configuration for client {client_id}")

            return {
                "status": "success",
                "client_id": client_id,
                "applied_config": parameters,
                "server_config": {
                    "max_message_size": MAX_MESSAGE_SIZE,
                    "heartbeat_interval": 30,
                    "timeout_seconds": 120
                }
            }
        except Exception as e:
            logger.error(f"Configuration processing error: {e}")
            return {
                "status": "error",
                "message": f"Configuration update failed: {str(e)}"
            }

    def process_update(self, client: ClientConnection, data: Dict[str, Any]) -> Dict[str, Any]:
        """Process and persist update message"""
        try:
            update_type = data.get("update_type", "general")
            payload = data.get("payload", {})
            update_id = f"UPD_{uuid.uuid4().hex[:10].upper()}"

            self.db.insert_update(update_id, client.client_id, update_type, payload)
            logger.info(f"Received and saved update '{update_type}' ({update_id}) from client {client.client_id}")

            return {
                "status": "success",
                "update_type": update_type,
                "processed_at": datetime.now().isoformat(),
                "update_id": update_id
            }
        except Exception as e:
            logger.error(f"Update processing error: {e}")
            return {
                "status": "error",
                "message": f"Update processing failed: {str(e)}"
            }

    def process_heartbeat(self, client: ClientConnection, data: Dict[str, Any]) -> Dict[str, Any]:
        """Process heartbeat message"""
        client.update_heartbeat()
        return {
            "status": "alive",
            "server_time": datetime.now().isoformat(),
            "client_uptime": (datetime.now() - client.connected_at).total_seconds()
        }

    def get_statistics(self) -> Dict[str, Any]:
        """Get server statistics from SQLite"""
        return self.db.get_statistics()


class Server:
    """Robust TCP socket server with safe framing and lifecycle management"""

    def __init__(self, host: str = "localhost", port: int = 8080, db_path: str = "pos_data.db"):
        self.host = host
        self.port = port
        self.socket: Optional[socket.socket] = None
        self.running = False
        self.clients: Dict[str, ClientConnection] = {}
        self.db_manager = DatabaseManager(db_path)
        self.message_processor = MessageProcessor(self.db_manager)
        self.client_counter = 0
        self.lock = threading.Lock()

        # Message dispatch map
        self.message_handlers = {
            MessageType.SETTLEMENT: self.message_processor.process_settlement,
            MessageType.CONFIGURATION: self.message_processor.process_configuration,
            MessageType.UPDATE: self.message_processor.process_update,
            MessageType.HEARTBEAT: self.message_processor.process_heartbeat
        }

    def start(self):
        """Start server socket and worker threads"""
        try:
            self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.socket.bind((self.host, self.port))
            self.socket.listen(128)
            self.running = True

            logger.info(f"Server started on {self.host}:{self.port}")

            # Background cleanup thread
            cleanup_thread = threading.Thread(target=self._cleanup_dead_clients, daemon=True, name="CleanupThread")
            cleanup_thread.start()

            # Background statistics thread
            stats_thread = threading.Thread(target=self._print_statistics, daemon=True, name="StatsThread")
            stats_thread.start()

            while self.running:
                try:
                    client_socket, address = self.socket.accept()
                    client_socket.settimeout(120.0)  # 2 minute idle timeout

                    client_id = f"client_{self.client_counter}"
                    self.client_counter += 1

                    client_conn = ClientConnection(client_socket, address, client_id)

                    with self.lock:
                        self.clients[client_id] = client_conn

                    client_thread = threading.Thread(
                        target=self._handle_client,
                        args=(client_conn,),
                        name=f"Client-{client_id}",
                        daemon=True
                    )
                    client_thread.start()
                    logger.info(f"New client connected: {client_id} from {address}")

                except socket.error as e:
                    if self.running:
                        logger.error(f"Error accepting connection: {e}")

        except Exception as e:
            logger.error(f"Server start error: {e}")
        finally:
            self.stop()

    def stop(self):
        """Gracefully stop server and close all client connections"""
        logger.info("Stopping server...")
        self.running = False

        with self.lock:
            for client in list(self.clients.values()):
                try:
                    client.socket.shutdown(socket.SHUT_RDWR)
                except Exception:
                    pass
                try:
                    client.socket.close()
                except Exception:
                    pass
            self.clients.clear()

        if self.socket:
            try:
                self.socket.close()
            except Exception:
                pass
            self.socket = None

        logger.info("Server stopped")

    def _handle_client(self, client: ClientConnection):
        """Handle communication with a connected client"""
        try:
            while self.running and client.client_id in self.clients:
                try:
                    # 1. Read exactly 4-byte header
                    length_bytes = recv_exact(client.socket, 4)
                    if not length_bytes:
                        break

                    message_length = int.from_bytes(length_bytes, byteorder='big')

                    # 2. Enforce length bounds to prevent DoS
                    if message_length <= 0 or message_length > MAX_MESSAGE_SIZE:
                        logger.error(f"Rejected invalid message length {message_length} from {client.client_id}")
                        error_resp = {
                            "type": "error",
                            "message": f"Message length {message_length} exceeds max allowed ({MAX_MESSAGE_SIZE})",
                            "timestamp": datetime.now().isoformat()
                        }
                        self._send_response(client, error_resp)
                        break

                    # 3. Read exact payload
                    message_bytes = recv_exact(client.socket, message_length)
                    if not message_bytes:
                        break

                    message = json.loads(message_bytes.decode('utf-8'))
                    client.message_count += 1
                    logger.info(f"Received from {client.client_id}: {message.get('type')}")

                    # 4. Process and send response atomically
                    response = self._process_message(client, message)
                    self._send_response(client, response)

                except socket.timeout:
                    # Check if client has timed out based on heartbeats
                    if not client.is_alive():
                        logger.warning(f"Client {client.client_id} timed out; closing connection.")
                        break
                    continue
                except json.JSONDecodeError as e:
                    logger.error(f"Invalid JSON from {client.client_id}: {e}")
                    error_resp = {"type": "error", "message": "Invalid JSON format"}
                    self._send_response(client, error_resp)
                except Exception as e:
                    logger.error(f"Error handling {client.client_id}: {e}")
                    break
        finally:
            self._disconnect_client(client.client_id)

    def _process_message(self, client: ClientConnection, message: Dict[str, Any]) -> Dict[str, Any]:
        """Dispatch incoming message to its designated processor"""
        try:
            message_type_str = str(message.get("type", "")).lower()
            data = message.get("data", {})

            message_type = None
            for mt in MessageType:
                if mt.value == message_type_str:
                    message_type = mt
                    break

            if not message_type or message_type not in self.message_handlers:
                return {
                    "type": "error",
                    "message": f"Unknown message type: {message_type_str}",
                    "timestamp": datetime.now().isoformat()
                }

            result = self.message_handlers[message_type](client, data)

            return {
                "type": "response",
                "original_type": message_type_str,
                "timestamp": datetime.now().isoformat(),
                "data": result
            }

        except Exception as e:
            logger.error(f"Message processing error: {e}")
            return {
                "type": "error",
                "message": f"Internal server error: {str(e)}",
                "timestamp": datetime.now().isoformat()
            }

    def _send_response(self, client: ClientConnection, response: Dict[str, Any]):
        """Send length-prefixed response atomically via sendall"""
        try:
            response_json = json.dumps(response)
            response_bytes = response_json.encode('utf-8')
            response_length = len(response_bytes)
            packet = response_length.to_bytes(4, byteorder='big') + response_bytes

            with client.lock:
                client.socket.sendall(packet)

        except Exception as e:
            logger.error(f"Failed to send response to {client.client_id}: {e}")

    def _disconnect_client(self, client_id: str):
        """Disconnect and cleanup client safely"""
        with self.lock:
            if client_id in self.clients:
                client = self.clients[client_id]
                try:
                    client.socket.close()
                except Exception:
                    pass
                del self.clients[client_id]
                logger.info(f"Client {client_id} disconnected and cleaned up")

    def _cleanup_dead_clients(self):
        """Periodically reap inactive client connections"""
        while self.running:
            try:
                time.sleep(30)
                dead_clients = []
                with self.lock:
                    for client_id, client in self.clients.items():
                        if not client.is_alive():
                            dead_clients.append(client_id)

                for client_id in dead_clients:
                    logger.info(f"Cleaning up dead client: {client_id}")
                    self._disconnect_client(client_id)
            except Exception as e:
                logger.error(f"Cleanup thread error: {e}")

    def _print_statistics(self):
        """Periodically log system health and metrics"""
        while self.running:
            try:
                time.sleep(300)
                with self.lock:
                    active_clients = len(self.clients)
                stats = self.message_processor.get_statistics()
                logger.info(
                    f"=== SERVER STATS === Active Clients: {active_clients} | "
                    f"Settlements: {stats['total_settlements']} | "
                    f"Configs: {stats['total_configurations']} | Updates: {stats['total_updates']}"
                )
            except Exception as e:
                logger.error(f"Statistics thread error: {e}")

    def get_server_status(self) -> Dict[str, Any]:
        """Return server status dictionary"""
        with self.lock:
            client_info = [client.get_info() for client in self.clients.values()]
        stats = self.message_processor.get_statistics()

        return {
            "server_info": {
                "host": self.host,
                "port": self.port,
                "running": self.running,
                "start_time": datetime.now().isoformat()
            },
            "active_clients": len(self.clients),
            "client_details": client_info,
            "statistics": stats
        }


# Global server instance for signal handling
server_instance = None


def signal_handler(signum, frame):
    """Graceful shutdown signal handler"""
    global server_instance
    logger.info("Received shutdown signal")
    if server_instance:
        server_instance.stop()
    sys.exit(0)


def main():
    """Main CLI entrypoint"""
    global server_instance

    print("=== Secure POS Server for Client Communication ===")
    try:
        host = input("Enter host address (default: localhost): ").strip() or "localhost"
        port = int(input("Enter port number (default: 8080): ").strip() or "8080")

        server_instance = Server(host, port)
        import signal
        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)

        print(f"\nStarting server on {host}:{port} with SQLite durability...")
        print("Press Ctrl+C to stop.")
        print("=" * 60)
        server_instance.start()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        if server_instance:
            server_instance.stop()
    except Exception as e:
        logger.error(f"Server error: {e}")
        if server_instance:
            server_instance.stop()


if __name__ == "__main__":
    main()
