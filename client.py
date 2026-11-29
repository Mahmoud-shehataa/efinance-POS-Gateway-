#!/usr/bin/env python3
"""
POS Client for Server Communication
Connects to the POS server and securely sends settlement, configuration,
and update messages with:
- Thread-safe socket operations (protected by mutex locks)
- Exact length-prefixed framing (recv_exact and sendall)
- Atomic send_and_receive to prevent request-response stream desynchronization
- Decimal-based fee calculations in MessageHandler
"""

import socket
import json
import time
import logging
from datetime import datetime
from enum import Enum
from typing import Dict, Any, Optional
import threading
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

import os

# Ensure logs directory exists
os.makedirs('logs', exist_ok=True)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(threadName)s - %(name)s :\n %(levelname)s: %(message)s',
    handlers=[
        logging.FileHandler(os.path.join('logs', 'client.log')),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Max allowable message size (10 MB)
MAX_MESSAGE_SIZE = 10 * 1024 * 1024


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
    """Message types for server communication"""
    SETTLEMENT = "settlement"
    CONFIGURATION = "configuration"
    UPDATE = "update"
    HEARTBEAT = "heartbeat"


class ServerClient:
    """Thread-safe POS client with atomic send-and-receive support"""

    def __init__(self, host: str, port: int, timeout: int = 30):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.socket: Optional[socket.socket] = None
        self.connected = False
        self.running = False
        self.lock = threading.Lock()  # Mutex protecting socket writes & reads
        self._heartbeat_thread: Optional[threading.Thread] = None

    def connect(self) -> bool:
        """Establish connection to server with timeout"""
        with self.lock:
            try:
                self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                self.socket.settimeout(self.timeout)
                self.socket.connect((self.host, self.port))
                self.connected = True
                self.running = True
                logger.info(f"Connected to server {self.host}:{self.port}")
                return True
            except socket.error as e:
                logger.error(f"Failed to connect to {self.host}:{self.port}: {e}")
                self.connected = False
                return False

    def disconnect(self):
        """Close connection to server and terminate heartbeat"""
        self.running = False
        with self.lock:
            if self.socket:
                try:
                    self.socket.shutdown(socket.SHUT_RDWR)
                except Exception:
                    pass
                try:
                    self.socket.close()
                except Exception:
                    pass
                self.socket = None
            self.connected = False
            logger.info("Disconnected from server")

    def send_message(self, message_type: MessageType, data: Dict[str, Any]) -> bool:
        """Send length-prefixed message atomically over socket"""
        with self.lock:
            if not self.connected or not self.socket:
                logger.error("Not connected to server")
                return False

            try:
                message = {
                    "type": message_type.value,
                    "timestamp": datetime.now().isoformat(),
                    "data": data
                }
                json_message = json.dumps(message)
                message_bytes = json_message.encode('utf-8')
                message_length = len(message_bytes)

                # Send length header + message payload atomically
                packet = message_length.to_bytes(4, byteorder='big') + message_bytes
                self.socket.sendall(packet)

                logger.info(f"Sent {message_type.value} message: {json_message}")
                return True
            except Exception as e:
                logger.error(f"Failed to send message: {e}")
                self.connected = False
                return False

    def receive_response(self) -> Optional[Dict[str, Any]]:
        """Receive length-prefixed response safely under lock"""
        with self.lock:
            if not self.connected or not self.socket:
                return None

            try:
                # 1. Read exactly 4-byte header
                length_bytes = recv_exact(self.socket, 4)
                if not length_bytes:
                    return None

                message_length = int.from_bytes(length_bytes, byteorder='big')
                if message_length <= 0 or message_length > MAX_MESSAGE_SIZE:
                    logger.error(f"Invalid response length {message_length}")
                    return None

                # 2. Read exact payload
                message_bytes = recv_exact(self.socket, message_length)
                if not message_bytes:
                    return None

                response = json.loads(message_bytes.decode('utf-8'))
                logger.info(f"Received response: {response}")
                return response
            except Exception as e:
                logger.error(f"Failed to receive response: {e}")
                return None

    def send_and_receive(self, message_type: MessageType, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Atomically send a request and wait for its matching response.
        Guarantees that other threads (like the heartbeat) cannot interleave bytes
        or consume this request's response.
        """
        with self.lock:
            if not self.connected or not self.socket:
                logger.error("Not connected to server")
                return None

            try:
                message = {
                    "type": message_type.value,
                    "timestamp": datetime.now().isoformat(),
                    "data": data
                }
                json_message = json.dumps(message)
                message_bytes = json_message.encode('utf-8')
                message_length = len(message_bytes)

                # Send atomically
                packet = message_length.to_bytes(4, byteorder='big') + message_bytes
                self.socket.sendall(packet)
                logger.info(f"Sent {message_type.value} message (send_and_receive)")

                # Receive response atomically
                length_bytes = recv_exact(self.socket, 4)
                if not length_bytes:
                    return None

                res_len = int.from_bytes(length_bytes, byteorder='big')
                if res_len <= 0 or res_len > MAX_MESSAGE_SIZE:
                    return None

                res_bytes = recv_exact(self.socket, res_len)
                if not res_bytes:
                    return None

                response = json.loads(res_bytes.decode('utf-8'))
                return response
            except Exception as e:
                logger.error(f"Error in send_and_receive: {e}")
                self.connected = False
                return None

    def send_settlement_message(self, transaction_id: str, amount: float, currency: str = "USD") -> bool:
        """Send settlement message"""
        settlement_data = {
            "transaction_id": transaction_id,
            "amount": amount,
            "currency": currency,
            "status": "pending",
            "settlement_date": datetime.now().isoformat()
        }
        return self.send_message(MessageType.SETTLEMENT, settlement_data)

    def send_configuration_message(self, config_params: Dict[str, Any]) -> bool:
        """Send configuration message"""
        config_data = {
            "client_id": f"client_{int(time.time())}",
            "version": "1.0.0",
            "parameters": config_params
        }
        return self.send_message(MessageType.CONFIGURATION, config_data)

    def send_update_message(self, update_type: str, payload: Dict[str, Any]) -> bool:
        """Send update message"""
        update_data = {
            "update_type": update_type,
            "payload": payload,
            "client_info": {
                "host": self.host,
                "port": self.port,
                "connected_at": datetime.now().isoformat()
            }
        }
        return self.send_message(MessageType.UPDATE, update_data)

    def send_heartbeat(self) -> bool:
        """Send heartbeat message and cleanly consume response"""
        heartbeat_data = {
            "status": "alive",
            "uptime": time.time()
        }
        resp = self.send_and_receive(MessageType.HEARTBEAT, heartbeat_data)
        return resp is not None and resp.get("data", {}).get("status") == "alive"

    def start_heartbeat(self, interval: int = 30):
        """Start thread-safe heartbeat loop in background"""
        def heartbeat_loop():
            while self.running and self.connected:
                time.sleep(interval)
                if self.running and self.connected:
                    try:
                        self.send_heartbeat()
                    except Exception as e:
                        logger.error(f"Heartbeat error: {e}")

        self.running = True
        self._heartbeat_thread = threading.Thread(target=heartbeat_loop, daemon=True, name="ClientHeartbeatThread")
        self._heartbeat_thread.start()
        logger.info(f"Started heartbeat with {interval}s interval")


class MessageHandler:
    """Helper for generating structured messages with Decimal-based precision"""

    @staticmethod
    def create_settlement_data(transaction_id: str, amount: float,
                               account_from: str, account_to: str) -> Dict[str, Any]:
        """Create settlement message data with Decimal calculations"""
        amt = Decimal(str(amount))
        fee = (amt * Decimal("0.001")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        net = amt - fee

        return {
            "transaction_id": transaction_id,
            "amount": float(amt),
            "account_from": account_from,
            "account_to": account_to,
            "currency": "USD",
            "processing_fee": float(fee),
            "net_amount": float(net)
        }

    @staticmethod
    def create_config_data(max_connections: int = 100,
                           timeout: int = 30,
                           enable_encryption: bool = True) -> Dict[str, Any]:
        """Create configuration message data"""
        return {
            "max_connections": max_connections,
            "timeout_seconds": timeout,
            "enable_encryption": enable_encryption,
            "protocol_version": "2.1",
            "supported_features": ["settlement", "updates", "heartbeat"]
        }

    @staticmethod
    def create_update_data(update_type: str, **kwargs) -> Dict[str, Any]:
        """Create update message data"""
        base_data = {
            "update_id": f"upd_{int(time.time())}",
            "priority": kwargs.get("priority", "normal")
        }
        base_data.update(kwargs)
        return base_data


def interactive_mode(client: ServerClient):
    """Interactive CLI mode for sending messages with robust validation"""
    print("\n=== POS Client Interactive Mode ===")
    print("Commands:")
    print("1. settlement - Send settlement message")
    print("2. config     - Send configuration message")
    print("3. update     - Send update message")
    print("4. heartbeat  - Send heartbeat")
    print("5. exit       - Exit interactive mode")

    while client.connected:
        try:
            command = input("\nEnter command: ").strip().lower()

            if command in ("exit", "5"):
                break
            elif command in ("settlement", "1"):
                tx_id = input("Transaction ID: ").strip() or f"TXN_{int(time.time())}"
                while True:
                    try:
                        amount_str = input("Amount (USD): ").strip()
                        amount = float(amount_str)
                        if amount <= 0:
                            print("Amount must be greater than zero.")
                            continue
                        break
                    except ValueError:
                        print("Invalid number. Please enter a valid amount (e.g. 100.50).")

                acc_from = input("From Account: ").strip() or "ACC_001"
                acc_to = input("To Account: ").strip() or "ACC_002"

                resp = client.send_and_receive(
                    MessageType.SETTLEMENT,
                    {
                        "transaction_id": tx_id,
                        "amount": amount,
                        "account_from": acc_from,
                        "account_to": acc_to,
                        "currency": "USD"
                    }
                )
                print(f"\nServer response: {json.dumps(resp, indent=2)}")

            elif command in ("config", "2"):
                max_conn = int(input("Max connections (default 100): ") or "100")
                timeout = int(input("Timeout seconds (default 30): ") or "30")

                config_data = MessageHandler.create_config_data(max_conn, timeout)
                resp = client.send_and_receive(MessageType.CONFIGURATION, config_data)
                print(f"\nServer response: {json.dumps(resp, indent=2)}")

            elif command in ("update", "3"):
                update_type = input("Update type: ").strip() or "firmware_check"
                msg = input("Update message: ").strip() or "Standard POS update"

                update_data = MessageHandler.create_update_data(update_type, message=msg)
                resp = client.send_and_receive(MessageType.UPDATE, update_data)
                print(f"\nServer response: {json.dumps(resp, indent=2)}")

            elif command in ("heartbeat", "4"):
                hb_data = {"status": "alive", "uptime": time.time()}
                resp = client.send_and_receive(MessageType.HEARTBEAT, hb_data)
                print(f"\nHeartbeat response: {json.dumps(resp, indent=2)}")

            else:
                print("Invalid command. Choose settlement, config, update, heartbeat, or exit.")

        except KeyboardInterrupt:
            print("\nExiting interactive mode...")
            break
        except Exception as e:
            print(f"Error: {e}")


def main():
    """Main CLI entrypoint"""
    print("=== Secure POS Client ===")
    try:
        host = input("Enter server IP address (default: localhost): ").strip() or "localhost"
        port = int(input("Enter server port (default: 8080): ").strip() or "8080")

        client = ServerClient(host, port)
        if not client.connect():
            print("Failed to connect to server. Exiting.")
            return

        client.start_heartbeat()
        interactive_mode(client)
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        if 'client' in locals():
            client.disconnect()


if __name__ == "__main__":
    main()
