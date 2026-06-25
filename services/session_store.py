# Shared in-memory session database
# Maps session_key (string) -> session_data (dict)
session_db = {}

# Tracks active Supabase-backed interviews by interview_id.
interview_sessions = {}
