# FieldHub MCP server (read-only)

1. In FieldHub, create a separate user for the assistant and give it only the roles it needs to read
   (Company Administrator of a workspace for site registers; Field approver for BOQ and claims).
2. Signed in as that user, open your profile, Account Security, **Create Read-only API Key**.
   Always use a read-only key.
3. Install: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
4. Claude Code:

       claude mcp add fieldhub \
         -e FIELDHUB_URL=https://your-domain -e FIELDHUB_DB=your_database -e FIELDHUB_API_KEY=your_key \
         -- /full/path/.venv/bin/python /full/path/server.py

Tools: list_projects, open_site_items, boq_progress, progress_claims, material_requests.
Whatever a tool returns is sent to the assistant you connect. Do not commit your key.

Test against a running FieldHub: set the three variables and run `.venv/bin/python check.py`.
