#!/usr/bin/env python3
"""
Comprehensive Automated Test Suite for Refactored POS System
Located in tests/ package.
"""

import sys
import os
import unittest
import socket
import threading
import time
import sqlite3
from decimal import Decimal
from unittest.mock import MagicMock

# Ensure parent directory is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

# Import components
import client
from client import ServerClient, MessageType as ClientMessageType, MessageHandler, recv_exact
import server
from server import Server, MessageProcessor, ClientConnection, DatabaseManager, MessageType as ServerMessageType
import app as flask_app_module
from app import app, APIClientManager


class TestClientMessageHandler(unittest.TestCase):
    """Unit tests for MessageHandler helper methods in client.py"""

    def test_create_settlement_data(self):
        tx_id = "TXN_TEST_001"
        amount = 1000.0
        acc_from = "ACC_A"
        acc_to = "ACC_B"

        data = MessageHandler.create_settlement_data(tx_id, amount, acc_from, acc_to)

        self.assertEqual(data["transaction_id"], tx_id)
        self.assertEqual(data["amount"], amount)
        self.assertEqual(data["account_from"], acc_from)
        self.assertEqual(data["account_to"], acc_to)
        self.assertEqual(data["currency"], "USD")
        self.assertEqual(data["processing_fee"], 1.0)      # Exact 0.1% fee
        self.assertEqual(data["net_amount"], 999.0)        # Exact 99.9% net

    def test_decimal_precision_settlement(self):
        # 19.99 with float math produces 0.019989999999999997; Decimal gives exactly 0.02
        data = MessageHandler.create_settlement_data("TX_PREC", 19.99, "A", "B")
        self.assertEqual(data["processing_fee"], 0.02)
        self.assertEqual(data["net_amount"], 19.97)

    def test_create_config_data_defaults(self):
        config = MessageHandler.create_config_data()
        self.assertEqual(config["max_connections"], 100)
        self.assertEqual(config["timeout_seconds"], 30)
        self.assertTrue(config["enable_encryption"])
        self.assertEqual(config["protocol_version"], "2.1")
        self.assertIn("settlement", config["supported_features"])

    def test_create_config_data_custom(self):
        config = MessageHandler.create_config_data(
            max_connections=50,
            timeout=15,
            enable_encryption=False
        )
        self.assertEqual(config["max_connections"], 50)
        self.assertEqual(config["timeout_seconds"], 15)
        self.assertFalse(config["enable_encryption"])

    def test_create_update_data(self):
        update = MessageHandler.create_update_data(
            "firmware",
            version="2.0.1",
            priority="critical"
        )
        self.assertTrue(update["update_id"].startswith("upd_"))
        self.assertEqual(update["priority"], "critical")
        self.assertEqual(update["version"], "2.0.1")


class TestServerMessageProcessorAndDatabase(unittest.TestCase):
    """Unit tests for Server MessageProcessor, SQLite durability, and idempotency"""

    def setUp(self):
        self.test_db_path = f"test_pos_{int(time.time() * 1000)}.db"
        self.db_manager = DatabaseManager(self.test_db_path)
        self.processor = MessageProcessor(self.db_manager)

        self.mock_socket = MagicMock()
        self.client = ClientConnection(
            socket_obj=self.mock_socket,
            address=("127.0.0.1", 54321),
            client_id="test_client_01"
        )

    def tearDown(self):
        if os.path.exists(self.test_db_path):
            try:
                os.remove(self.test_db_path)
            except Exception:
                pass

    def test_process_settlement_success_and_db_persistence(self):
        payload = {
            "transaction_id": "TXN_777",
            "amount": 500.0,
            "currency": "USD"
        }
        res = self.processor.process_settlement(self.client, payload)

        self.assertEqual(res["status"], "success")
        self.assertEqual(res["transaction_id"], "TXN_777")
        self.assertEqual(res["processed_amount"], 500.0)
        self.assertEqual(res["processing_fee"], 0.5)
        self.assertEqual(res["net_amount"], 499.5)
        self.assertTrue(res["confirmation_number"].startswith("CONF_"))

        # Verify record exists in SQLite database
        persisted = self.db_manager.get_settlement("TXN_777")
        self.assertIsNotNone(persisted)
        self.assertEqual(persisted["transaction_id"], "TXN_777")
        self.assertEqual(persisted["amount"], "500.0")

    def test_idempotency_duplicate_transaction(self):
        payload = {"transaction_id": "TXN_DUP_01", "amount": 100.0, "currency": "USD"}

        # First attempt -> success
        res1 = self.processor.process_settlement(self.client, payload)
        self.assertEqual(res1["status"], "success")

        # Second attempt with same ID -> duplicate detected
        res2 = self.processor.process_settlement(self.client, payload)
        self.assertEqual(res2["status"], "duplicate")
        self.assertIn("already settled", res2["message"])
        self.assertEqual(res2["confirmation_number"], res1["confirmation_number"])

    def test_negative_and_zero_amount_rejection(self):
        res_neg = self.processor.process_settlement(self.client, {"transaction_id": "T_NEG", "amount": -50.0})
        self.assertEqual(res_neg["status"], "error")
        self.assertIn("strictly greater than zero", res_neg["message"])

        res_zero = self.processor.process_settlement(self.client, {"transaction_id": "T_ZERO", "amount": 0.0})
        self.assertEqual(res_zero["status"], "error")

    def test_process_settlement_missing_fields(self):
        res = self.processor.process_settlement(self.client, {"transaction_id": "TXN_1"})
        self.assertEqual(res["status"], "error")
        self.assertIn("Missing required fields", res["message"])

    def test_process_configuration_and_persistence(self):
        payload = {
            "client_id": self.client.client_id,
            "parameters": {"terminal_id": "TERM_09", "batch_limit": 50}
        }
        res = self.processor.process_configuration(self.client, payload)

        self.assertEqual(res["status"], "success")
        self.assertEqual(self.client.config["terminal_id"], "TERM_09")

        stats = self.processor.get_statistics()
        self.assertEqual(stats["total_configurations"], 1)

    def test_process_update_and_persistence(self):
        payload = {
            "update_type": "status_check",
            "payload": {"battery": 95, "paper_roll": "ok"}
        }
        res = self.processor.process_update(self.client, payload)

        self.assertEqual(res["status"], "success")
        self.assertEqual(res["update_type"], "status_check")

        stats = self.processor.get_statistics()
        self.assertEqual(stats["total_updates"], 1)

    def test_process_heartbeat(self):
        old_heartbeat = self.client.last_heartbeat
        time.sleep(0.01)
        res = self.processor.process_heartbeat(self.client, {})

        self.assertEqual(res["status"], "alive")
        self.assertGreater(self.client.last_heartbeat, old_heartbeat)

    def test_client_is_alive(self):
        self.assertTrue(self.client.is_alive(timeout_seconds=60))
        from datetime import datetime, timedelta
        self.client.last_heartbeat = datetime.now() - timedelta(seconds=200)
        self.assertFalse(self.client.is_alive(timeout_seconds=120))


class TestFlaskAPI(unittest.TestCase):
    """Integration & route tests for Flask REST API in app.py"""

    def setUp(self):
        app.config['TESTING'] = True
        self.client = app.test_client()

    def test_home_page(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"POS Server-Client API Interface", response.data)

    def test_dashboard_page(self):
        response = self.client.get('/dashboard')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"POS Server-Client Dashboard", response.data)

    def test_get_status_endpoint(self):
        response = self.client.get('/api/status')
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertIn("status", data)
        self.assertEqual(data["status"], "running")
        self.assertIn("active_clients", data)
        self.assertIn("total_clients", data)
        self.assertIn("message_history_count", data)

    def test_get_clients_list(self):
        response = self.client.get('/api/clients')
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertIn("clients", data)
        self.assertIsInstance(data["clients"], list)

    def test_create_client_missing_fields(self):
        response = self.client.post('/api/clients', json={"client_id": "bad_client"})
        self.assertEqual(response.status_code, 400)
        data = response.get_json()
        self.assertIn("error", data)

    def test_get_nonexistent_client(self):
        response = self.client.get('/api/clients/non_existent_client_xyz')
        self.assertEqual(response.status_code, 404)
        data = response.get_json()
        self.assertEqual(data["error"], "Client not found")

    def test_delete_nonexistent_client(self):
        response = self.client.delete('/api/clients/non_existent_client_xyz')
        self.assertEqual(response.status_code, 404)

    def test_send_message_missing_type(self):
        response = self.client.post('/api/clients/demo_client/messages', json={"data": {}})
        self.assertEqual(response.status_code, 400)
        data = response.get_json()
        self.assertIn("Missing message type", data["error"])

    def test_get_messages(self):
        response = self.client.get('/api/messages?limit=10')
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertIn("messages", data)
        self.assertIn("count", data)


class TestSocketIntegration(unittest.TestCase):
    """End-to-end integration test: Server and Client communicating over TCP socket"""

    @classmethod
    def setUpClass(cls):
        cls.test_db_path = f"test_integ_{int(time.time() * 1000)}.db"
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(('127.0.0.1', 0))
            cls.test_port = s.getsockname()[1]

        cls.server = Server(host='127.0.0.1', port=cls.test_port, db_path=cls.test_db_path)
        cls.server_thread = threading.Thread(target=cls.server.start, daemon=True)
        cls.server_thread.start()
        time.sleep(0.5)

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        if os.path.exists(cls.test_db_path):
            try:
                os.remove(cls.test_db_path)
            except Exception:
                pass

    def test_client_connect_and_exchange_messages(self):
        client = ServerClient(host='127.0.0.1', port=self.test_port, timeout=5)
        connected = client.connect()
        self.assertTrue(connected, "Client should successfully connect to server")

        try:
            # 1. Test Settlement Message via send_and_receive
            resp_settlement = client.send_and_receive(
                ClientMessageType.SETTLEMENT,
                {
                    "transaction_id": "TX_INT_001",
                    "amount": 250.0,
                    "currency": "USD"
                }
            )
            self.assertIsNotNone(resp_settlement)
            self.assertEqual(resp_settlement.get("type"), "response")
            data_settlement = resp_settlement.get("data", {})
            self.assertEqual(data_settlement.get("status"), "success")
            self.assertEqual(data_settlement.get("transaction_id"), "TX_INT_001")
            self.assertEqual(data_settlement.get("processed_amount"), 250.0)
            self.assertEqual(data_settlement.get("processing_fee"), 0.25)
            self.assertEqual(data_settlement.get("net_amount"), 249.75)

            # 2. Test Configuration Message
            config_params = {"pos_mode": "online", "auto_settle": True}
            resp_config = client.send_and_receive(
                ClientMessageType.CONFIGURATION,
                {"parameters": config_params}
            )
            self.assertIsNotNone(resp_config)
            self.assertEqual(resp_config.get("type"), "response")
            data_config = resp_config.get("data", {})
            self.assertEqual(data_config.get("status"), "success")
            self.assertEqual(data_config.get("applied_config"), config_params)

            # 3. Test Update Message
            resp_update = client.send_and_receive(
                ClientMessageType.UPDATE,
                {"update_type": "firmware_check", "payload": {"ver": "1.2.3"}}
            )
            self.assertIsNotNone(resp_update)
            self.assertEqual(resp_update.get("type"), "response")
            data_update = resp_update.get("data", {})
            self.assertEqual(data_update.get("status"), "success")

            # 4. Test Heartbeat Message
            hb_success = client.send_heartbeat()
            self.assertTrue(hb_success)

        finally:
            client.disconnect()


if __name__ == '__main__':
    unittest.main(verbosity=2)
