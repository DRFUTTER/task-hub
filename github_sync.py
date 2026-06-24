#!/usr/bin/env python3
import os
import sys
import json
import re
import urllib.request
import urllib.error
from datetime import datetime

WORKSPACE_DIR = "/home/daniel/task_management"
LEDGER_PATH = os.path.join(WORKSPACE_DIR, "task_ledger.md")
CONFIG_PATH = os.path.join(WORKSPACE_DIR, ".github_config.json")

def load_config():
    if not os.path.exists(CONFIG_PATH):
        print(f"Error: GitHub configuration file not found at {CONFIG_PATH}")
        print("Please copy .github_config.json.template to .github_config.json and fill in your details.")
        return None
    with open(CONFIG_PATH, 'r') as f:
        return json.load(f)

def github_api_call(url, method="GET", data=None, token=None):
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "Task-Hub-Sync"
    }
    
    req_data = None
    if data is not None:
        req_data = json.dumps(data).encode('utf-8')
        headers["Content-Type"] = "application/json"
        
    req = urllib.request.Request(url, data=req_data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as res:
            return json.loads(res.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        print(f"GitHub API Error [{method} {url}]: {e.code} - {e.read().decode('utf-8')}", file=sys.stderr)
        return None
    except Exception as e:
        print(f"Network error: {e}", file=sys.stderr)
        return None

def parse_ledger():
    if not os.path.exists(LEDGER_PATH):
        return []
    with open(LEDGER_PATH, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    return lines

def write_ledger(lines):
    with open(LEDGER_PATH, 'w', encoding='utf-8') as f:
        f.writelines(lines)

def get_tasks_from_lines(lines):
    tasks = []
    current_section = None
    
    for idx, line in enumerate(lines):
        if "2. Active" in line and line.startswith("###"):
            current_section = "Active Frogs"
        elif "3. Operational" in line and line.startswith("###"):
            current_section = "Operational Backlog"
        elif line.startswith("## ") and not line.startswith("## IV. Comprehensive"):
            current_section = None
            
        if current_section and "|" in line:
            parts = [p.strip() for p in line.split("|")]
            if len(parts) >= 8 and parts[0] == "" and parts[-1] == "":
                cat = parts[1]
                name = parts[2]
                priority = parts[3]
                status = parts[4]
                est = parts[5]
                deadline = parts[6]
                notes = parts[7]
                
                if cat == "Category" or cat.startswith("---") or cat.startswith(":---"):
                    continue
                
                # Check for GH issue link in notes or name
                gh_match = re.search(r"\[GH-(\d+)\]", notes)
                if not gh_match:
                    gh_match = re.search(r"\[GH-(\d+)\]", name)
                gh_num = int(gh_match.group(1)) if gh_match else None
                
                tasks.append({
                    "line_idx": idx,
                    "section": current_section,
                    "category": re.sub(r"\*\*|\*", "", cat),
                    "name": re.sub(r"\*\*|\*", "", name),
                    "priority": priority,
                    "status": status,
                    "est": est,
                    "deadline": deadline,
                    "notes": notes,
                    "gh_num": gh_num,
                    "raw_line": line
                })
    return tasks

def sync():
    config = load_config()
    if not config:
        return
        
    token = config.get("github_token")
    repo = config.get("github_repo")
    if not token or not repo or "your_personal_access_token" in token:
        print("Error: Please set your valid github_token and github_repo in .github_config.json")
        return
        
    print(f"Syncing with GitHub repository: {repo}...")
    
    # 1. Fetch all issues from GitHub
    url = f"https://api.github.com/repos/{repo}/issues?state=all&per_page=100"
    issues = github_api_call(url, token=token)
    if issues is None:
        print("Failed to fetch issues from GitHub. Aborting sync.")
        return
        
    print(f"Fetched {len(issues)} issues from GitHub.")
    
    # Map GitHub issues by number
    issues_by_num = {issue["number"]: issue for issue in issues}
    
    # 2. Parse local ledger
    lines = parse_ledger()
    local_tasks = get_tasks_from_lines(lines)
    
    # Track which issue numbers exist locally
    linked_gh_nums = {t["gh_num"] for t in local_tasks if t["gh_num"] is not None}
    
    # Track updates to write back
    line_updates = {}
    
    for t in local_tasks:
        if t["gh_num"] is not None:
            # Task is already linked to a GitHub Issue
            issue = issues_by_num.get(t["gh_num"])
            if issue:
                # Update status based on issue state
                new_status = "Pending"
                if issue["state"] == "closed":
                    new_status = "Completed"
                
                if new_status != t["status"]:
                    print(f"Task '{t['name']}' status changed: {t['status']} -> {new_status}")
                    t["status"] = new_status
                    
                # Format updated row
                new_row = f"| **{t['category']}** | {t['name']} | {t['priority']} | {t['status']} | {t['est']} | {t['deadline']} | {t['notes']} |\n"
                line_updates[t["line_idx"]] = new_row
            else:
                print(f"Warning: Linked issue [GH-{t['gh_num']}] not found on GitHub.")
        else:
            # Task is NOT linked to a GitHub Issue. Let's create one!
            print(f"Creating new GitHub Issue for task: '{t['name']}'...")
            
            labels = ["Backlog"]
            if t["section"] == "Active Frogs":
                labels = ["Frog"]
            
            if "High" in t["priority"]:
                labels.append("Priority: High")
            elif "Medium" in t["priority"]:
                labels.append("Priority: Medium")
            elif "Low" in t["priority"]:
                labels.append("Priority: Low")
                
            create_url = f"https://api.github.com/repos/{repo}/issues"
            issue_data = {
                "title": t["name"],
                "body": f"Imported from local Task Hub.\nPriority: {t['priority']}\nCategory: {t['category']}",
                "labels": labels
            }
            new_issue = github_api_call(create_url, method="POST", data=issue_data, token=token)
            if new_issue:
                new_num = new_issue["number"]
                print(f"Created issue [GH-{new_num}] for '{t['name']}'")
                
                # Append [GH-XX] to notes
                t["notes"] = f"[GH-{new_num}] {t['notes']}" if t['notes'] != "—" else f"[GH-{new_num}]"
                new_row = f"| **{t['category']}** | {t['name']} | {t['priority']} | {t['status']} | {t['est']} | {t['deadline']} | {t['notes']} |\n"
                line_updates[t["line_idx"]] = new_row
                linked_gh_nums.add(new_num)
                
    # 3. For any issues on GitHub that are NOT in the local ledger, import them!
    imported_frogs = []
    imported_backlog = []
    
    for gh_num, issue in issues_by_num.items():
        if gh_num not in linked_gh_nums:
            if issue["state"] == "closed":
                continue # Skip closed issues not tracked locally
                
            labels = [l["name"].lower() for l in issue.get("labels", [])]
            section = "Operational Backlog"
            if "frog" in labels or "deep" in labels:
                section = "Active Frogs"
                
            priority = "🟡 Medium"
            if "priority: high" in labels:
                priority = "🟠 High"
            elif "priority: low" in labels:
                priority = "🟢 Low"
                
            task_name = issue["title"]
            notes = f"[GH-{gh_num}] {issue['body']}" if issue['body'] else f"[GH-{gh_num}]"
            
            new_task = {
                "section": section,
                "category": "Work",
                "name": task_name,
                "priority": priority,
                "status": "Pending",
                "est": "—",
                "deadline": "—",
                "notes": notes
            }
            if section == "Active Frogs":
                imported_frogs.append(new_task)
            else:
                imported_backlog.append(new_task)
            print(f"Importing new issue [GH-{gh_num}] '{task_name}' as {section}...")

    # 4. Reconstruct and write ledger lines
    final_lines = []
    for idx, line in enumerate(lines):
        if idx in line_updates:
            final_lines.append(line_updates[idx])
        else:
            final_lines.append(line)
            
    # To append new imported tasks to the table cleanly:
    if imported_frogs or imported_backlog:
        temp_lines = []
        found_frogs_table = False
        found_backlog_table = False
        
        i = 0
        while i < len(final_lines):
            line = final_lines[i]
            temp_lines.append(line)
            
            if "2. Active" in line and line.startswith("###"):
                found_frogs_table = True
            elif found_frogs_table and line.startswith("|") and i+1 < len(final_lines) and not final_lines[i+1].startswith("|"):
                for tf in imported_frogs:
                    temp_lines.append(f"| **{tf['category']}** | {tf['name']} | {tf['priority']} | {tf['status']} | {tf['est']} | {tf['deadline']} | {tf['notes']} |\n")
                found_frogs_table = False
                
            if "3. Operational" in line and line.startswith("###"):
                found_backlog_table = True
            elif found_backlog_table and line.startswith("|") and i+1 < len(final_lines) and not final_lines[i+1].startswith("|"):
                for tb in imported_backlog:
                    temp_lines.append(f"| **{tb['category']}** | {tb['name']} | {tb['priority']} | {tb['status']} | {tb['est']} | {tb['deadline']} | {tb['notes']} |\n")
                found_backlog_table = False
            i += 1
        final_lines = temp_lines
        
    write_ledger(final_lines)
    
    # 5. Local Completed Tasks -> Close GitHub Issues
    completed_linked_nums = []
    for line in final_lines:
        if line.startswith("- [x]"):
            gh_match = re.search(r"\[GH-(\d+)\]", line)
            if gh_match:
                completed_linked_nums.append(int(gh_match.group(1)))
                
    for gh_num in completed_linked_nums:
        issue = issues_by_num.get(gh_num)
        if issue and issue["state"] == "open":
            print(f"Closing completed task [GH-{gh_num}] '{issue['title']}' on GitHub...")
            patch_url = f"https://api.github.com/repos/{repo}/issues/{gh_num}"
            github_api_call(patch_url, method="PATCH", data={"state": "closed"}, token=token)
            
    print("Sync complete.")

if __name__ == "__main__":
    sync()
