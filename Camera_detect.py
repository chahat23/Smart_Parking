import cv2
import requests

SERVER_URL = "http://127.0.0.1:5000/api/update_slot"  # Replace with live URL when deployed
CAMERA_SOURCE = 0  # 0 for webcam, or put your IP camera RTSP/HTTP URL here

# Define parking slot boxes: (x, y, width, height)
SLOTS = {
    "A1": (50, 100, 180, 140),
    "A2": (260, 100, 180, 140),
}

last_status = {}


def check_slots_once():
    cap = cv2.VideoCapture(CAMERA_SOURCE)
    ret, frame = cap.read()
    cap.release()

    if not ret:
        print("Could not read from camera!")
        return

    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 1)
    edges = cv2.Canny(blur, 50, 150)

    for name, (x, y, w, h) in SLOTS.items():
        crop = edges[y:y+h, x:x+w]
        edge_pixels = cv2.countNonZero(crop)

        # If many edges/details appear in the box, a car (or object) is parked there
        status = "occupied" if edge_pixels > 900 else "available"
        color = (0, 0, 255) if status == "occupied" else (0, 255, 0)

        cv2.rectangle(frame, (x, y), (x+w, y+h), color, 2)
        cv2.putText(frame, f"{name}: {status}", (x, y - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)

        # Send update to website only when status changes
        if last_status.get(name) != status:
            last_status[name] = status
            try:
                requests.post(SERVER_URL, json={"slot": name, "status": status}, timeout=3)
                print(f"Updated {name} -> {status}")
            except Exception as e:
                print("Server error:", e)

    cv2.imshow("Smart Parking Camera", frame)
    cv2.waitKey(1500)


if __name__ == "__main__":
    print("Running continuous camera monitoring... Press Ctrl+C to stop.")
    while True:
        check_slots_once()