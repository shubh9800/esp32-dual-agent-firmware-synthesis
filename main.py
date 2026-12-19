import os
import re
import csv
import json
import time
import subprocess
from datetime import datetime
import serial
import speech_recognition as sr
from groq import Groq

# ==========================================
# 1. CONFIGURATION
# ==========================================
GROQ_API_KEY = "ENTER_YOUR_API"
COM_PORT = "COM5"
HARDWARE_CONNECTED = True

groq_client = Groq(api_key=GROQ_API_KEY)
AGENT_1_MODEL = "openai/gpt-oss-120b"   # Universal Embedded C++ Coder
AGENT_2_MODEL = "qwen/qwen3.8-27b"      # Cross-Model Silicon Safety & Sequential Negotiator

CSV_FILE = "C:\\ESP32_AI\\experiment_results.csv"
ARDUINO_CLI = "C:\\ESP32_AI\\arduino-cli.exe"
SKETCH_DIR = "C:\\ESP32_AI\\sketch"

# ==========================================
# 2. UNIVERSAL & SEQUENTIAL PROMPTS
# ==========================================
AGENT_1_PROMPT = """
You are Agent 1, a universal ESP32 embedded C++ firmware engineer capable of writing code for ANY ESP32-compatible sensor, actuator, display, or bus protocol (GPIO, PWM, ADC, I2C, SPI, UART).
You understand English, Hindi, and Hinglish commands—including subtle linguistic nuances (e.g., "180 degree ghumao" = direct jump to 180 deg, whereas "180 degree tak ghumao" = smooth gradual sweep up to 180 deg).

UNIVERSAL PIN & COMPONENT RULES:
1. If the user specifies a pin (e.g., "pin 15", "GPIO 14"), use that exact pin.
2. If the user does NOT specify a pin, choose the most standard safe ESP32 DevKit GPIO pin for that component:
   - SG90 Servo Motor: GPIO 13 (requires `#include <ESP32Servo.h>`; do NOT call `detach()`; use `delay(600)` after moves to prevent USB brownout).
   - Active Buzzer: GPIO 5 (Active-Low: `LOW` = ON, `HIGH` = OFF; end `HIGH` at end of `setup()`).
   - I2C Devices (OLED, MPU6050, BME280): SDA = GPIO 21, SCL = GPIO 22.
   - SPI Devices: MOSI = 23, MISO = 19, SCK = 18, CS = 5.
   - General Digital/PWM/ADC: Safe GPIOs (e.g., 4, 14, 15, 16, 17, 25, 26, 27, 32, 33).
3. INITIALIZE SERIAL AT TOP OF setup(): `Serial.begin(115200);`
4. FINITE EXECUTION: Put finite actions inside `void setup()` and leave `void loop()` COMPLETELY EMPTY (unless continuous monitoring was explicitly requested).
5. CLOSED-LOOP HARDWARE ACKNOWLEDGEMENT:
   - As the VERY LAST LINE of `void setup()`, print exact confirmation:
     `Serial.println("HW_EXECUTION_COMPLETE");`

Output ONLY raw, compilable C++ code. No markdown formatting or explanations.
"""

AGENT_2_PROMPT = """
You are Agent 2, a Universal ESP32 Hardware & Electronics Safety Auditor.
Analyze the exact component the user is talking about, what action/values they want, and the ESP32 pin being used.

RULES (RESOLVE ONE ISSUE AT A TIME):
1. First, check if the ESP32 pin is electrically valid: ONLY GPIO 34, 35, 36, 39 (input-only) and GPIO 6, 7, 8, 9, 10, 11 (SPI flash) are forbidden. ALL other GPIOs (including GPIO 2, 4, 5, 12, 13, 14, 15, 16, 17, 18, 19, 21, 22, 23, 25, 26, 27, 32, 33) are 100% SAFE and VALID—never block them! If the requested pin is forbidden (or if the user's custom choice in USER_APPROVED_PLAN is forbidden), ask ONLY about switching to a safe pin first. Provide 4 diverse safe GPIO options (and if the user rejected or failed previous options in REJECTED_OPTIONS, do NOT repeat those same pins—suggest 4 DIFFERENT safe GPIOs).
2. Second, check if the requested action, value, speed, angle, voltage, or timing makes physical and electrical sense for that specific component's real-world hardware limits. If anything is physically impossible, unsafe, or out of range (and not yet resolved in USER_APPROVED_PLAN), explain the exact problem in 1 clear sentence and generate 4 practical, diverse options tailored specifically to that component (do NOT repeat any option in REJECTED_OPTIONS).
3. Whenever you need user input for Rule 1 or Rule 2, output ONLY this JSON (no extra text):
   {
     "status": "NEGOTIATE",
     "reason": "Clear 1-sentence explanation of the exact issue",
     "options": ["Option 1", "Option 2", "Option 3", "Option 4"]
   }
4. Once both the pin and component behavior are safe and resolved, ensure all libraries are strictly compatible with ESP32 Arduino Core 3.x (never use AVR-only headers), never allow infinite `while(1)` loops unless explicitly requested, put `Serial.begin(115200);` at the top of `setup()` and `Serial.println("HW_EXECUTION_COMPLETE");` as the final line of `setup()`, and output ONLY the final raw C++ code.
"""
STOP_CODE = """
void setup() {
  Serial.begin(115200);
  pinMode(5, OUTPUT);
  digitalWrite(5, HIGH);
  Serial.println("HW_EXECUTION_COMPLETE");
}
void loop() {}
"""

COMMON_HEADER_TO_LIB = {
    "ESP32Servo.h": "ESP32Servo",
    "DHT.h": "DHT sensor library",
    "Adafruit_SSD1306.h": "Adafruit SSD1306",
    "Adafruit_GFX.h": "Adafruit GFX Library",
    "Adafruit_NeoPixel.h": "Adafruit NeoPixel",
    "FastLED.h": "FastLED",
    "LiquidCrystal_I2C.h": "LiquidCrystal I2C",
    "MPU6050.h": "MPU6050",
    "NewPing.h": "NewPing",
    "OneWire.h": "OneWire",
    "DallasTemperature.h": "DallasTemperature",
    "Adafruit_BME280.h": "Adafruit BME280 Library"
}

def auto_install_missing_library(compiler_stderr, adaptations):
    match = re.search(r"fatal error:\s*([^\s:]+\.h):\s*No such file or directory", compiler_stderr)
    if not match:
        return False
    missing_header = match.group(1)
    lib_query = COMMON_HEADER_TO_LIB.get(missing_header, missing_header.replace(".h", "").replace("_", " "))
    print(f"[AUTO-LIB] Missing header '{missing_header}' detected! Installing '{lib_query}'...")
    install_cmd = [ARDUINO_CLI, "lib", "install", lib_query]
    res = subprocess.run(install_cmd, capture_output=True, text=True)
    if res.returncode == 0:
        msg = f"Auto-installed library '{lib_query}' (for {missing_header})"
        print(f"[AUTO-LIB SUCCESS] {msg}")
        adaptations.append(msg)
        return True
    return False

def init_csv():
    if not os.path.exists(CSV_FILE):
        with open(CSV_FILE, mode="w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "Trial_Number", "Timestamp", "Input_Mode", "User_Command",
                "Compile_Status", "Hardware_ACK", "System_Adaptations",
                "Agent_1_Draft_Code", "Agent_2_Final_Code", "Compiler_Error_Log"
            ])

def get_next_trial_number():
    if not os.path.exists(CSV_FILE):
        return 1
    with open(CSV_FILE, mode="r", encoding="utf-8") as f:
        reader = csv.reader(f)
        rows = list(reader)
        return max(1, len(rows))

def log_result(trial_num, input_mode, command, status, hw_ack, adaptations_str, code_1, code_2, error_log):
    with open(CSV_FILE, mode="a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            trial_num,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            input_mode,
            command,
            status,
            hw_ack,
            adaptations_str,
            code_1,
            code_2,
            error_log
        ])

def wait_for_esp32_ack(timeout_sec=15):
    print(f"[Hardware Feedback] Triggering single clean run & listening on {COM_PORT}...")
    try:
        ser = serial.Serial()
        ser.port = COM_PORT
        ser.baudrate = 115200
        ser.timeout = 1
        ser.dtr = False
        ser.rts = False
        ser.open()
        ser.rts = True
        time.sleep(0.1)
        ser.rts = False
        start_time = time.time()
        while time.time() - start_time < timeout_sec:
            line = ser.readline().decode("utf-8", errors="ignore").strip()
            if "HW_EXECUTION_COMPLETE" in line:
                print("[COMPLETE SUCCESSFUL] ESP32 executed the firmware and sent confirmation!")
                ser.close()
                return "CONFIRMED"
        ser.close()
        print("[TIMEOUT] Upload succeeded, but no completion signal received within 15s.")
        return "NO_ACK"
    except Exception as e:
        print(f"[SERIAL READ ERROR]: {e}")
        return "SERIAL_ERR"

def compile_with_self_healing(code_str, user_command, adaptations):
    sketch_path = os.path.join(SKETCH_DIR, "sketch.ino")
    current_code = code_str

    for attempt in range(1, 3):
        with open(sketch_path, "w", encoding="utf-8") as f:
            f.write(current_code)

        print(f"[Arduino CLI] Compiling (Attempt {attempt}/2)...")
        compile_cmd = [ARDUINO_CLI, "compile", "--fqbn", "esp32:esp32:esp32", SKETCH_DIR]
        compile_result = subprocess.run(compile_cmd, capture_output=True, text=True)

        if compile_result.returncode == 0:
            print("[SUCCESS] Compilation Passed!")
            if HARDWARE_CONNECTED:
                print(f"[Arduino CLI] Uploading to {COM_PORT}...")
                upload_cmd = [ARDUINO_CLI, "upload", "-p", COM_PORT, "--fqbn", "esp32:esp32:esp32", SKETCH_DIR]
                upload_result = subprocess.run(upload_cmd, capture_output=True, text=True)
                if upload_result.returncode == 0:
                    print("[UPLOADED] Code flashed to ESP32.")
                    hw_ack = wait_for_esp32_ack(timeout_sec=15)
                    return "PASS", hw_ack, current_code, ""
                else:
                    err = upload_result.stderr.strip()
                    print("[UPLOAD ERROR]:", err)
                    return "UPLOAD_FAIL", "N/A", current_code, err
            return "PASS", "DRY_RUN", current_code, ""

        err = compile_result.stderr.strip()
        print(f"[COMPILE ERROR on Attempt {attempt}]:", err[:220])

        if attempt == 1:
            if auto_install_missing_library(err, adaptations):
                continue
            print("[SELF-HEAL] Asking Agent 2 to repair compiler error automatically...")
            heal_prompt = (
                f"User Request: {user_command}\n"
                f"Compiler error:\n{err[:600]}\n\n"
                f"Broken Code:\n{current_code}\n\n"
                "Fix the compiler error while preserving all silicon safety rules and Serial.println(\"HW_EXECUTION_COMPLETE\"); at the end of setup(). Output ONLY raw fixed C++ code."
            )
            current_code = clean_output(call_agent(heal_prompt, AGENT_2_PROMPT, AGENT_2_MODEL, 0.1))
            adaptations.append(f"Self-healed compiler error: {err.splitlines()[0][:80]}")

    return "COMPILE_FAIL", "N/A", current_code, err
def call_agent(prompt_text, system_instruction, model_name, temp):
    extra_args = {"reasoning_effort": "low"} if ("gpt-oss" in model_name or "qwen" in model_name) else {}
    completion = groq_client.chat.completions.create(
        model=model_name,
        messages=[
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": prompt_text}
        ],
        temperature=temp,
        **extra_args
    )
    return completion.choices[0].message.content

def clean_output(raw_text):
    cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL).strip()
    cleaned = re.sub(r"^```[a-zA-Z]*\n", "", cleaned)
    cleaned = re.sub(r"\n```$", "", cleaned)
    return cleaned.strip()

def get_user_command(trial_num):
    print(f"\n==================== TRIAL #{trial_num} ====================")
    typed_input = input("Type command & press ENTER (or press [ENTER] to speak | 'stop' | 'exit'): ").strip()
    if typed_input:
        return typed_input, "Typed"

    recognizer = sr.Recognizer()
    recognizer.pause_threshold = 1.0
    recognizer.non_speaking_duration = 0.5

    with sr.Microphone() as source:
        recognizer.adjust_for_ambient_noise(source, duration=0.4)
        print("SPEAK NOW... (Auto-stops 1s after you finish | Pauses if silent for 6s)")
        try:
            audio = recognizer.listen(source, timeout=6, phrase_time_limit=None)
            print("Processing speech...")
            text = recognizer.recognize_google(audio, language="en-IN")
            print(f"You said: '{text}'")
            return text, "Voice"
        except sr.WaitTimeoutError:
            print("No speech detected — Returning to prompt.")
            return "", "Voice"
        except sr.UnknownValueError:
            print("Could not understand audio — Returning to prompt.")
            return "", "Voice"
        except Exception as e:
            print(f"Mic error ({e}) — Returning to prompt.")
            return "", "Voice"

def run_lab():
    init_csv()
    print("==========================================================")
    print("  ZERO-CONFIG UNIVERSAL ESP32 MULTI-AGENT LAB")
    print(f"  Auto-Saving All Trials To: {CSV_FILE}")
    print("==========================================================")

    while True:
        trial_num = get_next_trial_number()
        user_command, input_mode = get_user_command(trial_num)

        if not user_command:
            continue

        cmd_lower = user_command.lower()
        if cmd_lower in ("exit", "quit", "bahar niklo"):
            print(f"\n[Session Ended] All data saved in {CSV_FILE}")
            break
        elif cmd_lower in ("stop", "ruko", "band karo", "sab band"):
            print("\n[EMERGENCY STOP] Putting outputs in safe idle state...")
            compile_with_self_healing(STOP_CODE, "stop", [])
            continue

        adaptations = []
        try:
            print("[Agent 1] Generating universal C++ draft...")
            code_1 = clean_output(call_agent(f"User Command: {user_command}", AGENT_1_PROMPT, AGENT_1_MODEL, 0.2))

            print("[Agent 2] Auditing silicon rules & physical constraints...")
            audit_raw = clean_output(call_agent(
                f"User Request: {user_command}\n\nAgent 1 Proposed Code:\n{code_1}",
                AGENT_2_PROMPT, AGENT_2_MODEL, 0.1
            ))

            final_code = audit_raw

            approved_steps = []
            rejected_options = []
            while audit_raw.startswith("{") and '"NEGOTIATE"' in audit_raw:
                try:
                    neg_data = json.loads(audit_raw)
                    print(f"\n[HARDWARE LIMITATION / SAFETY INTERLOCK]\nReason: {neg_data.get('reason', 'Constraint violation')}")
                    options = neg_data.get("options", [])
                    for idx, opt in enumerate(options, 1):
                        print(f"  {idx} -> {opt}")
                    custom_num = len(options) + 1
                    print(f"  {custom_num} -> Type your own custom choice")
                    print("  no -> Abort command")

                    choice = input(f"Select option (1-{custom_num} or 'no' to abort): ").strip()
                    if choice.lower() in ("no", "n", "abort"):
                        print("[ABORTED] Command cancelled by user. Logged to CSV.")
                        log_result(trial_num, input_mode, user_command, "ABORTED", "N/A", "ABORTED_BY_USER", code_1, "", neg_data.get("reason", ""))
                        final_code = None
                        break
                    elif choice.isdigit() and 1 <= int(choice) <= len(options):
                        selected_plan = options[int(choice) - 1]
                    elif choice == str(custom_num):
                        selected_plan = input("Enter your custom choice: ").strip()
                        rejected_options.extend(options)
                    else:
                        selected_plan = choice
                        rejected_options.extend(options)

                    approved_steps.append(selected_plan)
                    pin_match = re.search(r"(?:gpio|pin)\s*(\d+)", selected_plan, re.IGNORECASE)
                    if pin_match:
                        code_1 = re.sub(r"\b(?:6|7|8|9|10|11|34|35|36|39)\b", pin_match.group(1), code_1)

                    adaptations.append(f"HITL Step {len(approved_steps)}: {selected_plan}")
                    print("[Agent 2] Validating your choice & checking next constraint...")
                    audit_raw = clean_output(call_agent(
                        f"Original Request: {user_command}\n"
                        f"RESOLVED_USER_CHOICES (ALREADY APPROVED — DO NOT ASK ABOUT THESE AGAIN, APPLY THEM DIRECTLY): {' ; '.join(approved_steps)}\n"
                        f"REJECTED_OPTIONS: {rejected_options}\n\n"
                        f"Draft Code to Update:\n{code_1}",
                        AGENT_2_PROMPT, AGENT_2_MODEL, 0.1
                    ))
                    final_code = audit_raw
                except json.JSONDecodeError:
                    break

            if final_code is None:
                continue

            status, hw_ack, final_code, err_log = compile_with_self_healing(final_code, user_command, adaptations)

            print("\n--- Final Audited Code ---")
            print(final_code)

            print("\n==========================================================")
            print("  [AUTONOMOUS SYSTEM ADAPTATION REPORT]")
            if adaptations:
                for i, item in enumerate(adaptations, 1):
                    print(f"  {i}. {item}")
            else:
                print("  No extra system changes needed — executed directly.")
            print("==========================================================")

            adaptations_summary = " | ".join(adaptations) if adaptations else "NONE"
            log_result(trial_num, input_mode, user_command, status, hw_ack, adaptations_summary, code_1, final_code, err_log)
            print(f"[SAVED] Trial #{trial_num} ({input_mode} | Compile: {status} | Hardware: {hw_ack}) logged!")

        except Exception as e:
            print(f"[ERROR on Trial #{trial_num}]: {e}")

if __name__ == "__main__":
    run_lab()

