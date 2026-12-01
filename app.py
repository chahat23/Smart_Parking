from flask import Flask, render_template, request, redirect, jsonify
import sqlite3
from datetime import datetime, timedelta

app = Flask(__name__)
DB_NAME = "parking.db"


def get_db():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS slots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE,
            size TEXT,
            status TEXT DEFAULT 'available'
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS bookings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_name TEXT,
            vehicle_no TEXT,
            vehicle_size TEXT,
            slot_name TEXT,
            start_time TEXT,
            end_time TEXT,
            amount REAL,
            payment_status TEXT
        )
    """)
    if conn.execute("SELECT COUNT(*) FROM slots").fetchone()[0] == 0:
        sample_slots = [
            ("A1", "Small", "available"),
            ("A2", "Medium", "available"),
            ("B1", "Medium", "available"),
            ("B2", "Large", "available"),
        ]
        conn.executemany("INSERT INTO slots (name, size, status) VALUES (?, ?, ?)", sample_slots)
    conn.commit()
    conn.close()


def has_booking_conflict(conn, slot_name, start, end):
    buffer = timedelta(minutes=15)
    existing = conn.execute(
        "SELECT * FROM bookings WHERE slot_name = ? AND payment_status = 'PAID'",
        (slot_name,)
    ).fetchall()
    for b in existing:
        b_start = datetime.fromisoformat(b["start_time"])
        b_end = datetime.fromisoformat(b["end_time"])
        if start < (b_end + buffer) and (end + buffer) > b_start:
            return True
    return False


@app.route("/")
def home():
    conn = get_db()
    slots = conn.execute("SELECT * FROM slots").fetchall()
    bookings = conn.execute("SELECT * FROM bookings ORDER BY id DESC").fetchall()
    conn.close()

    # Check 5-10 minute reminders for PAID bookings
    now = datetime.now()
    reminders = []
    for b in bookings:
        if b["payment_status"] != "PAID":
            continue
        start = datetime.fromisoformat(b["start_time"])
        end = datetime.fromisoformat(b["end_time"])
        if 0 <= (start - now).total_seconds() <= 600:
            reminders.append(f"Reminder for {b['user_name']}: Slot {b['slot_name']} starts within 10 mins!")
        if 0 <= (end - now).total_seconds() <= 600:
            reminders.append(f"Reminder for {b['user_name']}: Slot {b['slot_name']} ends within 10 mins! Please vacate.")

    message = request.args.get("msg", "")
    return render_template("index.html", slots=slots, bookings=bookings, reminders=reminders, message=message)


@app.route("/book", methods=["POST"])
def book_slot():
    user_name = request.form["user_name"]
    vehicle_no = request.form["vehicle_no"]
    vehicle_size = request.form["vehicle_size"]
    slot_name = request.form["slot_name"]
    start_str = request.form["start_time"]
    end_str = request.form["end_time"]

    start = datetime.fromisoformat(start_str)
    end = datetime.fromisoformat(end_str)

    if end <= start:
        return redirect("/?msg=Error: End time must be after start time")

    conn = get_db()
    slot = conn.execute("SELECT * FROM slots WHERE name = ?", (slot_name,)).fetchone()

    # 1. Check vehicle size compatibility
    size_rank = {"Small": 1, "Medium": 2, "Large": 3}
    if size_rank[vehicle_size] > size_rank[slot["size"]]:
        conn.close()
        return redirect(f"/?msg=Error: {vehicle_size} vehicle cannot fit in {slot['size']} slot {slot_name}")

    # 2. Check time overlap + 15-minute buffer period
    if has_booking_conflict(conn, slot_name, start, end):
        conn.close()
        return redirect(f"/?msg=Error: Slot {slot_name} is already booked (15-min buffer required)")

    # 3. Calculate payment ($5 per hour) & save as PENDING
    hours = (end - start).total_seconds() / 3600
    amount = round(hours * 5.0, 2)

    cur = conn.execute("""
        INSERT INTO bookings (user_name, vehicle_no, vehicle_size, slot_name, start_time, end_time, amount, payment_status)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING')
    """, (user_name, vehicle_no, vehicle_size, slot_name, start_str, end_str, amount))
    booking_id = cur.lastrowid

    conn.commit()
    conn.close()

    # Redirect user to the Payment Gateway Page
    return redirect(f"/payment/{booking_id}")


@app.route("/payment/<int:booking_id>")
def payment_page(booking_id):
    conn = get_db()
    booking = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
    conn.close()

    if not booking or booking["payment_status"] == "PAID":
        return redirect("/")

    start = datetime.fromisoformat(booking["start_time"])
    end = datetime.fromisoformat(booking["end_time"])
    duration_hrs = round((end - start).total_seconds() / 3600, 2)

    return render_template("payment.html", booking=booking, duration_hrs=duration_hrs)


@app.route("/confirm_payment/<int:booking_id>", methods=["POST"])
def confirm_payment(booking_id):
    payment_method = request.form.get("payment_method", "Card")
    conn = get_db()
    booking = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()

    if not booking:
        conn.close()
        return redirect("/?msg=Error: Booking not found")

    start = datetime.fromisoformat(booking["start_time"])
    end = datetime.fromisoformat(booking["end_time"])

    # Re-verify slot is still free before confirming payment
    if has_booking_conflict(conn, booking["slot_name"], start, end):
        conn.execute("DELETE FROM bookings WHERE id = ? AND payment_status = 'PENDING'", (booking_id,))
        conn.commit()
        conn.close()
        return redirect(f"/?msg=Error: Slot {booking['slot_name']} was just booked by another user.")

    conn.execute("UPDATE bookings SET payment_status = 'PAID' WHERE id = ?", (booking_id,))
    conn.execute("UPDATE slots SET status = 'reserved' WHERE name = ?", (booking["slot_name"],))
    conn.commit()
    conn.close()

    return redirect(f"/?msg=Payment Successful via {payment_method}! Slot {booking['slot_name']} reserved (${booking['amount']:.2f}).")


@app.route("/cancel_payment/<int:booking_id>", methods=["POST"])
def cancel_payment(booking_id):
    conn = get_db()
    conn.execute("DELETE FROM bookings WHERE id = ? AND payment_status = 'PENDING'", (booking_id,))
    conn.commit()
    conn.close()
    return redirect("/?msg=Error: Payment cancelled. Slot was not reserved.")


@app.route("/api/update_slot", methods=["POST"])
def update_slot():
    data = request.get_json()
    slot_name = data.get("slot")
    status = data.get("status")

    conn = get_db()
    conn.execute("UPDATE slots SET status = ? WHERE name = ?", (status, slot_name))
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "slot": slot_name, "status": status})


if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=5000, debug=True)