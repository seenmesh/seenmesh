"""Account directory and browser landing policy.

The shared PostgreSQL directory keeps the names and IDs of installations
upgraded from the hosted console. Directory rows are filtered against current
membership before applying a saved preference.
"""

from uuid import uuid4

from fastapi import HTTPException

from app.core.cloud_auth import workspace_user_id

VISIBLE = """SELECT a.*, (a.owner_id=%(uid)s) AS is_own FROM console_account a WHERE (a.owner_id=%(uid)s OR EXISTS (
    SELECT FROM console_account_members m WHERE m.account_id=a.id AND m.user_id=%(uid)s))"""


def accounts(db, uid):
    rows = db.execute(VISIBLE + " ORDER BY a.name,a.id", {"uid": uid}).fetchall()
    ids = [row["id"] for row in rows]
    enabled = db.execute(
        """SELECT pk FROM unnest(%s::uuid[], %s::uuid[]) AS pairs(pk,person)
                            WHERE seenmesh_member_enabled(pk,person)""",
        (ids, [workspace_user_id(pk, uid) for pk in ids]),
    ).fetchall()
    visible = {item["pk"] for item in enabled}
    return [row for row in rows if row["id"] in visible]


def account(db, uid, pk, owner=False):
    row = db.execute(
        VISIBLE + " AND a.id=%(pk)s AND seenmesh_member_enabled(a.id,%(person)s)",
        {"uid": uid, "pk": pk, "person": workspace_user_id(pk, uid)},
    ).fetchone()
    if not row or (owner and row["owner_id"] != uid):
        raise HTTPException(404, "Account unavailable")
    return row


def preferred_account(visible, preferred_id):
    """Choose only among the caller's currently accessible accounts."""
    if not visible:
        return None
    for row in visible:
        if str(row["id"]) == str(preferred_id):
            return row
    return next((row for row in visible if row["is_own"]), visible[0])


def remember(db, uid, pk):
    # Serialize switches with fallback selection when a remembered membership expires.
    db.execute(
        """INSERT INTO console_workspacepreference(user_id,account_id)
           SELECT id,%s FROM auth_user WHERE id=%s FOR NO KEY UPDATE
           ON CONFLICT(user_id) DO UPDATE SET account_id=excluded.account_id""",
        (pk, uid),
    )


def register(db, row):
    db.execute(
        "SELECT register_seenmesh_workspace(%s,%s,%s,%s)",
        (row["id"], row["name"], row["monthly_token_limit"], row["max_running_jobs"]),
    )


def landing(db, user):
    uid = user["id"]
    db.execute("SELECT id FROM auth_user WHERE id=%s FOR NO KEY UPDATE", (uid,))
    rows = accounts(db, uid)
    pref = db.execute(
        "SELECT account_id FROM console_workspacepreference WHERE user_id=%s", (uid,)
    ).fetchone()
    row = preferred_account(rows, pref["account_id"] if pref else None)
    if row is None:
        row = db.execute(
            """INSERT INTO console_account(id,name,owner_id,workspace_url,
            monthly_token_limit,max_running_jobs) VALUES (%s,%s,%s,'',0,4) RETURNING *""",
            (uuid4(), user["full_name"] + "'s account", uid),
        ).fetchone()
        register(db, row)
    if not pref or row["id"] != pref["account_id"]:
        remember(db, uid, row["id"])
    return row


def rename_account(db, pk, name):
    name = name.strip()
    if not 0 < len(name) <= 200:
        raise HTTPException(400, "Enter a valid account name")
    row = db.execute(
        "UPDATE console_account SET name=%s WHERE id=%s RETURNING *", (name, pk)
    ).fetchone()
    register(db, row)
    return name


def invite_member(db, pk, email):
    member = db.execute(
        "SELECT id FROM auth_user WHERE lower(email)=%s AND is_active", (email.lower(),)
    ).fetchone()
    if not member:
        raise HTTPException(404, "User not found")
    db.execute(
        "INSERT INTO console_account_members(account_id,user_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
        (pk, member["id"]),
    )
    db.execute(
        "SELECT seenmesh_reinvite_member(%s,%s)",
        (pk, workspace_user_id(pk, member["id"])),
    )
