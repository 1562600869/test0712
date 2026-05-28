#!/usr/bin/env python3
import json
import sqlite3
import threading
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import os

DB_PATH = 'guild.db'
db_lock = threading.Lock()

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id TEXT NOT NULL UNIQUE,
            join_date TEXT NOT NULL,
            position TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            total_points INTEGER NOT NULL DEFAULT 0
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            points INTEGER NOT NULL,
            deadline TEXT NOT NULL,
            week_number INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS task_submissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL,
            member_id INTEGER NOT NULL,
            submitted_at TEXT NOT NULL,
            FOREIGN KEY (task_id) REFERENCES tasks (id),
            FOREIGN KEY (member_id) REFERENCES members (id),
            UNIQUE(task_id, member_id)
        )
    ''')
    
    conn.commit()
    conn.close()

class RequestHandler(BaseHTTPRequestHandler):
    def send_json(self, data, status=200):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, PUT, DELETE, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode())

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, PUT, DELETE, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        
        if path == '/' or path == '/index.html':
            self.serve_static('index.html')
            return
        
        if path == '/api/members':
            self.get_members()
        elif path == '/api/tasks':
            self.get_tasks()
        elif path == '/api/leaderboard':
            self.get_leaderboard()
        elif path == '/api/task-completion':
            self.get_task_completion()
        elif path == '/api/submissions':
            self.get_submissions()
        else:
            self.send_json({'error': 'Not found'}, 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        
        content_length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(content_length)
        data = json.loads(body) if body else {}
        
        if path == '/api/members':
            self.add_member(data)
        elif path == '/api/tasks':
            self.add_task(data)
        elif path == '/api/submissions':
            self.submit_task(data)
        else:
            self.send_json({'error': 'Not found'}, 404)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = parsed.path
        
        if path.startswith('/api/members/'):
            member_id = path.split('/')[-1]
            self.remove_member(member_id)
        else:
            self.send_json({'error': 'Not found'}, 404)

    def serve_static(self, filename):
        if os.path.exists(filename):
            with open(filename, 'r', encoding='utf-8') as f:
                content = f.read()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(content.encode('utf-8'))
        else:
            self.send_response(404)
            self.end_headers()

    def get_members(self):
        with db_lock:
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM members ORDER BY status DESC, join_date DESC')
            members = [dict(row) for row in cursor.fetchall()]
            conn.close()
        self.send_json(members)

    def add_member(self, data):
        required = ['game_id', 'join_date', 'position']
        if not all(k in data for k in required):
            self.send_json({'error': 'Missing required fields'}, 400)
            return
        
        valid_positions = ['会长', '副会长', '精英', '普通成员']
        if data['position'] not in valid_positions:
            self.send_json({'error': 'Invalid position, must be one of: ' + '/'.join(valid_positions)}, 400)
            return
        
        try:
            with db_lock:
                conn = get_db_connection()
                cursor = conn.cursor()
                cursor.execute(
                    'INSERT INTO members (game_id, join_date, position) VALUES (?, ?, ?)',
                    (data['game_id'], data['join_date'], data['position'])
                )
                conn.commit()
                member_id = cursor.lastrowid
                conn.close()
            self.send_json({'id': member_id, 'message': 'Member added successfully'})
        except sqlite3.IntegrityError:
            self.send_json({'error': 'Game ID already exists'}, 400)

    def remove_member(self, member_id):
        with db_lock:
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute(
                'UPDATE members SET status = "removed" WHERE id = ?',
                (member_id,)
            )
            conn.commit()
            conn.close()
        self.send_json({'message': 'Member removed successfully'})

    def get_tasks(self):
        with db_lock:
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM tasks ORDER BY deadline DESC')
            tasks = [dict(row) for row in cursor.fetchall()]
            conn.close()
        self.send_json(tasks)

    def add_task(self, data):
        required = ['name', 'points', 'deadline', 'week_number']
        if not all(k in data for k in required):
            self.send_json({'error': 'Missing required fields'}, 400)
            return
        
        with db_lock:
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute(
                'INSERT INTO tasks (name, points, deadline, week_number, created_at) VALUES (?, ?, ?, ?, ?)',
                (data['name'], data['points'], data['deadline'], data['week_number'], datetime.now().isoformat())
            )
            conn.commit()
            task_id = cursor.lastrowid
            conn.close()
        self.send_json({'id': task_id, 'message': 'Task added successfully'})

    def submit_task(self, data):
        required = ['task_id', 'member_id']
        if not all(k in data for k in required):
            self.send_json({'error': 'Missing required fields'}, 400)
            return
        
        with db_lock:
            conn = get_db_connection()
            cursor = conn.cursor()
            
            cursor.execute('SELECT deadline, points FROM tasks WHERE id = ?', (data['task_id'],))
            task = cursor.fetchone()
            if not task:
                conn.close()
                self.send_json({'error': 'Task not found'}, 404)
                return
            
            deadline = datetime.fromisoformat(task['deadline'])
            if datetime.now() > deadline:
                conn.close()
                self.send_json({'error': 'Task deadline has passed'}, 400)
                return
            
            cursor.execute('SELECT status FROM members WHERE id = ?', (data['member_id'],))
            member = cursor.fetchone()
            if not member or member['status'] != 'active':
                conn.close()
                self.send_json({'error': 'Member not found or not active'}, 404)
                return
            
            try:
                cursor.execute(
                    'INSERT INTO task_submissions (task_id, member_id, submitted_at) VALUES (?, ?, ?)',
                    (data['task_id'], data['member_id'], datetime.now().isoformat())
                )
                cursor.execute(
                    'UPDATE members SET total_points = total_points + ? WHERE id = ?',
                    (task['points'], data['member_id'])
                )
                conn.commit()
                conn.close()
                self.send_json({'message': 'Task submitted successfully'})
            except sqlite3.IntegrityError:
                conn.close()
                self.send_json({'error': 'Task already submitted by this member'}, 400)

    def get_submissions(self):
        with db_lock:
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute('''
                SELECT ts.*, m.game_id, t.name as task_name
                FROM task_submissions ts
                JOIN members m ON ts.member_id = m.id
                JOIN tasks t ON ts.task_id = t.id
                ORDER BY ts.submitted_at DESC
            ''')
            submissions = [dict(row) for row in cursor.fetchall()]
            conn.close()
        self.send_json(submissions)

    def get_leaderboard(self):
        with db_lock:
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute('''
                SELECT id, game_id, total_points, position, status
                FROM members
                WHERE status = 'active'
                ORDER BY total_points DESC
            ''')
            leaderboard = [dict(row) for row in cursor.fetchall()]
            conn.close()
        self.send_json(leaderboard)

    def get_task_completion(self):
        with db_lock:
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute('''
                SELECT t.id, t.name, t.points, t.deadline, t.week_number,
                       COUNT(ts.id) as completion_count
                FROM tasks t
                LEFT JOIN task_submissions ts ON t.id = ts.task_id
                GROUP BY t.id
                ORDER BY t.deadline DESC
            ''')
            completion = [dict(row) for row in cursor.fetchall()]
            conn.close()
        self.send_json(completion)

if __name__ == '__main__':
    init_db()
    server = HTTPServer(('localhost', 8000), RequestHandler)
    print('Server running at http://localhost:8000')
    print('Press Ctrl+C to stop')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nServer stopped')
        server.server_close()
