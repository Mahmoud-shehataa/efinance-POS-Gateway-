#!/usr/bin/env python3
"""
Flask API Interface & Dashboard for POS Server-Client Communication Project
Styled according to the eFinance Corporate Design System:
- Palette: eFinance Navy (#002B66), Brand Crimson Red (#E31B23), Soft Gray Canvas (#EDF1F5)
- Typography: Clean corporate neo-grotesque sans-serif
- Outlined red iconography & structured UX forms
"""

from flask import Flask, request, jsonify, render_template_string, send_from_directory
from flask_cors import CORS
import json
import logging
import threading
import time
import os
from datetime import datetime
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, asdict

# Import client classes
try:
    from client import ServerClient, MessageType, MessageHandler
except ImportError:
    from clien import ServerClient, MessageType, MessageHandler

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Flask app setup
app = Flask(__name__)
CORS(app, resources={r"/api/*": {"origins": "*"}})
app.config['JSON_SORT_KEYS'] = False


@dataclass
class ClientInfo:
    """Information about a connected client"""
    client_id: str
    host: str
    port: int
    status: str
    connected_at: str
    last_activity: str
    message_count: int


class APIClientManager:
    """Manages client connections and tracks message history with response handling"""

    def __init__(self):
        self.clients: Dict[str, ServerClient] = {}
        self.client_info: Dict[str, ClientInfo] = {}
        self.message_history: List[Dict[str, Any]] = []
        self.lock = threading.Lock()

    def create_client(self, client_id: str, host: str, port: int) -> bool:
        """Create a new client connection"""
        try:
            with self.lock:
                if client_id in self.clients and self.clients[client_id].connected:
                    return False

                client = ServerClient(host, port)
                if client.connect():
                    self.clients[client_id] = client
                    self.client_info[client_id] = ClientInfo(
                        client_id=client_id,
                        host=host,
                        port=port,
                        status="connected",
                        connected_at=datetime.now().isoformat(),
                        last_activity=datetime.now().isoformat(),
                        message_count=0
                    )
                    client.start_heartbeat()
                    return True
                return False
        except Exception as e:
            logger.error(f"Failed to create client {client_id}: {e}")
            return False

    def disconnect_client(self, client_id: str) -> bool:
        """Disconnect a client safely"""
        try:
            with self.lock:
                if client_id in self.clients:
                    self.clients[client_id].disconnect()
                    del self.clients[client_id]

                    if client_id in self.client_info:
                        self.client_info[client_id].status = "disconnected"
                    return True
                return False
        except Exception as e:
            logger.error(f"Failed to disconnect client {client_id}: {e}")
            return False

    def send_message(self, client_id: str, message_type: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Send a message through a client and wait for the server's real response"""
        try:
            with self.lock:
                if client_id not in self.clients:
                    return None
                client = self.clients[client_id]

            m_type = None
            for mt in MessageType:
                if mt.value == message_type.lower():
                    m_type = mt
                    break

            if not m_type:
                logger.error(f"Unsupported message type: {message_type}")
                return None

            payload = dict(data)
            if m_type == MessageType.SETTLEMENT:
                if "transaction_id" not in payload:
                    payload["transaction_id"] = f"TXN_{int(time.time() * 1000)}"
                if "amount" not in payload:
                    payload["amount"] = 0.0
                if "currency" not in payload:
                    payload["currency"] = "USD"
            elif m_type == MessageType.CONFIGURATION:
                if "parameters" not in payload:
                    payload = {"parameters": data}
            elif m_type == MessageType.UPDATE:
                if "update_type" not in payload:
                    payload = {"update_type": "general", "payload": data}
            elif m_type == MessageType.HEARTBEAT:
                payload = {"status": "alive", "uptime": time.time()}

            response = client.send_and_receive(m_type, payload)
            success = response is not None and response.get("type") != "error"

            with self.lock:
                if client_id in self.client_info:
                    self.client_info[client_id].last_activity = datetime.now().isoformat()
                    self.client_info[client_id].message_count += 1

                self.message_history.append({
                    "client_id": client_id,
                    "message_type": message_type,
                    "request_data": payload,
                    "response": response,
                    "timestamp": datetime.now().isoformat(),
                    "success": success
                })

                if len(self.message_history) > 1000:
                    self.message_history = self.message_history[-1000:]

            return response
        except Exception as e:
            logger.error(f"Failed to send message from client {client_id}: {e}")
            return None

    def get_client_list(self) -> List[Dict[str, Any]]:
        with self.lock:
            return [asdict(info) for info in self.client_info.values()]

    def get_client_info(self, client_id: str) -> Optional[Dict[str, Any]]:
        with self.lock:
            if client_id in self.client_info:
                return asdict(self.client_info[client_id])
            return None

    def get_message_history(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self.lock:
            return self.message_history[-limit:]


# Global client manager
client_manager = APIClientManager()


# API Routes
@app.route('/logo.png')
def serve_logo():
    """Serve the official project logo"""
    return send_from_directory('static', 'logo.png')


@app.route('/')
def home():
    """Developer API Portal styled with eFinance Brand Identity"""
    return render_template_string("""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>POS Server-Client API Interface</title>
        <link rel="icon" type="image/png" href="/logo.png">
        <link rel="preconnect" href="https://fonts.googleapis.com">
        <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
        <link href="https://fonts.googleapis.com/css2?family=Segoe+UI:wght@400;600;700&family=Fira+Code:wght@400;500&display=swap" rel="stylesheet">
        <style>
            :root {
                --efinance-navy: #002B66;
                --efinance-navy-dark: #001C44;
                --efinance-red: #E31B23;
                --efinance-red-hover: #C5141B;
                --efinance-bg: #EDF1F5;
                --efinance-surface: #FFFFFF;
                --efinance-border: #D8DFE8;
                --text-title: #002B66;
                --text-heading: #1A202C;
                --text-body: #4A5568;
                --text-muted: #718096;
                --radius: 6px;
            }
            * { box-sizing: border-box; margin: 0; padding: 0; }
            body {
                font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, Roboto, sans-serif;
                background-color: var(--efinance-bg);
                color: var(--text-body);
                line-height: 1.6;
                padding: 40px 20px;
            }
            .container { max-width: 960px; margin: 0 auto; }
            .header {
                display: flex;
                justify-content: space-between;
                align-items: center;
                background: var(--efinance-surface);
                padding: 24px 32px;
                border-radius: var(--radius);
                border: 1px solid var(--efinance-border);
                margin-bottom: 24px;
            }
            .brand-h1 {
                font-size: 24px;
                font-weight: 700;
                color: var(--efinance-navy);
                display: flex;
                align-items: center;
                gap: 12px;
                letter-spacing: -0.3px;
            }
            .brand-h1 span.accent { color: var(--efinance-red); }
            .brand-sub { color: var(--text-muted); font-size: 14px; margin-top: 4px; }
            .btn-cta {
                display: inline-flex;
                align-items: center;
                gap: 8px;
                padding: 10px 20px;
                background: var(--efinance-red);
                color: #FFFFFF;
                text-decoration: none;
                border-radius: 4px;
                font-weight: 700;
                font-size: 13px;
                letter-spacing: 0.5px;
                text-transform: uppercase;
                transition: background 0.15s ease-in-out;
            }
            .btn-cta:hover { background: var(--efinance-red-hover); }
            .card {
                background: var(--efinance-surface);
                border: 1px solid var(--efinance-border);
                border-radius: var(--radius);
                padding: 20px 24px;
                margin-bottom: 16px;
            }
            .endpoint-header {
                display: flex;
                align-items: center;
                gap: 12px;
                font-family: 'Fira Code', monospace;
                font-size: 14px;
            }
            .method {
                padding: 3px 8px;
                border-radius: 4px;
                font-weight: 700;
                font-size: 12px;
                letter-spacing: 0.5px;
            }
            .method.get { background: #EBF1F8; color: var(--efinance-navy); }
            .method.post { background: #FDE8E9; color: var(--efinance-red); }
            .method.delete { background: #FFF1F2; color: #BE123C; }
            .path { font-weight: 600; color: var(--text-heading); }
            .endpoint-desc { margin: 8px 0 12px 0; color: var(--text-body); font-size: 14px; }
            pre {
                background: var(--efinance-navy-dark);
                color: #F8FAFC;
                padding: 12px 16px;
                border-radius: 4px;
                font-family: 'Fira Code', monospace;
                font-size: 13px;
                overflow-x: auto;
            }
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <div style="display: flex; align-items: center; gap: 20px;">
                    <img src="/logo.png" alt="eFinance Logo" style="height: 48px; width: auto; object-fit: contain;">
                    <div>
                        <h1 class="brand-h1" style="font-size: 22px;">
                            POS Gateway <span class="accent">&bull; API Portal</span>
                        </h1>
                        <p class="brand-sub">POS Server-Client API Interface &bull; Real-time Digital Gateway Documentation</p>
                    </div>
                </div>
                <a href="/dashboard" class="btn-cta">
                    Open Dashboard &rsaquo;
                </a>
            </div>

            <div class="card">
                <div class="endpoint-header">
                    <span class="method get">GET</span>
                    <span class="path">/api/status</span>
                </div>
                <p class="endpoint-desc">Retrieves active gateway health, online terminal leasing status, and transaction totals.</p>
            </div>

            <div class="card">
                <div class="endpoint-header">
                    <span class="method get">GET</span>
                    <span class="path">/api/clients</span>
                </div>
                <p class="endpoint-desc">Fetches registry of all connected virtual and physical POS terminals.</p>
            </div>

            <div class="card">
                <div class="endpoint-header">
                    <span class="method post">POST</span>
                    <span class="path">/api/clients</span>
                </div>
                <p class="endpoint-desc">Initializes a new live TCP socket session to the eFinance POS settlement host.</p>
                <pre>{"client_id": "terminal_01", "host": "127.0.0.1", "port": 8080}</pre>
            </div>

            <div class="card">
                <div class="endpoint-header">
                    <span class="method delete">DELETE</span>
                    <span class="path">/api/clients/{client_id}</span>
                </div>
                <p class="endpoint-desc">Gracefully closes socket connection and terminates background keep-alive heartbeats.</p>
            </div>

            <div class="card">
                <div class="endpoint-header">
                    <span class="method post">POST</span>
                    <span class="path">/api/clients/{client_id}/messages</span>
                </div>
                <p class="endpoint-desc">Processes financial settlements with Decimal precision, idempotent deduplication, and returns bank approval confirmation.</p>
                <pre>{"type": "settlement", "data": {"transaction_id": "TXN_7001", "amount": 250.75, "currency": "USD"}}</pre>
            </div>

            <div class="card">
                <div class="endpoint-header">
                    <span class="method get">GET</span>
                    <span class="path">/api/messages</span>
                </div>
                <p class="endpoint-desc">Streams persistent transaction audit receipts and settlement confirmations.</p>
            </div>
        </div>
    </body>
    </html>
    """)


@app.route('/api/status')
def api_status():
    """Get API status and overview"""
    clients = client_manager.get_client_list()
    active_clients = len([c for c in clients if c['status'] == 'connected'])

    return jsonify({
        "status": "running",
        "timestamp": datetime.now().isoformat(),
        "total_clients": len(clients),
        "active_clients": active_clients,
        "message_history_count": len(client_manager.message_history)
    })


@app.route('/api/clients', methods=['GET', 'POST'])
def clients():
    """Handle client operations"""
    if request.method == 'GET':
        return jsonify({
            "clients": client_manager.get_client_list()
        })

    elif request.method == 'POST':
        data = request.get_json()

        if not data or not all(k in data for k in ['client_id', 'host', 'port']):
            return jsonify({
                "error": "Missing required fields: client_id, host, port"
            }), 400

        client_id = data['client_id']
        host = data['host']
        try:
            port = int(data['port'])
        except (ValueError, TypeError):
            return jsonify({"error": "Port must be an integer"}), 400

        if client_manager.create_client(client_id, host, port):
            return jsonify({
                "message": f"Client {client_id} created successfully",
                "client_info": client_manager.get_client_info(client_id)
            }), 201
        else:
            return jsonify({
                "error": f"Failed to connect client {client_id} to {host}:{port}"
            }), 400


@app.route('/api/clients/<client_id>', methods=['GET', 'DELETE'])
def client_operations(client_id):
    """Handle individual client operations"""
    if request.method == 'GET':
        client_info = client_manager.get_client_info(client_id)
        if client_info:
            return jsonify(client_info)
        else:
            return jsonify({"error": "Client not found"}), 404

    elif request.method == 'DELETE':
        if client_manager.disconnect_client(client_id):
            return jsonify({"message": f"Client {client_id} disconnected"})
        else:
            return jsonify({"error": "Client not found or already disconnected"}), 404


@app.route('/api/clients/<client_id>/messages', methods=['POST'])
def send_message(client_id):
    """Send a message through a client and return server response"""
    data = request.get_json()

    if not data or 'type' not in data:
        return jsonify({"error": "Missing message type"}), 400

    message_type = data['type']
    message_data = data.get('data', {})

    server_response = client_manager.send_message(client_id, message_type, message_data)
    if server_response is not None:
        return jsonify({
            "message": "Message processed successfully",
            "client_id": client_id,
            "type": message_type,
            "timestamp": datetime.now().isoformat(),
            "server_response": server_response
        })
    else:
        return jsonify({
            "error": f"Failed to send message via client {client_id} or connection refused"
        }), 400


@app.route('/api/messages')
def get_messages():
    """Get message history"""
    limit = request.args.get('limit', 100, type=int)
    messages = client_manager.get_message_history(limit)

    return jsonify({
        "messages": messages,
        "count": len(messages)
    })


@app.route('/dashboard')
def dashboard():
    """eFinance Themed POS Gateway & Terminal Dashboard"""
    return render_template_string("""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>POS Server-Client Dashboard</title>
        <link rel="icon" type="image/png" href="/logo.png">
        <link rel="preconnect" href="https://fonts.googleapis.com">
        <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
        <link href="https://fonts.googleapis.com/css2?family=Segoe+UI:wght@400;600;700&family=Fira+Code:wght@400;500&display=swap" rel="stylesheet">
        <style>
            :root {
                /* eFinance Corporate Palette from brand guidelines */
                --efinance-navy: #002B66;
                --efinance-navy-dark: #001C44;
                --efinance-navy-light: #EBF1F8;
                --efinance-red: #E31B23;
                --efinance-red-hover: #C5141B;
                --efinance-red-light: #FDE8E9;
                
                /* Canvas & Card Surfaces */
                --bg: #EDF1F5;
                --surface: #FFFFFF;
                --border: #D8DFE8;
                --border-focus: #002B66;

                /* Typography */
                --text-title: #002B66;
                --text-heading: #1A202C;
                --text-body: #4A5568;
                --text-muted: #718096;
                --text-light: #A0AEC0;

                /* Functional Status Colors */
                --status-online: #10B981;
                --status-online-bg: #ECFDF5;
                --status-offline: #E31B23;
                --status-offline-bg: #FDE8E9;
                --status-warn: #D97706;
                --status-warn-bg: #FEF3C7;

                --radius: 6px;
                --radius-btn: 4px;
                --shadow: 0 1px 3px rgba(0, 43, 102, 0.05);
            }
            * { box-sizing: border-box; margin: 0; padding: 0; }
            body {
                font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, Roboto, sans-serif;
                background-color: var(--bg);
                color: var(--text-body);
                line-height: 1.5;
                -webkit-font-smoothing: antialiased;
            }
            .app-container {
                max-width: 1360px;
                margin: 0 auto;
                padding: 24px;
            }

            /* Header Navbar */
            .navbar {
                display: flex;
                justify-content: space-between;
                align-items: center;
                background: var(--surface);
                padding: 18px 28px;
                border-radius: var(--radius);
                border: 1px solid var(--border);
                box-shadow: var(--shadow);
                margin-bottom: 24px;
            }
            .brand-group {
                display: flex;
                align-items: center;
                gap: 16px;
                text-decoration: none;
            }
            .brand-tagline h1 {
                font-size: 20px;
                font-weight: 700;
                color: var(--text-title);
                letter-spacing: -0.3px;
            }
            .brand-tagline h1 span.brand-red { color: var(--efinance-red); }
            .brand-tagline p {
                font-size: 13px;
                color: var(--text-muted);
                margin-top: 2px;
            }
            .navbar-actions {
                display: flex;
                align-items: center;
                gap: 16px;
            }
            .host-pill {
                display: flex;
                align-items: center;
                gap: 8px;
                font-size: 13px;
                font-weight: 600;
                color: var(--text-title);
                padding: 6px 14px;
                background: var(--efinance-navy-light);
                border: 1px solid #D0DCEB;
                border-radius: 20px;
            }
            .pulse-dot {
                width: 8px;
                height: 8px;
                background-color: var(--status-online);
                border-radius: 50%;
                box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.7);
                animation: pulse 2s infinite;
            }
            @keyframes pulse {
                0% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.7); }
                70% { transform: scale(1); box-shadow: 0 0 0 6px rgba(16, 185, 129, 0); }
                100% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0); }
            }

            /* Metrics Row - Stylized like the 4 eFinance Pillars */
            .metrics-grid {
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
                gap: 16px;
                margin-bottom: 24px;
            }
            .metric-card {
                background: var(--surface);
                border: 1px solid var(--border);
                border-radius: var(--radius);
                padding: 20px 22px;
                box-shadow: var(--shadow);
                display: flex;
                align-items: center;
                gap: 18px;
            }
            .metric-icon-box {
                width: 52px;
                height: 52px;
                border-radius: 6px;
                background: var(--efinance-red-light);
                display: flex;
                align-items: center;
                justify-content: center;
                flex-shrink: 0;
            }
            .metric-val {
                font-size: 24px;
                font-weight: 700;
                color: var(--text-title);
                line-height: 1.2;
            }
            .metric-label {
                font-size: 13px;
                color: var(--text-muted);
                font-weight: 600;
                text-transform: uppercase;
                letter-spacing: 0.4px;
                margin-top: 2px;
            }

            /* Main Workspace Grid */
            .workspace-grid {
                display: grid;
                grid-template-columns: 430px 1fr;
                gap: 24px;
            }
            @media (max-width: 1080px) {
                .workspace-grid { grid-template-columns: 1fr; }
            }

            .panel {
                background: var(--surface);
                border: 1px solid var(--border);
                border-radius: var(--radius);
                box-shadow: var(--shadow);
                margin-bottom: 24px;
                overflow: hidden;
            }
            .panel-header {
                padding: 16px 22px;
                border-bottom: 1px solid var(--border);
                display: flex;
                justify-content: space-between;
                align-items: center;
                background: #FAFBFD;
            }
            .panel-title {
                display: flex;
                align-items: center;
                gap: 10px;
                font-size: 15px;
                font-weight: 700;
                color: var(--text-title);
                letter-spacing: -0.2px;
            }
            .panel-body { padding: 22px; }

            /* Form Elements */
            .form-row {
                display: flex;
                gap: 12px;
                margin-bottom: 16px;
            }
            .form-group {
                flex: 1;
                margin-bottom: 16px;
            }
            .form-group.last { margin-bottom: 0; }
            label {
                display: block;
                font-size: 13px;
                font-weight: 600;
                color: var(--text-heading);
                margin-bottom: 6px;
            }
            input, select, textarea {
                width: 100%;
                padding: 10px 14px;
                background: var(--surface);
                border: 1px solid var(--border);
                border-radius: var(--radius-btn);
                font-family: inherit;
                font-size: 14px;
                color: var(--text-heading);
                transition: border-color 0.15s ease-in-out;
            }
            input:focus, select:focus, textarea:focus {
                outline: none;
                border-color: var(--efinance-navy);
                box-shadow: 0 0 0 2px rgba(0, 43, 102, 0.1);
            }
            .input-prefix-wrapper {
                position: relative;
                display: flex;
                align-items: center;
            }
            .input-prefix {
                position: absolute;
                left: 12px;
                font-weight: 700;
                color: var(--text-muted);
            }
            .input-prefix-wrapper input { padding-left: 28px; }

            /* Buttons - Stylized with eFinance Red Primary & Clean Navy Outlines */
            .btn {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                gap: 8px;
                padding: 11px 18px;
                border-radius: var(--radius-btn);
                font-size: 13px;
                font-weight: 700;
                letter-spacing: 0.5px;
                text-transform: uppercase;
                cursor: pointer;
                border: 1px solid transparent;
                transition: all 0.15s ease-in-out;
            }
            .btn-primary {
                background: var(--efinance-red);
                color: #FFFFFF;
            }
            .btn-primary:hover {
                background: var(--efinance-red-hover);
            }
            .btn-outline {
                background: transparent;
                border-color: var(--border);
                color: var(--text-heading);
                font-weight: 600;
                text-transform: none;
            }
            .btn-outline:hover {
                background: var(--efinance-navy-light);
                border-color: var(--efinance-navy);
                color: var(--efinance-navy);
            }
            .btn-danger-outline {
                background: transparent;
                border-color: #FECDD3;
                color: var(--efinance-red);
                font-weight: 600;
                text-transform: none;
            }
            .btn-danger-outline:hover {
                background: var(--efinance-red-light);
                border-color: var(--efinance-red);
            }
            .btn-sm { padding: 6px 12px; font-size: 12px; }
            .w-full { width: 100%; }

            /* Client Device Cards */
            .client-card {
                background: #FAFBFD;
                border: 1px solid var(--border);
                border-radius: var(--radius);
                padding: 14px 16px;
                margin-bottom: 12px;
                transition: border-color 0.15s;
            }
            .client-card:hover { border-color: #B4C2D4; }
            .client-card-top {
                display: flex;
                justify-content: space-between;
                align-items: center;
                margin-bottom: 6px;
            }
            .client-id {
                font-weight: 700;
                font-size: 15px;
                color: var(--text-title);
                display: flex;
                align-items: center;
                gap: 8px;
            }
            .badge {
                padding: 3px 8px;
                border-radius: 4px;
                font-size: 11px;
                font-weight: 700;
                text-transform: uppercase;
                letter-spacing: 0.5px;
            }
            .badge-online { background: var(--status-online-bg); color: var(--status-online); }
            .badge-offline { background: var(--status-offline-bg); color: var(--status-offline); }
            .client-meta {
                font-size: 12px;
                color: var(--text-muted);
                margin-bottom: 12px;
                display: flex;
                gap: 16px;
            }
            .client-actions {
                display: flex;
                gap: 8px;
            }

            /* Operations Mode Tabs */
            .tabs-header {
                display: flex;
                gap: 4px;
                background: var(--efinance-navy-light);
                padding: 4px;
                border-radius: var(--radius);
                margin-bottom: 20px;
                border: 1px solid #D0DCEB;
            }
            .tab-btn {
                flex: 1;
                display: flex;
                align-items: center;
                justify-content: center;
                gap: 8px;
                padding: 8px 12px;
                border: none;
                background: transparent;
                border-radius: 4px;
                font-size: 13px;
                font-weight: 600;
                color: var(--text-muted);
                cursor: pointer;
                transition: all 0.15s;
            }
            .tab-btn.active {
                background: var(--surface);
                color: var(--efinance-navy);
                box-shadow: 0 1px 2px rgba(0, 43, 102, 0.08);
            }

            /* Receipt & History Feed */
            .history-feed {
                max-height: 460px;
                overflow-y: auto;
                padding-right: 4px;
            }
            .receipt-card {
                border: 1px solid var(--border);
                border-radius: var(--radius);
                background: var(--surface);
                padding: 16px;
                margin-bottom: 12px;
                box-shadow: var(--shadow);
            }
            .receipt-header {
                display: flex;
                justify-content: space-between;
                align-items: center;
                margin-bottom: 8px;
            }
            .receipt-title {
                font-size: 14px;
                font-weight: 700;
                color: var(--text-title);
                display: flex;
                align-items: center;
                gap: 8px;
            }
            .receipt-time {
                font-size: 12px;
                color: var(--text-muted);
            }
            .receipt-body {
                font-size: 13px;
                background: #FAFBFD;
                border: 1px solid #E2E8F0;
                border-radius: 4px;
                padding: 10px 14px;
                margin-top: 8px;
            }
            .receipt-row {
                display: flex;
                justify-content: space-between;
                margin-bottom: 5px;
            }
            .receipt-row:last-child { margin-bottom: 0; }
            .receipt-row.bold { font-weight: 700; color: var(--text-heading); }

            /* Modern Toast Notifications */
            #toastContainer {
                position: fixed;
                top: 24px;
                right: 24px;
                z-index: 9999;
                display: flex;
                flex-direction: column;
                gap: 10px;
            }
            .toast {
                display: flex;
                align-items: center;
                gap: 12px;
                min-width: 320px;
                padding: 14px 20px;
                border-radius: 6px;
                background: var(--efinance-navy-dark);
                color: #FFFFFF;
                box-shadow: 0 10px 15px -3px rgba(0, 43, 102, 0.2);
                font-size: 14px;
                font-weight: 600;
                border: 1px solid #1E3A8A;
                animation: slideIn 0.3s cubic-bezier(0.16, 1, 0.3, 1);
            }
            @keyframes slideIn {
                from { transform: translateX(100%); opacity: 0; }
                to { transform: translateX(0); opacity: 1; }
            }
            .empty-state {
                text-align: center;
                padding: 32px 16px;
                color: var(--text-muted);
                font-size: 14px;
            }
        </style>
    </head>
    <body>
        <div id="toastContainer"></div>

        <div class="app-container">
            <!-- Navbar Header -->
            <header class="navbar">
                <div class="brand-group">
                    <a href="/dashboard" style="display:flex; align-items:center; text-decoration:none;">
                        <img src="/logo.png" alt="eFinance Logo" style="height: 44px; width: auto; object-fit: contain;">
                    </a>
                    <div class="brand-tagline">
                        <h1>POS Gateway <span class="brand-red">&bull; Terminal Simulator</span></h1>
                        <p>POS Server-Client Dashboard &bull; Nationwide Digital Operations</p>
                    </div>
                </div>
                <div class="navbar-actions">
                    <div class="host-pill">
                        <span class="pulse-dot"></span>
                        <span id="gatewayStatus">Connecting to Host...</span>
                    </div>
                    <a href="/" class="btn btn-outline btn-sm">
                        API Docs
                    </a>
                </div>
            </header>

            <!-- Metrics Overview Styled after the 4 eFinance Pillars -->
            <div class="metrics-grid">
                <!-- Pillar 1: Economic / Cash to Digital Collections -->
                <div class="metric-card">
                    <div class="metric-icon-box">
                        <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#E31B23" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                            <circle cx="12" cy="12" r="10"/>
                            <path d="M16 8h-6a2 2 0 1 0 0 4h4a2 2 0 1 1 0 4H8"/>
                            <path d="M12 18V6"/>
                        </svg>
                    </div>
                    <div>
                        <div class="metric-val" id="metricTotalMessages">0</div>
                        <div class="metric-label">Digital Collections</div>
                    </div>
                </div>

                <!-- Pillar 2: Social / Financial Inclusion & Connected Devices -->
                <div class="metric-card">
                    <div class="metric-icon-box">
                        <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#E31B23" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                            <rect x="2" y="4" width="20" height="16" rx="2"/>
                            <line x1="2" y1="10" x2="22" y2="10"/>
                            <line x1="7" y1="15" x2="7.01" y2="15"/>
                            <line x1="12" y1="15" x2="17" y2="15"/>
                        </svg>
                    </div>
                    <div>
                        <div class="metric-val" id="metricActiveClients">0</div>
                        <div class="metric-label">Connected Terminals</div>
                    </div>
                </div>

                <!-- Pillar 3: Sustainable Operations / Port Gateway -->
                <div class="metric-card">
                    <div class="metric-icon-box">
                        <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#E31B23" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                            <rect x="2" y="2" width="20" height="8" rx="2" ry="2"/>
                            <rect x="2" y="14" width="20" height="8" rx="2" ry="2"/>
                            <line x1="6" y1="6" x2="6.01" y2="6"/>
                            <line x1="6" y1="18" x2="6.01" y2="18"/>
                        </svg>
                    </div>
                    <div>
                        <div class="metric-val" id="metricHostPort">8080</div>
                        <div class="metric-label">Host Socket Port</div>
                    </div>
                </div>

                <!-- Pillar 4: Leadership / Auto Heartbeat Keep-Alive -->
                <div class="metric-card">
                    <div class="metric-icon-box">
                        <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#E31B23" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                            <path d="M22 12h-4l-3 9L9 3l-3 9H2"/>
                        </svg>
                    </div>
                    <div>
                        <div class="metric-val">30s</div>
                        <div class="metric-label">Heartbeat Lease Interval</div>
                    </div>
                </div>
            </div>

            <!-- Workspace Columns -->
            <div class="workspace-grid">
                <!-- Left Column: Terminal Management -->
                <div class="workspace-col">
                    <!-- Connect Terminal Panel -->
                    <div class="panel">
                        <div class="panel-header">
                            <div class="panel-title">
                                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#E31B23" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                                    <circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="16"/><line x1="8" y1="12" x2="16" y2="12"/>
                                </svg>
                                Connect POS Terminal
                            </div>
                        </div>
                        <div class="panel-body">
                            <div class="form-group">
                                <label for="clientId">Terminal ID</label>
                                <div style="display:flex; gap:8px;">
                                    <input type="text" id="clientId" value="EFIN_TERM_01" placeholder="e.g. EFIN_TERM_01">
                                    <button class="btn btn-outline btn-sm" onclick="randomizeTerminalId()" title="Generate Random ID">
                                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>
                                    </button>
                                </div>
                            </div>
                            <div class="form-row">
                                <div class="form-group last">
                                    <label for="clientHost">Host Address</label>
                                    <input type="text" id="clientHost" value="127.0.0.1">
                                </div>
                                <div class="form-group last" style="max-width: 130px;">
                                    <label for="clientPort">Port</label>
                                    <input type="number" id="clientPort" value="8080">
                                </div>
                            </div>
                            <button class="btn btn-primary w-full" style="margin-top:16px;" onclick="createClient()">
                                Connect Terminal &rsaquo;
                            </button>
                        </div>
                    </div>

                    <!-- Active Terminals List -->
                    <div class="panel">
                        <div class="panel-header">
                            <div class="panel-title">
                                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#E31B23" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                                    <rect x="2" y="3" width="20" height="14" rx="2" ry="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/>
                                </svg>
                                Active Terminals
                            </div>
                            <button class="btn btn-outline btn-sm" onclick="refreshClients()">
                                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21.5 2v6h-6M2.5 22v-6h6M2 11.5a10 10 0 0 1 18.8-4.3M22 12.5a10 10 0 0 1-18.8 4.3"/></svg>
                            </button>
                        </div>
                        <div class="panel-body" id="clientsList">
                            <div class="empty-state">Loading registered terminals...</div>
                        </div>
                    </div>
                </div>

                <!-- Right Column: Transactions & Live Receipts -->
                <div class="workspace-col">
                    <!-- Operation Gateway -->
                    <div class="panel">
                        <div class="panel-header">
                            <div class="panel-title">
                                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#E31B23" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                                    <rect x="1" y="4" width="22" height="16" rx="2" ry="2"/><line x1="1" y1="10" x2="23" y2="10"/>
                                </svg>
                                Terminal Operations & Settlements
                            </div>
                        </div>
                        <div class="panel-body">
                            <div class="form-group">
                                <label for="messageClient">Target POS Terminal</label>
                                <select id="messageClient">
                                    <option value="">No Active Terminals Available</option>
                                </select>
                            </div>

                            <!-- Operation Tabs -->
                            <div class="tabs-header">
                                <button class="tab-btn active" onclick="setOpTab('settlement')">
                                    Settlement
                                </button>
                                <button class="tab-btn" onclick="setOpTab('configuration')">
                                    Configuration
                                </button>
                                <button class="tab-btn" onclick="setOpTab('update')">
                                    Telemetry
                                </button>
                                <button class="tab-btn" onclick="setOpTab('heartbeat')">
                                    Heartbeat
                                </button>
                                <button class="tab-btn" onclick="setOpTab('custom')">
                                    Raw JSON
                                </button>
                            </div>

                            <!-- Structured Settlement Form -->
                            <div id="formSettlement">
                                <div class="form-row">
                                    <div class="form-group">
                                        <label for="settleTxId">Transaction ID</label>
                                        <div style="display:flex; gap:6px;">
                                            <input type="text" id="settleTxId" value="TXN_1001">
                                            <button class="btn btn-outline btn-sm" onclick="randomizeTxnId()" title="Generate Random Transaction ID">
                                                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>
                                            </button>
                                        </div>
                                    </div>
                                    <div class="form-group">
                                        <label for="settleAmount">Amount</label>
                                        <div class="input-prefix-wrapper">
                                            <span class="input-prefix">$</span>
                                            <input type="number" id="settleAmount" step="0.01" value="250.00" placeholder="0.00">
                                        </div>
                                    </div>
                                    <div class="form-group" style="max-width: 110px;">
                                        <label for="settleCurrency">Currency</label>
                                        <select id="settleCurrency">
                                            <option value="USD">USD</option>
                                            <option value="EGP">EGP</option>
                                            <option value="EUR">EUR</option>
                                            <option value="GBP">GBP</option>
                                        </select>
                                    </div>
                                </div>
                            </div>

                            <!-- Structured Config Form -->
                            <div id="formConfiguration" style="display:none;">
                                <div class="form-row">
                                    <div class="form-group">
                                        <label for="cfgBatchLimit">Batch Transaction Limit</label>
                                        <input type="number" id="cfgBatchLimit" value="100">
                                    </div>
                                    <div class="form-group">
                                        <label for="cfgTimeout">Connection Timeout (sec)</label>
                                        <input type="number" id="cfgTimeout" value="30">
                                    </div>
                                </div>
                            </div>

                            <!-- Structured Update Form -->
                            <div id="formUpdate" style="display:none;">
                                <div class="form-row">
                                    <div class="form-group">
                                        <label for="updType">Telemetry Event Type</label>
                                        <input type="text" id="updType" value="status_report">
                                    </div>
                                    <div class="form-group">
                                        <label for="updFirmware">Firmware Version</label>
                                        <input type="text" id="updFirmware" value="v3.1.0">
                                    </div>
                                </div>
                            </div>

                            <!-- Heartbeat Form -->
                            <div id="formHeartbeat" style="display:none;">
                                <p style="font-size:13px; color:var(--text-muted); margin-bottom:12px;">
                                    Dispatches an instant keep-alive ping to verify socket connectivity and refresh the host lease.
                                </p>
                            </div>

                            <!-- Custom JSON Form -->
                            <div id="formCustom" style="display:none;">
                                <div class="form-group last">
                                    <label for="customJson">JSON Payload Data</label>
                                    <textarea id="customJson" rows="4" style="font-family:'Fira Code', monospace; font-size:13px;">{"transaction_id": "TXN_CUSTOM", "amount": 99.50}</textarea>
                                </div>
                            </div>

                            <button class="btn btn-primary w-full" style="margin-top:16px;" onclick="dispatchTransaction()">
                                Dispatch Settlement &rsaquo;
                            </button>
                        </div>
                    </div>

                    <!-- Live Audit Receipts Feed -->
                    <div class="panel">
                        <div class="panel-header">
                            <div class="panel-title">
                                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#E31B23" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                                    <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/>
                                </svg>
                                Digital Collections & Receipt Feed
                            </div>
                            <button class="btn btn-outline btn-sm" onclick="refreshMessages()">
                                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21.5 2v6h-6M2.5 22v-6h6M2 11.5a10 10 0 0 1 18.8-4.3M22 12.5a10 10 0 0 1-18.8 4.3"/></svg>
                                Refresh
                            </button>
                        </div>
                        <div class="panel-body">
                            <div class="history-feed" id="messagesFeed">
                                <div class="empty-state">No transaction receipts recorded yet.</div>
                            </div>
                        </div>
                    </div>
                </div>
            </div>
        </div>

        <script>
            let currentOpTab = 'settlement';

            function showToast(message, type = 'success') {
                const container = document.getElementById('toastContainer');
                const toast = document.createElement('div');
                toast.className = `toast`;
                
                let iconColor = '#10B981';
                if (type === 'error') iconColor = '#E31B23';
                if (type === 'warning') iconColor = '#D97706';

                toast.innerHTML = `
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="${iconColor}" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
                        ${type === 'success' ? '<polyline points="20 6 9 17 4 12"/>' : (type === 'error' ? '<circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/>' : '<circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>')}
                    </svg>
                    <span>${message}</span>
                `;
                container.appendChild(toast);

                setTimeout(() => {
                    toast.style.opacity = '0';
                    toast.style.transform = 'translateX(100%)';
                    toast.style.transition = 'all 0.3s ease';
                    setTimeout(() => toast.remove(), 300);
                }, 3500);
            }

            function randomizeTerminalId() {
                const rand = Math.floor(100 + Math.random() * 900);
                document.getElementById('clientId').value = `EFIN_TERM_${rand}`;
            }

            function randomizeTxnId() {
                const rand = Math.floor(1000 + Math.random() * 9000);
                document.getElementById('settleTxId').value = `TXN_${rand}`;
            }

            function setOpTab(tabName) {
                currentOpTab = tabName;
                document.querySelectorAll('.tab-btn').forEach(btn => btn.classList.remove('active'));
                event.currentTarget.classList.add('active');

                document.getElementById('formSettlement').style.display = tabName === 'settlement' ? 'block' : 'none';
                document.getElementById('formConfiguration').style.display = tabName === 'configuration' ? 'block' : 'none';
                document.getElementById('formUpdate').style.display = tabName === 'update' ? 'block' : 'none';
                document.getElementById('formHeartbeat').style.display = tabName === 'heartbeat' ? 'block' : 'none';
                document.getElementById('formCustom').style.display = tabName === 'custom' ? 'block' : 'none';
            }

            function refreshStatus() {
                fetch('/api/status')
                    .then(r => r.json())
                    .then(data => {
                        document.getElementById('gatewayStatus').innerText = `Gateway Online (${data.active_clients} Terminals Connected)`;
                        document.getElementById('metricActiveClients').innerText = `${data.active_clients} / ${data.total_clients}`;
                        document.getElementById('metricTotalMessages').innerText = data.message_history_count;
                    })
                    .catch(err => {
                        document.getElementById('gatewayStatus').innerText = 'Gateway Offline';
                    });
            }

            function refreshClients() {
                fetch('/api/clients')
                    .then(r => r.json())
                    .then(data => {
                        const list = document.getElementById('clientsList');
                        const selector = document.getElementById('messageClient');
                        const previousSelection = selector.value;

                        if (!data.clients || data.clients.length === 0) {
                            list.innerHTML = '<div class="empty-state">No terminals connected. Launch one above.</div>';
                            selector.innerHTML = '<option value="">No Active Terminals Available</option>';
                            return;
                        }

                        list.innerHTML = data.clients.map(c => `
                            <div class="client-card">
                                <div class="client-card-top">
                                    <div class="client-id">
                                        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#E31B23" stroke-width="2"><rect x="2" y="4" width="20" height="16" rx="2"/><line x1="2" y1="10" x2="22" y2="10"/></svg>
                                        ${c.client_id}
                                    </div>
                                    <span class="badge ${c.status === 'connected' ? 'badge-online' : 'badge-offline'}">
                                        ${c.status === 'connected' ? 'ONLINE' : 'OFFLINE'}
                                    </span>
                                </div>
                                <div class="client-meta">
                                    <span>${c.host}:${c.port}</span>
                                    <span>Processed: <strong>${c.message_count}</strong></span>
                                </div>
                                <div class="client-actions">
                                    ${c.status === 'connected' ? `
                                        <button class="btn btn-outline btn-sm" onclick="sendQuickPing('${c.client_id}')">
                                            Ping
                                        </button>
                                        <button class="btn btn-danger-outline btn-sm" onclick="disconnectClient('${c.client_id}')">
                                            Disconnect
                                        </button>
                                    ` : `
                                        <span style="font-size:12px; color:var(--text-light);">Disconnected</span>
                                    `}
                                </div>
                            </div>
                        `).join('');

                        const activeClients = data.clients.filter(c => c.status === 'connected');
                        if (activeClients.length > 0) {
                            selector.innerHTML = activeClients.map(c => `
                                <option value="${c.client_id}">${c.client_id} (${c.host}:${c.port})</option>
                            `).join('');
                            if (activeClients.some(c => c.client_id === previousSelection)) {
                                selector.value = previousSelection;
                            }
                        } else {
                            selector.innerHTML = '<option value="">No Active Terminals Available</option>';
                        }
                    })
                    .catch(err => console.error('Clients fetch error:', err));
            }

            function createClient() {
                const clientId = document.getElementById('clientId').value.trim();
                const host = document.getElementById('clientHost').value.trim();
                const port = parseInt(document.getElementById('clientPort').value.trim());

                if (!clientId || !host || isNaN(port)) {
                    showToast('Please specify valid Terminal ID, Host, and Port', 'warning');
                    return;
                }

                fetch('/api/clients', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({client_id: clientId, host: host, port: port})
                })
                .then(r => r.json())
                .then(res => {
                    if (res.error) {
                        showToast(res.error, 'error');
                    } else {
                        showToast(`Terminal ${clientId} connected successfully!`, 'success');
                        randomizeTerminalId();
                        refreshClients();
                        refreshStatus();
                    }
                })
                .catch(err => showToast('Failed to connect to POS Server host.', 'error'));
            }

            function disconnectClient(clientId) {
                fetch(`/api/clients/${clientId}`, {method: 'DELETE'})
                    .then(r => r.json())
                    .then(res => {
                        showToast(`Terminal ${clientId} disconnected.`, 'success');
                        refreshClients();
                        refreshStatus();
                    })
                    .catch(err => showToast('Disconnect request failed.', 'error'));
            }

            function sendQuickPing(clientId) {
                fetch(`/api/clients/${clientId}/messages`, {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({type: 'heartbeat', data: {}})
                })
                .then(r => r.json())
                .then(res => {
                    if (res.error) {
                        showToast(res.error, 'error');
                    } else {
                        showToast(`Heartbeat ACK verified for ${clientId}`, 'success');
                        refreshMessages();
                        refreshClients();
                    }
                });
            }

            function dispatchTransaction() {
                const clientId = document.getElementById('messageClient').value;
                if (!clientId) {
                    showToast('Please select an active terminal.', 'warning');
                    return;
                }

                let type = currentOpTab;
                let payload = {};

                if (type === 'settlement') {
                    const txId = document.getElementById('settleTxId').value.trim();
                    const amount = parseFloat(document.getElementById('settleAmount').value);
                    const curr = document.getElementById('settleCurrency').value;

                    if (!txId || isNaN(amount) || amount <= 0) {
                        showToast('Amount must be a valid positive number.', 'warning');
                        return;
                    }
                    payload = {transaction_id: txId, amount: amount, currency: curr};
                } else if (type === 'configuration') {
                    payload = {
                        parameters: {
                            batch_limit: parseInt(document.getElementById('cfgBatchLimit').value),
                            timeout: parseInt(document.getElementById('cfgTimeout').value)
                        }
                    };
                } else if (type === 'update') {
                    payload = {
                        update_type: document.getElementById('updType').value.trim(),
                        payload: {firmware: document.getElementById('updFirmware').value.trim()}
                    };
                } else if (type === 'heartbeat') {
                    payload = {status: 'alive'};
                } else if (type === 'custom') {
                    try {
                        payload = JSON.parse(document.getElementById('customJson').value);
                    } catch (e) {
                        showToast('Invalid JSON in Custom payload.', 'error');
                        return;
                    }
                    type = 'settlement';
                }

                fetch(`/api/clients/${clientId}/messages`, {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({type: type, data: payload})
                })
                .then(r => r.json())
                .then(res => {
                    if (res.error) {
                        showToast(res.error, 'error');
                    } else {
                        const status = res.server_response?.data?.status;
                        if (status === 'duplicate') {
                            showToast(`Idempotency Hit: Transaction was already settled!`, 'warning');
                        } else {
                            showToast(`Transaction approved by eFinance Host!`, 'success');
                            randomizeTxnId();
                        }
                        refreshMessages();
                        refreshClients();
                        refreshStatus();
                    }
                })
                .catch(err => showToast('Failed to dispatch transaction to terminal.', 'error'));
            }

            function refreshMessages() {
                fetch('/api/messages?limit=30')
                    .then(r => r.json())
                    .then(data => {
                        const feed = document.getElementById('messagesFeed');
                        if (!data.messages || data.messages.length === 0) {
                            feed.innerHTML = '<div class="empty-state">No transaction receipts recorded yet.</div>';
                            return;
                        }

                        feed.innerHTML = data.messages.slice().reverse().map(msg => {
                            const resData = msg.response?.data || {};
                            const status = resData.status || (msg.success ? 'success' : 'error');
                            let statusBadge = '<span class="badge badge-online">APPROVED</span>';
                            if (status === 'duplicate') {
                                statusBadge = '<span class="badge" style="background:var(--status-warn-bg); color:var(--status-warn);">DUPLICATE / REPLAY</span>';
                            } else if (!msg.success || status === 'error') {
                                statusBadge = '<span class="badge badge-offline">REJECTED</span>';
                            }

                            return `
                                <div class="receipt-card">
                                    <div class="receipt-header">
                                        <div class="receipt-title">
                                            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#E31B23" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>
                                            ${msg.client_id} &bull; ${msg.message_type.toUpperCase()}
                                        </div>
                                        <div class="receipt-time">${new Date(msg.timestamp).toLocaleTimeString()}</div>
                                    </div>

                                    <div class="receipt-body">
                                        ${resData.transaction_id ? `
                                            <div class="receipt-row bold">
                                                <span>Txn ID:</span>
                                                <span>${resData.transaction_id}</span>
                                            </div>
                                        ` : ''}
                                        ${resData.processed_amount !== undefined ? `
                                            <div class="receipt-row">
                                                <span>Gross Collection:</span>
                                                <span>$${parseFloat(resData.processed_amount).toFixed(2)}</span>
                                            </div>
                                            <div class="receipt-row">
                                                <span>Processing Fee (0.1%):</span>
                                                <span>$${parseFloat(resData.processing_fee).toFixed(2)}</span>
                                            </div>
                                            <div class="receipt-row bold">
                                                <span>Net Merchant Credit:</span>
                                                <span style="color:#10B981;">$${parseFloat(resData.net_amount).toFixed(2)}</span>
                                            </div>
                                        ` : ''}
                                        ${resData.confirmation_number ? `
                                            <div class="receipt-row" style="margin-top:4px; font-family:'Fira Code', monospace; font-size:12px;">
                                                <span>Approval Code:</span>
                                                <strong>${resData.confirmation_number}</strong>
                                            </div>
                                        ` : ''}
                                        <div class="receipt-row" style="margin-top:6px;">
                                            <span>Host Status:</span>
                                            <span>${statusBadge}</span>
                                        </div>
                                    </div>
                                </div>
                            `;
                        }).join('');
                    })
                    .catch(err => console.error('Messages fetch error:', err));
            }

            refreshStatus();
            refreshClients();
            refreshMessages();

            setInterval(() => {
                refreshStatus();
                refreshClients();
                refreshMessages();
            }, 6000);
        </script>
    </body>
    </html>
    """)


if __name__ == '__main__':
    is_debug = os.environ.get('FLASK_DEBUG', 'false').lower() == 'true'
    host = os.environ.get('FLASK_HOST', '127.0.0.1')
    port = int(os.environ.get('FLASK_PORT', 5000))

    print("🚀 Starting POS Flask API & Management Interface...")
    print(f"📋 API Documentation: http://{host}:{port}/")
    print(f"🎛️  Interactive Dashboard: http://{host}:{port}/dashboard")
    print("=" * 60)

    app.run(debug=is_debug, host=host, port=port)
