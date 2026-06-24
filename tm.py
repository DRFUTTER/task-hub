#!/usr/bin/env python3
import os
import sys
import json
import re
import argparse
import urllib.parse
import socket
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
import github_sync


WORKSPACE_DIR = "/home/daniel/task_management"
LEDGER_PATH = os.path.join(WORKSPACE_DIR, "task_ledger.md")
SESSION_FILE = os.path.join(WORKSPACE_DIR, ".current_session.json")

def get_current_month_journal_path():
    now = datetime.now()
    month_dir = os.path.join(WORKSPACE_DIR, "journal", now.strftime("%Y-%m"))
    os.makedirs(month_dir, exist_ok=True)
    return os.path.join(month_dir, f"{now.strftime('%Y_%m')}.md")

def get_weekday_name(dt):
    # Mapping to match English names used in journals
    weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    return weekdays[dt.weekday()]

def load_ledger_tasks():
    if not os.path.exists(LEDGER_PATH):
        print(f"Error: Ledger file not found at {LEDGER_PATH}", file=sys.stderr)
        return []
    
    with open(LEDGER_PATH, 'r', encoding='utf-8') as f:
        lines = f.readlines()
        
    tasks = []
    current_section = None
    
    for line in lines:
        if "2. Active" in line and line.startswith("###"):
            current_section = "Active Frogs"
        elif "3. Operational" in line and line.startswith("###"):
            current_section = "Operational Backlog"
        elif line.startswith("## ") and not line.startswith("## IV. Comprehensive"):
            current_section = None
            
        if current_section and "|" in line:
            parts = [p.strip() for p in line.split("|")]
            # Table row check: starts and ends with pipe, has enough fields
            if len(parts) >= 8 and parts[0] == "" and parts[-1] == "":
                cat = parts[1]
                name = parts[2]
                priority = parts[3]
                status = parts[4]
                est = parts[5]
                deadline = parts[6]
                notes = parts[7]
                
                # Filter headers and separators
                if cat == "Category" or cat.startswith("---") or cat.startswith(":---"):
                    continue
                
                # Clean up bolding or formatting
                name_clean = re.sub(r"\*\*|\*", "", name)
                
                # Parse estimate
                est_val = None
                try:
                    # extract float
                    est_match = re.search(r"([0-9.]+)", est)
                    if est_match:
                        est_val = float(est_match.group(1))
                except ValueError:
                    pass
                
                tasks.append({
                    "section": current_section,
                    "category": re.sub(r"\*\*|\*", "", cat),
                    "name": name_clean,
                    "priority": priority,
                    "status": status,
                    "est_str": est,
                    "est_val": est_val,
                    "deadline": deadline,
                    "notes": notes,
                    "raw_line": line
                })
    return tasks

def list_tasks(args=None):
    tasks = load_ledger_tasks()
    if not tasks:
        print("No active or backlog tasks found in ledger.")
        return
        
    print("\n--- ACTIVE FROGS (DEEP WORK) ---")
    frogs = [t for t in tasks if t["section"] == "Active Frogs"]
    for i, t in enumerate(frogs, 1):
        print(f"[{i}] {t['name']} (Est: {t['est_str']} | Pri: {t['priority']})")
        
    print("\n--- OPERATIONAL & LOGISTICS BACKLOG ---")
    backlog = [t for t in tasks if t["section"] == "Operational Backlog"]
    offset = len(frogs)
    for i, t in enumerate(backlog, offset + 1):
        print(f"[{i}] {t['name']} (Est: {t['est_str']} | Pri: {t['priority']})")
    print()

def start_task(args):
    target = args.task
    tasks = load_ledger_tasks()
    selected_task = None
    
    # Check if target is an index ID
    try:
        idx = int(target) - 1
        if 0 <= idx < len(tasks):
            selected_task = tasks[idx]
    except ValueError:
        # Search by name
        for t in tasks:
            if target.lower() in t["name"].lower():
                selected_task = t
                break
                
    if selected_task:
        task_name = selected_task["name"]
        category = selected_task["category"]
        est = selected_task["est_val"]
        priority = selected_task["priority"]
    else:
        # Custom task not in ledger
        task_name = target
        category = "Work"
        est = None
        priority = "—"
        
    session = {
        "task": task_name,
        "category": category,
        "est": est,
        "priority": priority,
        "start_time": datetime.now().isoformat()
    }
    
    with open(SESSION_FILE, 'w', encoding='utf-8') as f:
        json.dump(session, f, indent=2)
        
    print(f"Started tracking: '{task_name}' at {datetime.now().strftime('%H:%M:%S')}")

def get_status(args=None):
    if not os.path.exists(SESSION_FILE):
        print("No active tracking session. Use './tm start <task>' to begin.")
        return False
        
    with open(SESSION_FILE, 'r', encoding='utf-8') as f:
        session = json.load(f)
        
    start_time = datetime.fromisoformat(session["start_time"])
    elapsed = datetime.now() - start_time
    hours, remainder = divmod(elapsed.seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    
    print(f"Active Task: '{session['task']}'")
    print(f"Started at:  {start_time.strftime('%H:%M:%S')}")
    print(f"Elapsed:     {hours:02d}:{minutes:02d}:{seconds:02d} ({elapsed.total_seconds()/3600.0:.2f} hours)")
    return True

def init_day_in_journal():
    journal_path = get_current_month_journal_path()
    now = datetime.now()
    date_str = now.strftime("%Y-%m-%d")
    day_name = get_weekday_name(now)
    day_header = f"## {date_str} ({day_name})"
    
    # Read existing content
    content = ""
    if os.path.exists(journal_path):
        with open(journal_path, 'r', encoding='utf-8') as f:
            content = f.read()
    else:
        # Create monthly header
        month_name = now.strftime("%B %Y")
        content = f"# Journal — {month_name}\n**Baseline EER:** 0.45\n**Daily Boundaries:** 10:00 start | 12:00–13:00 lunch | 15:00–15:15 stress cycle | 18:45–19:00 shutdown ritual | 19:00 hard stop\n\n---\n\n"
        
    if day_header in content:
        return journal_path # Already initialized
        
    # Generate schedule based on April Trial Template rules
    # If Wednesday: T3 meeting
    meeting_block = ""
    if day_name == "Wednesday":
        meeting_block = "| 10:00–11:30  | T3 Meeting                                   | Work     | 1.5      | 🟠 High  | Fixed    |\n| 11:30–12:00  | T3 follow-up / action capture                | Work     | 0.5      | 🟡 Medium| Shallow  |\n"
    else:
        meeting_block = "| 10:00–11:00  | Admin block / planning                       | Work     | 1.0      | 🟡 Medium| Shallow  |\n| 11:00–12:00  | PR queue / documentation / setup             | Work     | 1.0      | 🟡 Medium| Shallow  |\n"
        
    template = f"""{day_header}
**ONE Thing:** TBD
**Energy:** —

### 🗓 Planned Schedule

| Time Block   | Task                                         | Category | Est. (h) | Priority | Type     |
|:-------------|:---------------------------------------------|:---------|:---------|:---------|:---------|
{meeting_block}| 12:00–13:00  | 🔒 Lunch / Recovery                          | —        | —        | —        | Fixed    |
| 13:00–15:00  | Deep Work Block 1                            | Work     | 2.0      | 🟠 High  | 🐸 Deep  |
| 15:00–15:15  | Short reset (walk / breathing / quick break) | Personal | 0.25     | —        | Recovery |
| 15:15–17:15  | Deep Work Block 2                            | Work     | 2.0      | 🟠 High  | 🐸 Deep  |
| 17:15–18:15  | Shallow / admin / spillover                  | Work     | 1.0      | 🟡 Medium| Shallow  |
| 18:15–18:45  | Full stress cycle / decompression            | Personal | 0.5      | —        | Recovery |
| 18:45–19:00  | 🔒 Shutdown Ritual                           | —        | —        | —        | Fixed    |

### ✅ Actuals

| Task | Est. (h) | Actual (h) | Δ | EER | Notes |
|:-----|:---------|:-----------|:--|:----|:------|
"""
    
    # Write back
    with open(journal_path, 'w', encoding='utf-8') as f:
        f.write(content + template + "\n---\n\n")
        
    print(f"Initialized daily entry for {date_str} ({day_name}) in {os.path.basename(journal_path)}")
    return journal_path

def stop_task(args):
    if not os.path.exists(SESSION_FILE):
        print("No active tracking session.", file=sys.stderr)
        return
        
    with open(SESSION_FILE, 'r', encoding='utf-8') as f:
        session = json.load(f)
        
    start_time = datetime.fromisoformat(session["start_time"])
    elapsed = datetime.now() - start_time
    
    # Determine actual hours
    if args.time is not None:
        act_hours = args.time
    else:
        # Default to elapsed time, rounded to 2 decimal places
        act_hours = round(elapsed.total_seconds() / 3600.0, 2)
        # Minimum time logged is 0.05h (3 mins) to prevent division by zero
        act_hours = max(act_hours, 0.05)
        
    notes = args.notes if args.notes else ""
    
    # Calculate EER and Delta
    est = session.get("est")
    if est is not None:
        delta = round(est - act_hours, 2)
        eer = round(est / act_hours, 2)
        delta_str = f"{delta:+.2f}"
        eer_str = f"{eer:.2f}"
        est_str = f"{est:.1f}"
    else:
        delta_str = "—"
        eer_str = "—"
        est_str = "—"
        
    task_name = session["task"]
    
    # Initialize today's journal entry
    journal_path = init_day_in_journal()
    
    # Read journal file
    with open(journal_path, 'r', encoding='utf-8') as f:
        lines = f.readlines()
        
    # Find today's section and the actuals table
    now = datetime.now()
    date_str = now.strftime("%Y-%m-%d")
    
    today_found = False
    actuals_table_index = -1
    
    for i, line in enumerate(lines):
        if line.startswith(f"## {date_str}"):
            today_found = True
        elif today_found and "### ✅ Actuals" in line:
            # Table starts a couple lines after this header
            # We look for the divider line like |:-----|:---------|
            for j in range(i+1, min(i+10, len(lines))):
                if "|:" in lines[j] or "| ---" in lines[j]:
                    actuals_table_index = j
                    break
            break
            
    if actuals_table_index != -1:
        # Insert row after the table header separator
        new_row = f"| {task_name} | {est_str} | {act_hours:.2f} | {delta_str} | {eer_str} | {notes} |\n"
        lines.insert(actuals_table_index + 1, new_row)
        
        with open(journal_path, 'w', encoding='utf-8') as f:
            f.writelines(lines)
            
        print(f"Logged to journal actuals: '{task_name}' ({act_hours:.2f}h)")
    else:
        print("Error: Could not locate today's Actuals table in the journal.", file=sys.stderr)
        
    # Cleanup session
    os.remove(SESSION_FILE)
    
    # Ask if completed to update ledger
    if args.done or input("Mark task as completed in ledger? (y/n): ").lower().startswith('y'):
        mark_task_completed(task_name)

def mark_task_completed(task_name):
    if not os.path.exists(LEDGER_PATH):
        return
        
    with open(LEDGER_PATH, 'r', encoding='utf-8') as f:
        lines = f.readlines()
        
    new_lines = []
    task_found = False
    completed_section_idx = -1
    
    # Regex to identify the task in a table row
    # e.g., | Work | LiDAR Voting Mechanism | ...
    task_pattern = re.compile(rf"\|\s*[^|]+\s*\|\s*{re.escape(task_name)}\s*\|")
    
    for i, line in enumerate(lines):
        if "1. Completed Items" in line and line.startswith("###"):
            completed_section_idx = len(new_lines)
            
        if "|" in line and task_pattern.search(line):
            # Found the task, skip it (remove from ledger tables)
            task_found = True
            print(f"Removed task '{task_name}' from active ledger backlog.")
            continue
            
        new_lines.append(line)
        
    if task_found and completed_section_idx != -1:
        # Append to Completed Items list
        date_str = datetime.now().strftime("%b %d")
        new_completed_item = f"- [x] **{task_name}** ({date_str})\n"
        
        # Insert after the header line (completed_section_idx + 1)
        new_lines.insert(completed_section_idx + 1, new_completed_item)
        
        with open(LEDGER_PATH, 'w', encoding='utf-8') as f:
            f.writelines(new_lines)
            
        print(f"Added '{task_name}' to Completed Items in ledger.")
    elif not task_found:
        print(f"Task '{task_name}' was not found in active ledger tables (logged as ad-hoc).")

def add_task(args):
    if not os.path.exists(LEDGER_PATH):
        print(f"Error: Ledger file not found at {LEDGER_PATH}", file=sys.stderr)
        return
        
    category = args.category
    name = args.name
    priority = args.priority
    est = f"{args.est:.1f}" if args.est else "—"
    deadline = args.deadline if args.deadline else "—"
    notes = args.notes if args.notes else "—"
    
    # Format priority emoji
    p_emoji = "🟢 Low"
    if "high" in priority.lower() or "orange" in priority.lower() or "🟠" in priority.lower():
        p_emoji = "🟠 High"
    elif "medium" in priority.lower() or "yellow" in priority.lower() or "🟡" in priority.lower():
        p_emoji = "🟡 Medium"
    elif "critical" in priority.lower() or "🔴" in priority.lower():
        p_emoji = "🔴 Critical"
        
    new_row = f"| **{category}** | {name} | {p_emoji} | Pending | {est} | {deadline} | {notes} |\n"
    
    with open(LEDGER_PATH, 'r', encoding='utf-8') as f:
        lines = f.readlines()
        
    # Find insertion point: insert under "Operational & Logistics Backlog" table
    insert_idx = -1
    found_backlog = False
    for i, line in enumerate(lines):
        if "3. Operational & Logistics Backlog" in line and line.startswith("###"):
            found_backlog = True
        elif found_backlog and line.startswith("|") and insert_idx == -1:
            # Skip header and divider
            for j in range(i+2, len(lines)):
                if not lines[j].strip() or not lines[j].startswith("|"):
                    insert_idx = j
                    break
            break
            
    if insert_idx != -1:
        lines.insert(insert_idx, new_row)
        with open(LEDGER_PATH, 'w', encoding='utf-8') as f:
            f.writelines(lines)
        print(f"Added task '{name}' to Operational Backlog in ledger.")
    else:
        print("Error: Could not locate backlog table in ledger.", file=sys.stderr)

def load_today_actuals():
    journal_path = get_current_month_journal_path()
    if not os.path.exists(journal_path):
        return []
    with open(journal_path, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    now = datetime.now()
    date_str = now.strftime("%Y-%m-%d")
    today_found = False
    in_actuals = False
    actuals = []
    
    for line in lines:
        if line.startswith(f"## {date_str}"):
            today_found = True
        elif today_found and line.startswith("## "):
            break
        elif today_found:
            if "### ✅ Actuals" in line:
                in_actuals = True
            elif line.startswith("###"):
                in_actuals = False
                
            if in_actuals and "|" in line:
                parts = [p.strip() for p in line.split("|")]
                if len(parts) >= 7 and parts[0] == "" and parts[-1] == "":
                    if parts[1] == "Task" or parts[1].startswith("---") or parts[1].startswith(":---"):
                        continue
                    actuals.append({
                        "task": parts[1],
                        "est": parts[2],
                        "act": parts[3],
                        "delta": parts[4],
                        "eer": parts[5],
                        "notes": parts[6]
                    })
    return actuals

class TaskServerHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_GET(self):
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(self.get_dashboard_html().encode("utf-8"))
        elif self.path == "/api/status":
            self.send_response(200)
            self.send_header("Content-type", "application/json")
            self.end_headers()
            
            session_active = os.path.exists(SESSION_FILE)
            data = {"active": session_active}
            if session_active:
                with open(SESSION_FILE, 'r') as f:
                    sess = json.load(f)
                start_time = datetime.fromisoformat(sess["start_time"])
                elapsed = (datetime.now() - start_time).total_seconds()
                data.update({
                    "task": sess["task"],
                    "start_time": sess["start_time"],
                    "elapsed_seconds": elapsed
                })
            self.wfile.write(json.dumps(data).encode("utf-8"))
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        content_length = int(self.headers['Content-Length'])
        post_data = self.rfile.read(content_length).decode('utf-8')
        params = urllib.parse.parse_qs(post_data)
        
        if self.path == "/api/start":
            task_name = params.get('task', [''])[0]
            if task_name:
                tasks = load_ledger_tasks()
                selected_task = None
                for t in tasks:
                    if t["name"].lower() == task_name.lower():
                        selected_task = t
                        break
                
                est = selected_task["est_val"] if selected_task else None
                priority = selected_task["priority"] if selected_task else "—"
                category = selected_task["category"] if selected_task else "Work"
                
                session = {
                    "task": task_name,
                    "category": category,
                    "est": est,
                    "priority": priority,
                    "start_time": datetime.now().isoformat()
                }
                with open(SESSION_FILE, 'w') as f:
                    json.dump(session, f, indent=2)
                    
                self.send_response(200)
                self.send_header("Content-type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"success": True}).encode("utf-8"))
                return
                
        elif self.path == "/api/stop":
            notes = params.get('notes', [''])[0]
            is_done = params.get('done', ['false'])[0] == 'true'
            time_override = params.get('time', [''])[0]
            
            if os.path.exists(SESSION_FILE):
                class MockArgs:
                    def __init__(self, t, n, d):
                        self.time = t
                        self.notes = n
                        self.done = d
                
                t_val = float(time_override) if time_override else None
                args = MockArgs(t_val, notes, is_done)
                stop_task(args)
                
                self.send_response(200)
                self.send_header("Content-type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"success": True}).encode("utf-8"))
                return
                
        self.send_response(400)
        self.end_headers()

    def get_dashboard_html(self):
        tasks = load_ledger_tasks()
        actuals = load_today_actuals()
        
        # Generate Frogs list
        frogs_html = ""
        frogs = [t for t in tasks if t["section"] == "Active Frogs"]
        for t in frogs:
            badge_class = "badge-med"
            if "high" in t["priority"].lower() or "orange" in t["priority"].lower() or "🟠" in t["priority"]:
                badge_class = "badge-high"
            elif "low" in t["priority"].lower() or "green" in t["priority"].lower() or "🟢" in t["priority"]:
                badge_class = "badge-low"
            
            frogs_html += f"""
            <div class="task-item">
                <div class="task-info">
                    <span class="task-name">{t['name']}</span>
                    <span class="task-meta">
                        <span class="badge {badge_class}">{t['priority']}</span>
                        Est: {t['est_str']}
                    </span>
                </div>
                <button class="btn btn-start" onclick="startTask('{t['name']}')">Start</button>
            </div>
            """
        if not frogs:
            frogs_html = "<div class='task-meta'>No active frogs.</div>"
            
        # Generate Backlog list
        backlog_html = ""
        backlog = [t for t in tasks if t["section"] == "Operational Backlog"]
        for t in backlog:
            badge_class = "badge-med"
            if "high" in t["priority"].lower() or "orange" in t["priority"].lower() or "🟠" in t["priority"]:
                badge_class = "badge-high"
            elif "low" in t["priority"].lower() or "green" in t["priority"].lower() or "🟢" in t["priority"]:
                badge_class = "badge-low"
                
            backlog_html += f"""
            <div class="task-item">
                <div class="task-info">
                    <span class="task-name">{t['name']}</span>
                    <span class="task-meta">
                        <span class="badge {badge_class}">{t['priority']}</span>
                        Est: {t['est_str']}
                    </span>
                </div>
                <button class="btn btn-start" onclick="startTask('{t['name']}')">Start</button>
            </div>
            """
        if not backlog:
            backlog_html = "<div class='task-meta'>No backlog tasks.</div>"
            
        # Generate Actuals list
        actuals_html = ""
        total_act = 0.0
        sum_eer = 0.0
        eer_count = 0
        for a in actuals:
            try:
                # remove 'h' or other symbols
                act_val = re.sub(r"[^\d.]", "", a['act'])
                if act_val:
                    total_act += float(act_val)
            except ValueError:
                pass
            try:
                eer_val = re.sub(r"[^\d.]", "", a['eer'])
                if eer_val:
                    sum_eer += float(eer_val)
                    eer_count += 1
            except ValueError:
                pass
                
            actuals_html += f"""
            <div class="task-item">
                <div class="task-info">
                    <span class="task-name" style="text-decoration: line-through; color: var(--text-muted);">{a['task']}</span>
                    <span class="task-meta">
                        Act: <strong>{a['act']}h</strong> | Est: {a['est']}h | EER: {a['eer']}
                        {f'<br/><span style="color: var(--text-main); font-style: italic; margin-top:4px; display:inline-block;">Note: {a["notes"]}</span>' if a['notes'] else ''}
                    </span>
                </div>
            </div>
            """
        if not actuals:
            actuals_html = "<div class='task-meta'>No actuals logged yet today.</div>"
            
        avg_eer = f"{sum_eer / eer_count:.2f}" if eer_count > 0 else "—"
        
        now = datetime.now()
        date_display = now.strftime("%A, %B %d, %Y")
        
        return f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Daniel's Task Hub</title>
    <style>
        :root {{
            --bg-color: #0d1117;
            --card-bg: rgba(22, 27, 34, 0.7);
            --border-color: rgba(48, 54, 61, 0.6);
            --accent-color: #58a6ff;
            --accent-glow: rgba(88, 166, 255, 0.15);
            --text-main: #c9d1d9;
            --text-muted: #8b949e;
            --pri-high: #ff7b72;
            --pri-med: #d29922;
            --pri-low: #3fb950;
        }}
        body {{
            background: radial-gradient(circle at top right, #161b22, #0d1117);
            color: var(--text-main);
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            margin: 0;
            padding: 16px;
            display: flex;
            flex-direction: column;
            align-items: center;
        }}
        .container {{
            width: 100%;
            max-width: 500px;
            display: flex;
            flex-direction: column;
            gap: 20px;
        }}
        .header {{
            text-align: center;
            padding: 10px 0;
        }}
        .header h1 {{
            font-size: 26px;
            margin: 0;
            font-weight: 800;
            letter-spacing: -0.5px;
            background: linear-gradient(90deg, #58a6ff, #bc8cff);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }}
        .header p {{
            font-size: 14px;
            color: var(--text-muted);
            margin: 6px 0 0 0;
        }}
        .card {{
            background: var(--card-bg);
            backdrop-filter: blur(12px);
            border: 1px solid var(--border-color);
            border-radius: 18px;
            padding: 18px;
            box-shadow: 0 8px 32px rgba(0, 0, 0, 0.3);
        }}
        .card-title {{
            font-size: 16px;
            font-weight: 700;
            margin: 0 0 14px 0;
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid rgba(48, 54, 61, 0.4);
            padding-bottom: 8px;
        }}
        .btn {{
            border: none;
            border-radius: 8px;
            padding: 8px 14px;
            font-weight: 600;
            font-size: 13px;
            cursor: pointer;
            transition: all 0.2s ease;
        }}
        .btn-primary {{
            background-color: var(--accent-color);
            color: #0d1117;
            width: 100%;
            padding: 12px;
            font-size: 15px;
        }}
        .btn-primary:active {{
            transform: scale(0.98);
        }}
        .btn-start {{
            background-color: rgba(56, 139, 253, 0.15);
            color: var(--accent-color);
            border: 1px solid rgba(56, 139, 253, 0.4);
        }}
        .btn-start:active {{
            background-color: rgba(56, 139, 253, 0.3);
        }}
        .task-item {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 12px 0;
            border-bottom: 1px solid rgba(48, 54, 61, 0.3);
        }}
        .task-item:last-child {{
            border-bottom: none;
        }}
        .task-info {{
            display: flex;
            flex-direction: column;
            gap: 4px;
            max-width: 75%;
        }}
        .task-name {{
            font-size: 15px;
            font-weight: 600;
        }}
        .task-meta {{
            font-size: 12px;
            color: var(--text-muted);
        }}
        .badge {{
            padding: 2px 6px;
            border-radius: 4px;
            font-size: 9px;
            font-weight: 800;
            margin-right: 4px;
        }}
        .badge-high {{ background: rgba(255, 123, 114, 0.15); color: var(--pri-high); }}
        .badge-med {{ background: rgba(210, 153, 34, 0.15); color: var(--pri-med); }}
        .badge-low {{ background: rgba(63, 185, 80, 0.15); color: var(--pri-low); }}
        
        .tracker-active {{
            border-color: rgba(88, 166, 255, 0.4);
            box-shadow: 0 0 20px var(--accent-glow);
            background: linear-gradient(135deg, rgba(22, 27, 34, 0.9), rgba(88, 166, 255, 0.05));
        }}
        .tracker-task-name {{
            font-size: 18px;
            font-weight: 700;
            color: #ffffff;
        }}
        .tracker-timer {{
            font-size: 36px;
            font-weight: 700;
            font-family: monospace;
            margin: 12px 0;
            color: var(--accent-color);
            text-shadow: 0 0 10px var(--accent-glow);
        }}
        .input-text {{
            background: #0d1117;
            border: 1px solid var(--border-color);
            border-radius: 8px;
            padding: 10px 12px;
            color: var(--text-main);
            font-size: 14px;
            width: 100%;
            box-sizing: border-box;
            margin-bottom: 12px;
        }}
        .input-text:focus {{
            border-color: var(--accent-color);
            outline: none;
        }}
        .checkbox-container {{
            display: flex;
            align-items: center;
            gap: 8px;
            font-size: 14px;
            margin-bottom: 16px;
            cursor: pointer;
        }}
        .metrics {{
            display: flex;
            gap: 12px;
            margin-top: 8px;
        }}
        .metric-box {{
            flex: 1;
            background: rgba(48, 54, 61, 0.2);
            border-radius: 12px;
            padding: 10px;
            text-align: center;
            font-size: 12px;
            color: var(--text-muted);
        }}
        .metric-value {{
            font-size: 20px;
            font-weight: 700;
            color: #ffffff;
            margin-top: 4px;
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>Daniel's Task Hub</h1>
            <p>{date_display}</p>
        </div>
        
        <!-- Active Task Tracker -->
        <div id="tracker-container" class="card tracker-active" style="display: none;">
            <div class="card-title">
                <span>⏱️ CURRENTLY TRACKING</span>
                <span class="badge badge-high" style="margin-right: 0;">In Progress</span>
            </div>
            <div id="active-task-name" class="tracker-task-name">Task Name</div>
            <div id="timer-display" class="tracker-timer">00:00:00</div>
            
            <input type="text" id="stop-notes" class="input-text" placeholder="Add notes about what you did...">
            <input type="number" id="stop-time-override" class="input-text" step="0.1" placeholder="Override actual hours (optional)">
            
            <label class="checkbox-container">
                <input type="checkbox" id="stop-done">
                <span>Mark completed in ledger</span>
            </label>
            
            <button class="btn btn-primary btn-stop" onclick="stopTask()">Stop and Log Block</button>
        </div>
        
        <div id="no-tracker" class="card" style="text-align: center; padding: 24px 18px; color: var(--text-muted);">
            <span>No task currently tracking. Start a task below to begin.</span>
        </div>
        
        <!-- Active Frogs -->
        <div class="card">
            <div class="card-title">🐸 ACTIVE "FROGS" (DEEP WORK)</div>
            {frogs_html}
        </div>
        
        <!-- Operational Backlog -->
        <div class="card">
            <div class="card-title">📋 OPERATIONAL BACKLOG</div>
            {backlog_html}
        </div>
        
        <!-- Today's Actuals -->
        <div class="card">
            <div class="card-title">✅ LOGGED TODAY
                <span style="font-size: 12px; font-weight: normal; color: var(--text-muted);">EER: {avg_eer}</span>
            </div>
            {actuals_html}
            <div class="metrics">
                <div class="metric-box">
                    <div>Total Time</div>
                    <div class="metric-value">{total_act:.2f}h</div>
                </div>
                <div class="metric-box">
                    <div>Avg EER</div>
                    <div class="metric-value">{avg_eer}</div>
                </div>
            </div>
        </div>
    </div>

    <script>
        let startTime = null;
        let timerInterval = null;

        function updateTimer() {{
            if (!startTime) return;
            const elapsedMs = new Date() - startTime;
            const elapsedSecs = Math.floor(elapsedMs / 1000);
            const hrs = Math.floor(elapsedSecs / 3600);
            const mins = Math.floor((elapsedSecs % 3600) / 60);
            const secs = elapsedSecs % 60;
            document.getElementById('timer-display').innerText = 
                `${{String(hrs).padStart(2,'0')}}:${{String(mins).padStart(2,'0')}}:${{String(secs).padStart(2,'0')}}`;
        }}

        async function checkStatus() {{
            const res = await fetch('/api/status');
            const data = await res.json();
            
            const trackerEl = document.getElementById('tracker-container');
            if (data.active) {{
                startTime = new Date(data.start_time);
                document.getElementById('active-task-name').innerText = data.task;
                trackerEl.style.display = 'block';
                document.getElementById('no-tracker').style.display = 'none';
                
                if (!timerInterval) {{
                    updateTimer();
                    timerInterval = setInterval(updateTimer, 1000);
                }}
            }} else {{
                startTime = null;
                if (timerInterval) {{
                    clearInterval(timerInterval);
                    timerInterval = null;
                }}
                trackerEl.style.display = 'none';
                document.getElementById('no-tracker').style.display = 'block';
            }}
        }}

        async function startTask(name) {{
            const params = new URLSearchParams();
            params.append('task', name);
            await fetch('/api/start', {{
                method: 'POST',
                body: params
            }});
            checkStatus();
            window.scrollTo({{ top: 0, behavior: 'smooth' }});
        }}

        async function stopTask() {{
            const notes = document.getElementById('stop-notes').value;
            const done = document.getElementById('stop-done').checked;
            const time = document.getElementById('stop-time-override').value;
            
            const params = new URLSearchParams();
            params.append('notes', notes);
            params.append('done', done);
            if (time) params.append('time', time);
            
            await fetch('/api/stop', {{
                method: 'POST',
                body: params
            }});
            
            document.getElementById('stop-notes').value = '';
            document.getElementById('stop-done').checked = false;
            document.getElementById('stop-time-override').value = '';
            
            await checkStatus();
            setTimeout(() => window.location.reload(), 500);
        }}

        checkStatus();
        setInterval(checkStatus, 10000);
    </script>
</body>
</html>
"""

def run_server(port=8080):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('10.255.255.255', 1))
        local_ip = s.getsockname()[0]
    except Exception:
        local_ip = '127.0.0.1'
    finally:
        s.close()

    server = HTTPServer(('0.0.0.0', port), TaskServerHandler)
    print(f"\n==================================================")
    print(f"🚀 TASK HUB MOBILE DASHBOARD STARTED")
    print(f"==================================================")
    print(f"Access on your PC:    http://localhost:{port}")
    print(f"Access on your Phone: http://{local_ip}:{port}")
    print(f"Tailscale Access:     http://<tailscale-ip>:{port}")
    print(f"Press Ctrl+C to stop.")
    print(f"==================================================\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server...")
        server.server_close()

def main():
    parser = argparse.ArgumentParser(description="Task Management CLI Helper")
    subparsers = parser.add_subparsers(dest="command")
    
    # list
    subparsers.add_parser("list", aliases=["tasks"], help="List active ledger tasks")
    
    # status
    subparsers.add_parser("status", help="Show active tracking session")
    
    # start
    parser_start = subparsers.add_parser("start", help="Start tracking a task")
    parser_start.add_argument("task", type=str, help="Task name or ID from list")
    
    # stop
    parser_stop = subparsers.add_parser("stop", help="Stop tracking active task and log actuals")
    parser_stop.add_argument("-t", "--time", type=float, help="Override actual hours (decimal)")
    parser_stop.add_argument("-n", "--notes", type=str, help="Notes for the work completed")
    parser_stop.add_argument("-d", "--done", action="store_true", help="Automatically mark task as completed in ledger")
    
    # add
    parser_add = subparsers.add_parser("add", help="Add new task to ledger")
    parser_add.add_argument("name", type=str, help="Task name")
    parser_add.add_argument("-c", "--category", type=str, default="Work", help="Category (Work/Personal/Hardware/Logistics)")
    parser_add.add_argument("-p", "--priority", type=str, default="medium", help="Priority (high/medium/low)")
    parser_add.add_argument("-e", "--est", type=float, help="Estimate in hours")
    parser_add.add_argument("-d", "--deadline", type=str, help="Deadline description")
    parser_add.add_argument("-n", "--notes", type=str, help="Task notes")
    
    # init
    subparsers.add_parser("init", help="Initialize today's journal entry template")
    
    # server
    parser_server = subparsers.add_parser("server", help="Launch the local mobile web server dashboard")
    parser_server.add_argument("-p", "--port", type=int, default=8080, help="Port to serve on (default: 8080)")
    
    # sync
    subparsers.add_parser("sync", help="Sync tasks with GitHub Issues")
    
    args = parser.parse_args()
    
    if args.command == "list" or args.command == "tasks":
        list_tasks()
    elif args.command == "status":
        get_status()
    elif args.command == "start":
        start_task(args)
    elif args.command == "stop":
        stop_task(args)
    elif args.command == "add":
        add_task(args)
    elif args.command == "init":
        init_day_in_journal()
    elif args.command == "server":
        run_server(args.port)
    elif args.command == "sync":
        github_sync.sync()
    else:
        if not get_status():
            list_tasks()

if __name__ == "__main__":
    main()
