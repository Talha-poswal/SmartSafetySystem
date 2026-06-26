
import tkinter as tk
from tkinter import ttk, messagebox
import serial
import serial.tools.list_ports
import sqlite3
import datetime
import threading
import time
from collections import deque
import matplotlib.pyplot as plt
import matplotlib.animation as animation
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
import matplotlib.patches as mpatches

# ── Settings ─────────────────────────────────────────────────
BAUD_RATE = 9600
DB_FILE   = "safety_data.db"

# ── Colors ────────────────────────────────────────────────────
BG_DARK    = "#1a1a2e"
BG_CARD    = "#16213e"
BG_CARD2   = "#0f3460"
ACCENT     = "#e94560"
GREEN      = "#00b894"
YELLOW     = "#fdcb6e"
WHITE      = "#ffffff"
GRAY       = "#a0a0b0"
RED        = "#ff4757"
BLUE       = "#74b9ff"

# ── Data buffers for live graph ───────────────────────────────
times        = deque(maxlen=20)
temperatures = deque(maxlen=20)
gas_values   = deque(maxlen=20)
therm_values = deque(maxlen=20)

# ── Global state ──────────────────────────────────────────────
arduino      = None
running      = False
total_records= 0
total_alerts = 0

# ════════════════════════════════════════════════════════════
#   DATABASE FUNCTIONS
# ════════════════════════════════════════════════════════════
def setup_database():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS sensor_data (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT NOT NULL,
        temperature REAL,
        humidity REAL,
        gas INTEGER,
        thermistor INTEGER,
        status TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS alert_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT NOT NULL,
        alert_type TEXT,
        temperature REAL,
        gas INTEGER,
        thermistor INTEGER)''')
    conn.commit()
    conn.close()

def save_to_database(temperature, humidity, gas, thermistor, status):
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''INSERT INTO sensor_data
        (timestamp,temperature,humidity,gas,thermistor,status)
        VALUES (?,?,?,?,?,?)''',
        (timestamp,temperature,humidity,gas,thermistor,status))
    if status == "DANGER":
        alert_type = ""
        if temperature > 40: alert_type += "HIGH_TEMP "
        if gas > 400:        alert_type += "GAS_LEAK "
        if thermistor > 700: alert_type += "THERM_HOT"
        c.execute('''INSERT INTO alert_log
            (timestamp,alert_type,temperature,gas,thermistor)
            VALUES (?,?,?,?,?)''',
            (timestamp,alert_type.strip(),temperature,gas,thermistor))
    conn.commit()
    conn.close()
    return timestamp

def parse_data(line):
    try:
        line = line.strip()
        if "TEMPERATURE" in line or line == "":
            return None
        parts = line.split(",")
        if len(parts) != 5:
            return None
        return float(parts[0]), float(parts[1]), int(parts[2]), int(parts[3]), parts[4].strip()
    except:
        return None

# ════════════════════════════════════════════════════════════
#   MAIN GUI CLASS
# ════════════════════════════════════════════════════════════
class SafetyDashboard:
    def __init__(self, root):
        self.root = root
        self.root.title("Smart Industrial Safety & Monitoring System")
        self.root.geometry("1200x750")
        self.root.configure(bg=BG_DARK)
        self.root.resizable(True, True)

        setup_database()
        self.build_ui()
        self.animate_graph()

    # ── Build Full UI ────────────────────────────────────────
    def build_ui(self):
        # ── TOP HEADER ──
        header = tk.Frame(self.root, bg=BG_CARD2, height=65)
        header.pack(fill="x", padx=0, pady=0)
        header.pack_propagate(False)

        tk.Label(header, text="⚙  SMART INDUSTRIAL SAFETY & MONITORING SYSTEM",
            font=("Arial", 16, "bold"), bg=BG_CARD2, fg=WHITE).pack(side="left", padx=20, pady=15)

        # ── CONNECTION BAR ──
        conn_bar = tk.Frame(self.root, bg=BG_DARK, height=50)
        conn_bar.pack(fill="x", padx=10, pady=5)
        conn_bar.pack_propagate(False)

        tk.Label(conn_bar, text="COM Port:", font=("Arial", 11, "bold"),
            bg=BG_DARK, fg=GRAY).pack(side="left", padx=(10,5), pady=10)

        self.port_var = tk.StringVar()
        self.port_combo = ttk.Combobox(conn_bar, textvariable=self.port_var, width=10,
            font=("Arial", 11), state="readonly")
        self.port_combo.pack(side="left", padx=5, pady=10)
        self.refresh_ports()

        tk.Button(conn_bar, text="⟳ Refresh", font=("Arial", 10),
            bg=BG_CARD2, fg=WHITE, relief="flat", cursor="hand2",
            command=self.refresh_ports).pack(side="left", padx=5)

        self.connect_btn = tk.Button(conn_bar, text="▶  START MONITORING",
            font=("Arial", 11, "bold"), bg=GREEN, fg=WHITE,
            relief="flat", cursor="hand2", padx=20,
            command=self.toggle_connection)
        self.connect_btn.pack(side="left", padx=15)

        self.status_label = tk.Label(conn_bar, text="● Disconnected",
            font=("Arial", 11, "bold"), bg=BG_DARK, fg=RED)
        self.status_label.pack(side="left", padx=10)

        self.time_label = tk.Label(conn_bar, text="",
            font=("Arial", 10), bg=BG_DARK, fg=GRAY)
        self.time_label.pack(side="right", padx=20)
        self.update_clock()

        # ── MAIN BODY ──
        body = tk.Frame(self.root, bg=BG_DARK)
        body.pack(fill="both", expand=True, padx=10, pady=5)

        # Left column
        left = tk.Frame(body, bg=BG_DARK, width=320)
        left.pack(side="left", fill="y", padx=(0,8))
        left.pack_propagate(False)

        # Right column
        right = tk.Frame(body, bg=BG_DARK)
        right.pack(side="left", fill="both", expand=True)

        # ── STAT CARDS ──
        self.build_stat_cards(left)

        # ── ALERT LOG ──
        self.build_alert_panel(left)

        # ── LIVE GRAPH ──
        self.build_graph(right)

        # ── DATA TABLE ──
        self.build_table(right)

    # ── Stat Cards ───────────────────────────────────────────
    def build_stat_cards(self, parent):
        cards_frame = tk.Frame(parent, bg=BG_DARK)
        cards_frame.pack(fill="x", pady=(0,8))

        stats = [
            ("🌡", "Temperature", "--°C",  ACCENT, "temp_val"),
            ("💨", "Gas Level",   "--",    YELLOW, "gas_val"),
            ("💧", "Humidity",    "--%",   BLUE,   "hum_val"),
            ("🔥", "Thermistor",  "--",    GREEN,  "therm_val"),
        ]

        for icon, label, default, color, attr in stats:
            card = tk.Frame(cards_frame, bg=BG_CARD, relief="flat")
            card.pack(fill="x", pady=3, ipady=8)

            tk.Label(card, text=icon, font=("Arial", 18),
                bg=BG_CARD, fg=color).pack(side="left", padx=12)

            info = tk.Frame(card, bg=BG_CARD)
            info.pack(side="left", fill="x", expand=True)

            tk.Label(info, text=label, font=("Arial", 9),
                bg=BG_CARD, fg=GRAY).pack(anchor="w")

            val_label = tk.Label(info, text=default,
                font=("Arial", 18, "bold"), bg=BG_CARD, fg=color)
            val_label.pack(anchor="w")
            setattr(self, attr, val_label)

        # Status card
        status_card = tk.Frame(cards_frame, bg=BG_CARD, relief="flat")
        status_card.pack(fill="x", pady=3, ipady=10)

        tk.Label(status_card, text="⚡", font=("Arial", 18),
            bg=BG_CARD, fg=WHITE).pack(side="left", padx=12)

        info2 = tk.Frame(status_card, bg=BG_CARD)
        info2.pack(side="left")
        tk.Label(info2, text="System Status", font=("Arial", 9),
            bg=BG_CARD, fg=GRAY).pack(anchor="w")
        self.system_status = tk.Label(info2, text="OFFLINE",
            font=("Arial", 18, "bold"), bg=BG_CARD, fg=GRAY)
        self.system_status.pack(anchor="w")

        # Records counter
        rec_frame = tk.Frame(cards_frame, bg=BG_DARK)
        rec_frame.pack(fill="x", pady=3)

        r1 = tk.Frame(rec_frame, bg=BG_CARD)
        r1.pack(side="left", fill="x", expand=True, padx=(0,4), ipady=6)
        tk.Label(r1, text="Total Records", font=("Arial", 8), bg=BG_CARD, fg=GRAY).pack()
        self.rec_label = tk.Label(r1, text="0", font=("Arial", 16, "bold"), bg=BG_CARD, fg=BLUE)
        self.rec_label.pack()

        r2 = tk.Frame(rec_frame, bg=BG_CARD)
        r2.pack(side="left", fill="x", expand=True, padx=(4,0), ipady=6)
        tk.Label(r2, text="Total Alerts", font=("Arial", 8), bg=BG_CARD, fg=GRAY).pack()
        self.alert_count_label = tk.Label(r2, text="0", font=("Arial", 16, "bold"), bg=BG_CARD, fg=RED)
        self.alert_count_label.pack()

    # ── Alert Panel ──────────────────────────────────────────
    def build_alert_panel(self, parent):
        alert_frame = tk.Frame(parent, bg=BG_CARD)
        alert_frame.pack(fill="both", expand=True, pady=(0,5))

        tk.Label(alert_frame, text="🚨  ALERT LOG",
            font=("Arial", 11, "bold"), bg=BG_CARD, fg=ACCENT).pack(anchor="w", padx=10, pady=8)

        self.alert_box = tk.Text(alert_frame, bg=BG_DARK, fg=ACCENT,
            font=("Courier", 9), relief="flat", state="disabled",
            wrap="word", height=10)
        self.alert_box.pack(fill="both", expand=True, padx=8, pady=(0,8))

    # ── Live Graph ───────────────────────────────────────────
    def build_graph(self, parent):
        graph_frame = tk.Frame(parent, bg=BG_CARD)
        graph_frame.pack(fill="both", expand=True, pady=(0,6))

        tk.Label(graph_frame, text="📈  LIVE SENSOR GRAPH",
            font=("Arial", 11, "bold"), bg=BG_CARD, fg=WHITE).pack(anchor="w", padx=10, pady=6)

        self.fig, (self.ax1, self.ax2) = plt.subplots(1, 2, figsize=(8, 2.5))
        self.fig.patch.set_facecolor(BG_CARD)

        for ax in [self.ax1, self.ax2]:
            ax.set_facecolor(BG_DARK)
            ax.tick_params(colors=GRAY, labelsize=7)
            for spine in ax.spines.values():
                spine.set_edgecolor(BG_CARD2)

        self.canvas = FigureCanvasTkAgg(self.fig, master=graph_frame)
        self.canvas.get_tk_widget().pack(fill="both", expand=True, padx=8, pady=(0,8))

    # ── Data Table ───────────────────────────────────────────
    def build_table(self, parent):
        table_frame = tk.Frame(parent, bg=BG_CARD)
        table_frame.pack(fill="x", pady=(0,5))

        tk.Label(table_frame, text="📋  LIVE DATA TABLE",
            font=("Arial", 11, "bold"), bg=BG_CARD, fg=WHITE).pack(anchor="w", padx=10, pady=6)

        cols = ("Timestamp", "Temp °C", "Humidity %", "Gas", "Thermistor", "Status")
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Dark.Treeview",
            background=BG_DARK, foreground=WHITE,
            fieldbackground=BG_DARK, rowheight=22,
            font=("Arial", 9))
        style.configure("Dark.Treeview.Heading",
            background=BG_CARD2, foreground=WHITE,
            font=("Arial", 9, "bold"))
        style.map("Dark.Treeview", background=[("selected", BG_CARD2)])

        self.tree = ttk.Treeview(table_frame, columns=cols,
            show="headings", height=6, style="Dark.Treeview")

        widths = [160, 80, 90, 70, 90, 90]
        for col, w in zip(cols, widths):
            self.tree.heading(col, text=col)
            self.tree.column(col, width=w, anchor="center")

        self.tree.tag_configure("danger", foreground=RED)
        self.tree.tag_configure("safe",   foreground=GREEN)

        scrollbar = ttk.Scrollbar(table_frame, orient="vertical",
            command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)

        self.tree.pack(side="left", fill="x", expand=True, padx=(8,0), pady=(0,8))
        scrollbar.pack(side="right", fill="y", pady=(0,8), padx=(0,8))

    # ── Animate Graph ────────────────────────────────────────
    def animate_graph(self):
        def update():
            self.ax1.clear()
            self.ax2.clear()

            for ax in [self.ax1, self.ax2]:
                ax.set_facecolor(BG_DARK)
                ax.tick_params(colors=GRAY, labelsize=7)
                for spine in ax.spines.values():
                    spine.set_edgecolor(BG_CARD2)

            if temperatures:
                self.ax1.plot(list(temperatures), color=ACCENT,
                    linewidth=2, marker='o', markersize=3)
                self.ax1.axhline(y=40, color=YELLOW, linestyle='--',
                    linewidth=1, label='Limit 40°C')
                self.ax1.fill_between(range(len(temperatures)),
                    list(temperatures), alpha=0.15, color=ACCENT)
                self.ax1.legend(fontsize=7, loc='upper left',
                    facecolor=BG_CARD, edgecolor=BG_CARD2, labelcolor=WHITE)

            self.ax1.set_title("Temperature (°C)", color=WHITE, fontsize=9, pad=4)
            self.ax1.set_ylim(0, 80)
            self.ax1.grid(True, alpha=0.15, color=GRAY)

            if gas_values:
                self.ax2.plot(list(gas_values), color=YELLOW,
                    linewidth=2, marker='s', markersize=3)
                self.ax2.axhline(y=400, color=ACCENT, linestyle='--',
                    linewidth=1, label='Limit 400')
                self.ax2.fill_between(range(len(gas_values)),
                    list(gas_values), alpha=0.15, color=YELLOW)
                self.ax2.legend(fontsize=7, loc='upper left',
                    facecolor=BG_CARD, edgecolor=BG_CARD2, labelcolor=WHITE)

            self.ax2.set_title("Gas Level (ADC)", color=WHITE, fontsize=9, pad=4)
            self.ax2.set_ylim(0, 1023)
            self.ax2.grid(True, alpha=0.15, color=GRAY)

            self.fig.tight_layout(pad=1.0)
            self.canvas.draw()
            self.root.after(2000, update)

        update()

    # ── Clock ────────────────────────────────────────────────
    def update_clock(self):
        now = datetime.datetime.now().strftime("%A, %d %B %Y   %H:%M:%S")
        self.time_label.config(text=now)
        self.root.after(1000, self.update_clock)

    # ── COM Port Refresh ─────────────────────────────────────
    def refresh_ports(self):
        ports = [p.device for p in serial.tools.list_ports.comports()]
        self.port_combo["values"] = ports
        if ports:
            self.port_combo.set(ports[0])

    # ── Connect / Disconnect ─────────────────────────────────
    def toggle_connection(self):
        global running, arduino
        if not running:
            port = self.port_var.get()
            if not port:
                messagebox.showerror("Error", "Please select a COM port!")
                return
            try:
                arduino = serial.Serial(port, BAUD_RATE, timeout=2)
                time.sleep(2)
                running = True
                self.connect_btn.config(text="⏹  STOP MONITORING", bg=RED)
                self.status_label.config(text=f"● Connected on {port}", fg=GREEN)
                threading.Thread(target=self.read_arduino, daemon=True).start()
            except Exception as e:
                messagebox.showerror("Connection Error", f"Cannot connect:\n{e}")
        else:
            running = False
            if arduino:
                arduino.close()
            self.connect_btn.config(text="▶  START MONITORING", bg=GREEN)
            self.status_label.config(text="● Disconnected", fg=RED)
            self.system_status.config(text="OFFLINE", fg=GRAY)

    # ── Read Arduino Data Thread ─────────────────────────────
    def read_arduino(self):
        global total_records, total_alerts
        while running:
            try:
                if arduino and arduino.in_waiting > 0:
                    raw    = arduino.readline().decode('utf-8', errors='ignore')
                    result = parse_data(raw)
                    if result:
                        temp, hum, gas, therm, status = result
                        timestamp = save_to_database(temp, hum, gas, therm, status)

                        # Update buffers
                        times.append(datetime.datetime.now().strftime("%H:%M:%S"))
                        temperatures.append(temp)
                        gas_values.append(gas)
                        therm_values.append(therm)

                        total_records += 1
                        if status == "DANGER":
                            total_alerts += 1

                        # Update UI on main thread
                        self.root.after(0, self.update_ui,
                            temp, hum, gas, therm, status, timestamp)
            except:
                pass
            time.sleep(0.1)

    # ── Update UI ────────────────────────────────────────────
    def update_ui(self, temp, hum, gas, therm, status, timestamp):
        # Update stat cards
        self.temp_val.config(text=f"{temp:.1f}°C",
            fg=RED if temp > 40 else ACCENT)
        self.gas_val.config(text=str(gas),
            fg=RED if gas > 400 else YELLOW)
        self.hum_val.config(text=f"{hum:.1f}%")
        self.therm_val.config(text=str(therm),
            fg=RED if therm > 700 else GREEN)

        # Update system status
        if status == "DANGER":
            self.system_status.config(text="⚠ DANGER!", fg=RED)
        else:
            self.system_status.config(text="✔ SAFE", fg=GREEN)

        # Update counters
        self.rec_label.config(text=str(total_records))
        self.alert_count_label.config(text=str(total_alerts))

        # Add to table
        tag = "danger" if status == "DANGER" else "safe"
        self.tree.insert("", 0, values=(
            timestamp, f"{temp:.1f}", f"{hum:.1f}",
            gas, therm, status), tags=(tag,))

        # Keep only 50 rows in table
        rows = self.tree.get_children()
        if len(rows) > 50:
            self.tree.delete(rows[-1])

        # Add to alert log
        if status == "DANGER":
            alert_msg = f"[{timestamp}]\n"
            if temp > 40:   alert_msg += f"  🌡 HIGH TEMP: {temp:.1f}°C\n"
            if gas > 400:   alert_msg += f"  💨 GAS LEAK: {gas}\n"
            if therm > 700: alert_msg += f"  🔥 THERM HOT: {therm}\n"
            alert_msg += "─" * 30 + "\n"

            self.alert_box.config(state="normal")
            self.alert_box.insert("1.0", alert_msg)
            self.alert_box.config(state="disabled")

# ════════════════════════════════════════════════════════════
#   LAUNCH APP
# ════════════════════════════════════════════════════════════
if __name__ == "__main__":
    root = tk.Tk()
    app  = SafetyDashboard(root)
    root.mainloop()