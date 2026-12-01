from camera_detect import check_slots_once

print("PIR Sensor Simulator Started.")
while True:
    input("Press ENTER to simulate PIR motion (car entering/leaving)...")
    print("Motion detected! Triggering IP camera...")
    check_slots_once()