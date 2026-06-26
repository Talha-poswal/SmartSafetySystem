import serial
import sqlite3
import datetime
import time
import matplotlib.pyplot as plt
import matplotlib.animation as animation
from collections import deque

# ── Settings ────────────────────────────────────────────────
COM_PORT   = "COM5"       # Arduino port
BAUD_RATE  = 9600
DB_FILE    = "safety_data.db"

# ── Data storage for live graph (last 20 readings) ───────────
times        = deque(maxlen=20)
temperatures = deque(maxlen=20)
gas_values   = deque(maxlen=20)

# ── Step 1: Setup Database ───────────────────────────────────
def setup_database():
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS sensor_data (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp   TEXT    NOT NULL,
            temperature REAL,
            humidity    REAL,
            gas         INTEGER,
            thermistor  INTEGER,
            status      TEXT
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS alert_log (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT    NOT NULL,
            alert_type TEXT,
            temperature REAL,
            gas       INTEGER,
            thermistor INTEGER
        )
    ''')
    conn.commit()
    conn.close()
    print("✅ Database ready: safety_data.db")

# ── Step 2: Save one reading to database ─────────────────────
def save_to_database(temperature, humidity, gas, thermistor, status):
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()

    # Save all sensor readings
    cursor.execute('''
        INSERT INTO sensor_data (timestamp, temperature, humidity, gas, thermistor, status)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (timestamp, temperature, humidity, gas, thermistor, status))

    # If danger — also save to alert log
    if status == "DANGER":
        alert_type = ""
        if temperature > 40: alert_type += "HIGH_TEMP "
        if gas > 400:        alert_type += "GAS_LEAK "
        if thermistor > 700: alert_type += "THERM_HOT"

        cursor.execute('''
            INSERT INTO alert_log (timestamp, alert_type, temperature, gas, thermistor)
            VALUES (?, ?, ?, ?, ?)
        ''', (timestamp, alert_type.strip(), temperature, gas, thermistor))

    conn.commit()
    conn.close()
    return timestamp

# ── Step 3: Read and parse Arduino serial data ───────────────
def parse_arduino_data(line):
    try:
        line = line.strip()
        # Skip header line
        if "TEMPERATURE" in line:
            return None
        parts = line.split(",")
        if len(parts) != 5:
            return None
        temperature = float(parts[0])
        humidity    = float(parts[1])
        gas         = int(parts[2])
        thermistor  = int(parts[3])
        status      = parts[4].strip()
        return temperature, humidity, gas, thermistor, status
    except:
        return None

# ── Step 4: Live Graph Setup ──────────────────────────────────
fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6))
fig.suptitle("Smart Industrial Safety System — Live Monitor", fontsize=14, fontweight='bold')

def update_graph(frame):
    ax1.clear()
    ax2.clear()

    # Temperature graph
    ax1.plot(list(times), list(temperatures), color='red', linewidth=2, marker='o', markersize=4)
    ax1.axhline(y=40, color='orange', linestyle='--', label='Danger Threshold (40°C)')
    ax1.set_title("Temperature (°C)", fontweight='bold')
    ax1.set_ylabel("°C")
    ax1.legend(loc='upper left', fontsize=8)
    ax1.set_ylim(0, 80)
    ax1.grid(True, alpha=0.3)

    # Gas graph
    ax2.plot(list(times), list(gas_values), color='blue', linewidth=2, marker='s', markersize=4)
    ax2.axhline(y=400, color='orange', linestyle='--', label='Danger Threshold (400)')
    ax2.set_title("Gas Level (ADC Value)", fontweight='bold')
    ax2.set_ylabel("ADC Value")
    ax2.legend(loc='upper left', fontsize=8)
    ax2.set_ylim(0, 1023)
    ax2.grid(True, alpha=0.3)

    plt.tight_layout()

# ── Step 5: Main Program ──────────────────────────────────────
def main():
    print("=" * 55)
    print("  SMART INDUSTRIAL SAFETY & MONITORING SYSTEM")
    print("  Government College University Faisalabad")
    print("=" * 55)

    # Setup database
    setup_database()

    # Connect to Arduino
    print(f"\n🔌 Connecting to Arduino on {COM_PORT}...")
    try:
        arduino = serial.Serial(COM_PORT, BAUD_RATE, timeout=2)
        time.sleep(2)  # Wait for Arduino to reset
        print(f"✅ Arduino connected on {COM_PORT}")
    except Exception as e:
        print(f"❌ Cannot connect to Arduino: {e}")
        print(f"   Make sure Arduino is connected and COM5 is correct")
        input("Press Enter to exit...")
        return

    print("\n📊 Reading sensor data and saving to database...")
    print("📈 Live graph window will open now")
    print("   Press Ctrl+C to stop\n")
    print(f"{'Time':<22} {'Temp':>6} {'Humid':>6} {'Gas':>6} {'Therm':>6} {'Status'}")
    print("-" * 60)

    # Start live graph
    ani = animation.FuncAnimation(fig, update_graph, interval=2000)
    plt.show(block=False)

    # Main reading loop
    try:
        while True:
            if arduino.in_waiting > 0:
                raw_line = arduino.readline().decode('utf-8', errors='ignore')
                result   = parse_arduino_data(raw_line)

                if result:
                    temperature, humidity, gas, thermistor, status = result

                    # Save to database
                    timestamp = save_to_database(temperature, humidity, gas, thermistor, status)

                    # Update graph data
                    short_time = datetime.datetime.now().strftime("%H:%M:%S")
                    times.append(short_time)
                    temperatures.append(temperature)
                    gas_values.append(gas)

                    # Print to console
                    status_icon = "🔴 DANGER" if status == "DANGER" else "🟢 SAFE"
                    print(f"{timestamp}  {temperature:>6.1f} {humidity:>6.1f} {gas:>6} {thermistor:>6}  {status_icon}")

                    # Refresh graph
                    plt.pause(0.1)

    except KeyboardInterrupt:
        print("\n\n⏹ Stopped by user")
        print(f"✅ All data saved to: {DB_FILE}")
        arduino.close()

if __name__ == "__main__":
    main()