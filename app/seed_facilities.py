"""Venue and lab-equipment reference data (Round 3).

Facts stated in official GIKI documents are used as such and cited in `source_ref` (data_source 'official'); everything else is plausible
generated data (data_source 'synthetic') that does not contradict them. Lecture-hall names match the rooms used by the course catalogue
(app.seed_catalogue), and equipment is placed in the laboratories the Undergraduate Prospectus 2025 lists for each faculty.

Idempotent: new rows are inserted once; existing seed/synthetic rows only get missing attributes filled; rows changed by an administrator
(data_source 'admin') are never touched. Equipment in student custody is never modified.

  python -m app.cli seed-facilities
"""
import hashlib

from app import db
from app.services import audit
from app.services.actor import Actor

HB = "Student Handbook 2023-24, p. 65 (rules for A.H.A. Auditorium)"
GP = "Graduate Prospectus (2018 edition), p. 15 (seating capacity 535)"
UG = "Undergraduate Prospectus 2025"
NAB = f"{UG}, p. 15: New Academic Block with large lecture halls and conference rooms, fully air-conditioned"
_AHA_RULES = ("Prior approval from the Facilitation Department; no brochures on the walls; the organising society is responsible for "
              "vendors' sound and stage installations")
_LH_RULES = "Teaching takes priority: events only outside scheduled classes"

# venue_id, name, building, category, capacity, facilities, equipment, event_types, accessible, accessibility notes, open_from, open_until,
# requires_approval, restrictions, data_source, source_ref, description
VENUES = [
    ("AHA_AUDI", "Agha Hassan Abidi (A.H.A.) Auditorium", "Auditorium Block", "auditorium", 535, "stage, tiered_seating, air_conditioning, green_room",
     "sound_system, wireless_microphones, dual_projectors, stage_lighting", "conference, seminar, ceremony, cultural, debate, screening", True,
     "Ramp at the main entrance; wheelchair spaces in the front row", "08:00", "23:00", True, _AHA_RULES, "official", f"Capacity: {GP}; rules: {HB}",
     "The Institute's main auditorium for conferences, debates, declamation contests, dramas and concerts."),
    ("AHA_CONF", "A.H.A. Auditorium Block Conference Room", "Auditorium Block", "conference_room", 30, "boardroom_table, air_conditioning",
     "video_conferencing, presentation_display, microphones", "meeting, interview, seminar", True, "Ground-floor access", "08:00", "20:00", True,
     "Formal meetings and interviews; no food inside", "synthetic", f"Existence: {GP} ('a lavishly furnished conference room'); capacity and equipment estimated",
     "Furnished conference room in the auditorium block for formal meetings, interviews and panel discussions."),
    ("AHA_SEMINAR", "A.H.A. Auditorium Block Seminar & Workshop Room", "Auditorium Block", "seminar_hall", 80, "flexible_seating, air_conditioning, whiteboard",
     "projector, sound_system, microphones", "seminar, workshop, lecture, meeting", True, "Ground-floor access", "08:00", "21:00", True, None,
     "synthetic", f"Existence: {GP} ('a seminar/workshop'); capacity and equipment estimated",
     "Seminar and workshop room beside the auditorium, suited to talks, training sessions and society workshops."),
    ("FACULTY_CLUB", "Faculty Club - Sitting Hall", "Faculty Club", "social_space", 60, "lounge_seating, dining_room, air_conditioning, catering",
     "sound_system, projector", "social, dinner, reception, meeting", False, "Hilltop building; access by stairs from the car park", "10:00", "22:00", True,
     "Events require a faculty host; catering through the club only", "synthetic", f"Building, air-conditioning, sitting hall and dining room: {UG}, p. 17; capacity estimated",
     "Air-conditioned faculty club on the hill overlooking Tarbela, with a sitting hall and dining room for receptions and dinners."),
    ("NAB_LH1", "New Academic Block - Lecture Hall 1", "New Academic Block", "lecture_hall", 150, "tiered_seating, air_conditioning, whiteboard",
     "smart_board, projector, sound_system, lecture_recorder, tracking_camera", "lecture, seminar, workshop, screening", True, "Lift and ramp access", "08:00", "21:00", True,
     _LH_RULES, "synthetic", f"{NAB}; smart classroom equipment as described in the prospectus; capacity estimated",
     "Large smart lecture hall with an interactive digital board, lecture recording and tiered seating."),
    ("NAB_LH2", "New Academic Block - Lecture Hall 2", "New Academic Block", "lecture_hall", 120, "tiered_seating, air_conditioning, whiteboard",
     "smart_board, projector, sound_system, lecture_recorder", "lecture, seminar, workshop", True, "Lift and ramp access", "08:00", "21:00", True,
     _LH_RULES, "synthetic", f"{NAB}; capacity estimated", "Smart lecture hall for large classes, talks and training sessions."),
    ("NAB_LH3", "New Academic Block - Lecture Hall 3", "New Academic Block", "lecture_hall", 100, "air_conditioning, whiteboard",
     "smart_board, projector, microphones", "lecture, seminar, workshop, debate", True, "Lift and ramp access", "08:00", "21:00", True,
     _LH_RULES, "synthetic", f"{NAB}; capacity estimated", "Lecture hall with a smart board, suited to seminars, quizzes and debates."),
    ("NAB_CONF1", "New Academic Block - Conference Room 1", "New Academic Block", "conference_room", 24, "boardroom_table, air_conditioning",
     "video_conferencing, presentation_display", "meeting, interview", True, "Lift access", "08:00", "20:00", True, None, "synthetic", f"{NAB}; capacity estimated",
     "Conference room for committee meetings, interviews and online calls."),
    ("NAB_CONF2", "New Academic Block - Conference Room 2", "New Academic Block", "conference_room", 16, "boardroom_table, air_conditioning",
     "presentation_display, whiteboard", "meeting, interview, study", True, "Lift access", "08:00", "20:00", False, None, "synthetic", f"{NAB}; capacity estimated",
     "Small meeting room for project teams and society cabinets."),
    ("FCSE_LH1", "FCSE LH-1", "Faculty of Computer Science and Engineering", "lecture_hall", 80, "air_conditioning, whiteboard",
     "projector, sound_system", "lecture, seminar, workshop", True, "Ground floor", "08:00", "21:00", True, _LH_RULES, "synthetic",
     "Room name matches the course timetable; capacity estimated", "FCSE lecture room used for classes and departmental talks."),
    ("FCSE_LH2", "FCSE LH-2", "Faculty of Computer Science and Engineering", "lecture_hall", 70, "air_conditioning, whiteboard",
     "projector", "lecture, workshop, study", False, "First floor; stairs only", "08:00", "21:00", True, _LH_RULES, "synthetic",
     "Room name matches the course timetable; capacity estimated", "FCSE lecture room for classes, tutorials and study sessions."),
    ("FCSE_SEMINAR", "FCSE Seminar Hall", "Faculty of Computer Science and Engineering", "seminar_hall", 100, "air_conditioning, whiteboard",
     "projector, sound_system, microphones, video_conferencing", "seminar, workshop, conference, hackathon", True, "Ground floor", "08:00", "22:00", True, None,
     "synthetic", "Generated", "Seminar hall for FCSE talks, tech workshops and hackathon opening sessions."),
    ("FEE_LH1", "FEE LH-1", "Faculty of Electrical Engineering", "lecture_hall", 80, "air_conditioning, whiteboard", "projector, sound_system",
     "lecture, seminar, workshop", True, "Ground floor", "08:00", "21:00", True, _LH_RULES, "synthetic", "Room name matches the course timetable; capacity estimated",
     "FEE lecture room for classes and departmental talks."),
    ("FEE_SEMINAR", "FEE Seminar Room", "Faculty of Electrical Engineering", "seminar_hall", 60, "air_conditioning, whiteboard", "projector, microphones",
     "seminar, workshop, meeting", True, "Ground floor", "08:00", "21:00", True, None, "synthetic", "Generated", "Seminar room for FEE talks and IEEE branch workshops."),
    ("FME_LH1", "FME LH-1", "Faculty of Mechanical Engineering", "lecture_hall", 80, "air_conditioning, whiteboard", "projector, sound_system",
     "lecture, seminar, workshop", True, "Ground floor", "08:00", "21:00", True, _LH_RULES, "synthetic", "Room name matches the course timetable; capacity estimated",
     "FME lecture room for classes and departmental talks."),
    ("SMS_ROOM1", "SMS Room 1", "School of Management Sciences", "lecture_hall", 60, "air_conditioning, whiteboard", "projector",
     "lecture, seminar, meeting, debate", True, "Ground floor", "08:00", "21:00", True, _LH_RULES, "synthetic", "Room name matches the course timetable; capacity estimated",
     "Management Sciences classroom for case discussions, business-plan pitches and debates."),
    ("ITC_LAB", "GIKI IT Training Center - Training Lab", "GIKI IT Training Center", "lab", 40, "computers, air_conditioning, wifi",
     "projector, workstations", "workshop, hackathon, lab, lecture", True, "Ground floor", "09:00", "20:00", True, "Software installs only through the IT Training Center staff",
     "synthetic", f"Centre: {UG}, p. 9; room and capacity estimated", "Computer training lab of the GIKI IT Training Center for software workshops and certifications."),
    ("CATALYST_HUB", "The Catalyst (Incubation Center) - Co-working Hall", "Incubation Center", "event_space", 50, "flexible_seating, wifi, air_conditioning, whiteboard",
     "presentation_display, projector", "workshop, meeting, exhibition, hackathon, seminar", True, "Ground floor", "09:00", "21:00", True,
     "Entrepreneurship and start-up events; coordinate with the incubation team", "synthetic", "Incubation Center 'The Catalyst': UG Prospectus 2021, p. 8; hall and capacity estimated",
     "Co-working hall of the Institute's incubator for pitch days, start-up meetups and design sprints."),
    ("LIB_DISC", "Central Library - Discussion Room", "Central Library", "study_room", 12, "table_seating, air_conditioning, whiteboard, wifi",
     "presentation_display", "study, meeting", True, "Lift access", "08:00", "23:00", False, "Quiet study and group work only; no food",
     "synthetic", f"Central Library: {UG}; room and capacity estimated", "Bookable group-study room in the three-storey Central Library."),
    ("MESS_COMMON", "Central Mess Common Room", "Hostels", "social_space", 80, "lounge_seating, television", "television, sound_system",
     "social, screening, meeting", True, "Ground floor", "07:00", "23:00", True, "Hostel residents' events; outside meal times", "synthetic",
     "Mess common room seating up to 80: UG prospectus campus-life section; equipment estimated", "Hostel common room for screenings, society socials and gatherings."),
    ("SPORTS_HALL", "Sports Complex - Multipurpose Hall", "Sports Complex", "event_space", 400, "open_floor, flexible_seating, stage",
     "sound_system, stage_lighting", "cultural, exhibition, ceremony, social", True, "Ground-level entrance", "08:00", "23:00", True,
     "Sports schedule takes priority; floor protection required for stage events", "synthetic", "Sports Complex named in the prospectus; hall and capacity estimated",
     "Large indoor hall for exhibitions, career fairs, cultural nights and ceremonies."),
]

# the team's original rows get the missing attributes (their names/capacities are kept unless an official fact contradicts them)
SEED_UPDATES = {
    "CONF_RM_A": dict(building="Administration Block", equipment="video_conferencing, presentation_display", event_types="meeting, interview", wheelchair_accessible=True,
                      accessibility_notes="Ground floor", open_from="08:00", open_until="20:00"),
    "SEM_HALL_1": dict(building="Academic Block", equipment="projector, microphones, sound_system", event_types="seminar, lecture, workshop, conference, debate",
                       wheelchair_accessible=True, accessibility_notes="Ramp at the entrance", open_from="08:00", open_until="22:00"),
    "OAT_MAIN": dict(building="Open Air Theater", equipment="stage_lighting, sound_system", event_types="cultural, ceremony, screening, social",
                     wheelchair_accessible=True, accessibility_notes="Level path to the lower seating", open_from="10:00", open_until="23:30",
                     restrictions="Weather dependent; sound must end by 23:30"),
    "LAB_SE": dict(building="Faculty of Computer Science and Engineering", equipment="workstations, projector", event_types="hackathon, workshop, lab",
                   wheelchair_accessible=True, accessibility_notes="Ground floor", open_from="08:00", open_until="22:00", restrictions="Lab rules apply; no food or drinks"),
    "LAB_MEDS": dict(building="Faculty of Computer Science and Engineering", equipment="workstations, fpga_boards, oscilloscopes", event_types="workshop, lab, hackathon",
                     wheelchair_accessible=False, accessibility_notes="First floor; stairs only", open_from="08:00", open_until="21:00",
                     restrictions="Hardware handled under lab-engineer supervision"),
}


def _h(*parts) -> int:
    return int(hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest()[:12], 16)


def seed_venues(cur) -> dict:
    added = filled = 0
    cur.execute("UPDATE venues SET data_source='seed' WHERE data_source IS NULL")     # rows from seed_db.py (inserted after migration 015 on a new database)
    cols = ("venue_id, name, building, category, capacity, facilities, equipment, event_types, wheelchair_accessible, accessibility_notes, open_from, open_until, "
            "requires_approval, restrictions, data_source, source_ref, description")
    for v in VENUES:
        cur.execute(f"INSERT INTO venues ({cols}, exclusive, is_active) VALUES ({','.join(['%s'] * 17)}, TRUE, TRUE) ON CONFLICT (venue_id) DO NOTHING", v)
        if cur.rowcount:
            added += 1
        else:                                   # an existing team/generated row: fill what is missing, take official facts, never touch admin edits
            vid = v[0]
            data = dict(zip([c.strip() for c in cols.split(",")], v))
            cur.execute("SELECT * FROM venues WHERE venue_id=%s FOR UPDATE", (vid,))
            row = cur.fetchone()
            if row["data_source"] == "admin":
                continue
            upd = {k: data[k] for k in data if k != "venue_id" and data[k] not in (None, "") and row.get(k) in (None, "")}
            if data["data_source"] == "official":                     # an official fact replaces a team estimate (e.g. A.H.A. capacity 300 -> 535)
                upd.update({k: data[k] for k in ("name", "capacity", "restrictions", "data_source", "source_ref", "event_types", "building") if row.get(k) != data[k]})
            if upd:
                cur.execute(f"UPDATE venues SET {', '.join(k + '=%s' for k in upd)} WHERE venue_id=%s", [*upd.values(), vid])
                filled += 1
    for vid, data in SEED_UPDATES.items():
        cur.execute("SELECT * FROM venues WHERE venue_id=%s FOR UPDATE", (vid,))
        row = cur.fetchone()
        if not row or row["data_source"] == "admin":
            continue
        upd = {k: val for k, val in data.items() if val not in (None, "") and row.get(k) in (None, "")}
        if upd:
            cur.execute(f"UPDATE venues SET {', '.join(k + '=%s' for k in upd)} WHERE venue_id=%s", [*upd.values(), vid])
            filled += 1
    return {"venues_added": added, "venues_updated": filled}


# ── Equipment ──────────────────────────────────────────────
# (code, name, model, category, lab, count, quantity per asset, unit, description)
_FCSE_HW1, _FCSE_HW2 = "FCSE Hardware Lab 1", "FCSE Hardware Lab 2"
EQUIPMENT = [
    ("FPGA-B3", "FPGA development board", "Digilent Basys 3 (Xilinx Artix-7)", "FPGA Boards", _FCSE_HW1, 8, 1, "board",
     "Artix-7 FPGA board with switches, LEDs, seven-segment display and VGA; for digital design labs and projects."),
    ("FPGA-NX4", "FPGA development board", "Digilent Nexys A7-100T (Xilinx Artix-7)", "FPGA Boards", _FCSE_HW2, 4, 1, "board",
     "Larger Artix-7 board with DDR2, Ethernet and audio for senior design projects."),
    ("ATLAS200", "AI edge computing kit", "Huawei Atlas 200 DK", "AI & Edge Kits", _FCSE_HW2, 4, 1, "kit",
     "AI developer kit with an Ascend 310 processor and camera input for edge-AI projects."),
    ("ARD-UNO", "Arduino starter kit", "Arduino Uno R3 starter kit", "Microcontrollers", _FCSE_HW1, 12, 1, "kit",
     "Uno R3 board with breadboard, jumper wires, LEDs, resistors, buttons and basic sensors."),
    ("ARD-MEGA", "Arduino board", "Arduino Mega 2560 Rev3", "Microcontrollers", "Mechatronics Design Lab", 6, 1, "board",
     "Microcontroller board with 54 digital I/O pins for robotics and mechatronics projects."),
    ("ESP32", "Wi-Fi/Bluetooth microcontroller board", "Espressif ESP32-DevKitC", "Microcontrollers", "Embedded Systems Lab", 10, 1, "board",
     "Dual-core microcontroller with Wi-Fi and Bluetooth for IoT projects."),
    ("STM32", "ARM Cortex-M development board", "ST Nucleo-F446RE", "Microcontrollers", "Embedded Systems Lab", 8, 1, "board",
     "ARM Cortex-M4 board with on-board debugger for embedded systems courses."),
    ("RPI4", "Single-board computer", "Raspberry Pi 4 Model B (4 GB) kit", "Single-Board Computers", "Embedded Systems Lab", 8, 1, "kit",
     "Raspberry Pi 4 with case, power supply and 32 GB microSD card."),
    ("AVR-TR", "Microcontroller trainer", "AVR ATmega32 trainer board", "Trainers", "Microprocessor Systems Lab", 6, 1, "unit",
     "Trainer with LCD, keypad, LEDs and relays for microprocessor and interfacing labs."),
    ("LOGIC-TR", "Digital logic trainer", "Digital logic trainer with breadboard", "Trainers", "Digital Logic Design Lab", 8, 1, "unit",
     "Trainer with clock, switches, LED indicators and seven-segment displays for logic-gate experiments."),
    ("IC-74", "Digital IC kit", "74HC series logic IC kit (AND, OR, NOT, NAND, NOR, XOR, flip-flops, counters)", "Digital ICs & Logic Gates", _FCSE_HW1, 10, 60, "pcs",
     "Assorted 74HC logic gates, flip-flops, multiplexers, decoders and counters for digital logic labs."),
    ("GATES", "Logic gate IC pack", "74LS00/02/04/08/32/86 gate pack", "Digital ICs & Logic Gates", "Digital Logic Design Lab", 6, 30, "pcs",
     "Basic logic gate ICs (NAND, NOR, NOT, AND, OR, XOR) for combinational logic experiments."),
    ("LED", "LED assortment", "5 mm LED assortment (red, green, yellow, blue, white)", "Components", _FCSE_HW1, 6, 100, "pcs",
     "Assorted 5 mm LEDs with matching resistors for indicator and display circuits."),
    ("SEG7", "Seven-segment display pack", "Common-cathode 7-segment displays (single and 4-digit)", "Components", _FCSE_HW2, 5, 20, "pcs",
     "Seven-segment displays for counters, clocks and BCD decoder experiments."),
    ("COMP-KIT", "Electronic components kit", "Resistor, capacitor, diode and transistor assortment", "Components", "Analog Electronics Lab", 8, 500, "pcs",
     "Assorted passive and discrete components for analog circuit labs."),
    ("BREAD", "Breadboard", "830-point solderless breadboard", "Prototyping", _FCSE_HW1, 6, 10, "pcs",
     "Solderless breadboards for prototyping circuits."),
    ("JUMPER", "Jumper wire kit", "Male-male / male-female / female-female jumper wires", "Prototyping", _FCSE_HW2, 6, 120, "pcs",
     "Dupont jumper wires for breadboard and microcontroller connections."),
    ("SENSOR", "Sensor kit", "37-in-1 sensor module kit (ultrasonic, IR, temperature, humidity, light, motion)", "Sensors", "Embedded Systems Lab", 8, 37, "modules",
     "Common sensor modules for Arduino, ESP32 and Raspberry Pi projects."),
    ("IMU", "Motion sensor module", "MPU-6050 accelerometer/gyroscope module", "Sensors", "Robotics & Controls Lab", 6, 5, "pcs",
     "Six-axis inertial measurement units for balancing robots and motion tracking."),
    ("OSC-DS", "Digital storage oscilloscope", "Rigol DS1054Z (50 MHz, 4 channels)", "Oscilloscopes", "Analog Electronics Lab", 6, 1, "unit",
     "Four-channel 50 MHz oscilloscope for analog and digital signal measurements."),
    ("OSC-TBS", "Digital storage oscilloscope", "Tektronix TBS1052C (50 MHz, 2 channels)", "Oscilloscopes", "Measurement and Instrumentation Lab", 4, 1, "unit",
     "Two-channel oscilloscope for instrumentation and measurement labs."),
    ("FGEN", "Function generator", "Keysight EDU33212A (20 MHz, 2 channels)", "Function Generators", "Analog Electronics Lab", 6, 1, "unit",
     "Two-channel waveform generator for sine, square, triangle and arbitrary signals."),
    ("DMM", "Digital multimeter", "Fluke 115 True-RMS multimeter", "Multimeters", "Measurement and Instrumentation Lab", 10, 1, "unit",
     "Handheld true-RMS multimeter for voltage, current, resistance and continuity."),
    ("DMM-BENCH", "Bench multimeter", "GW Instek GDM-8341", "Multimeters", "Applied Physics Lab", 4, 1, "unit", "5½-digit bench multimeter for precise measurements."),
    ("PSU", "DC power supply", "GW Instek GPD-3303S (dual 0-30 V, 3 A)", "Power Supplies", "Analog Electronics Lab", 8, 1, "unit",
     "Triple-output programmable bench power supply."),
    ("PSU-LAB", "DC power supply", "Rigol DP832 (triple output)", "Power Supplies", "Applied Physics Lab", 4, 1, "unit", "Programmable triple-output bench power supply."),
    ("LCR", "LCR meter", "Keysight U1733C handheld LCR meter", "Instrumentation", "Measurement and Instrumentation Lab", 3, 1, "unit",
     "Measures inductance, capacitance and resistance of components."),
    ("LA", "Logic analyzer", "Saleae Logic Pro 8", "Instrumentation", "Microprocessor Systems Lab", 4, 1, "unit", "Eight-channel USB logic analyzer for protocol debugging."),
    ("SOLDER", "Soldering station", "Hakko FX-888D", "Tools", "Innovation and Makers Lab", 6, 1, "unit", "Temperature-controlled soldering station."),
    ("SDR", "Software-defined radio", "HackRF One (1 MHz-6 GHz)", "Communication & RF", "Communication Systems Lab", 4, 1, "unit",
     "Wide-band SDR transceiver for communication systems experiments."),
    ("SPEC", "Spectrum analyzer", "Rigol DSA815-TG (9 kHz-1.5 GHz)", "Communication & RF", "Communication Systems Lab", 2, 1, "unit",
     "Spectrum analyzer with tracking generator for RF measurements."),
    ("SW-CISCO", "Network switch", "Cisco Catalyst 2960-X 24-port", "Networking", "Cybersecurity Lab", 4, 1, "unit",
     "Managed layer-2 switch for VLAN and network security labs."),
    ("RTR-CISCO", "Router", "Cisco ISR 4321", "Networking", "Cybersecurity Lab", 3, 1, "unit", "Integrated services router for routing and firewall labs."),
    ("NET-TOOL", "Network cable tool kit", "RJ45 crimper, punch-down tool and cable tester", "Networking", "Cybersecurity Lab", 4, 1, "kit",
     "Tools for making and testing Ethernet cables."),
    ("WIFI-AP", "Wireless access point", "Ubiquiti UniFi U6 Lite", "Networking", "Cybersecurity Lab", 3, 1, "unit", "Wi-Fi 6 access point for wireless networking labs."),
    ("SERVO", "Servo and motor kit", "SG90 servos, 12 V DC motors and L298N drivers", "Robotics", "Robotics & Controls Lab", 6, 10, "pcs",
     "Actuators and motor drivers for robot and control experiments."),
    ("ROBOT", "Mobile robot kit", "2WD/4WD chassis robot kit with line-following sensors", "Robotics", "Robotics and Automation Lab", 5, 1, "kit",
     "Robot chassis with motors, wheels and sensors for autonomous-robot projects."),
    ("PRINT3D", "3D printer", "Creality Ender-3 V2", "Fabrication", "3D Printing Lab", 3, 1, "unit", "FDM 3D printer for prototyping parts."),
]


def _condition(code: str, i: int) -> tuple[str, str]:
    r = _h("cond", code, i) % 100
    if r < 4:
        return "damaged", "under_repair"
    return ("fair" if r < 20 else "good"), "available"


def seed_equipment(cur) -> dict:
    added = 0
    for code, name, model, category, lab, count, qty, unit, desc in EQUIPMENT:
        for i in range(1, count + 1):
            barcode = f"GIK-{code}-{i:02d}"
            cond, status = _condition(code, i)
            label = f"{name} ({model})" if qty == 1 else f"{name} ({model}, {qty} {unit})"
            cur.execute("""INSERT INTO lab_equipment (barcode, name, model, lab, category, quantity, unit, description, condition, status, data_source)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'synthetic') ON CONFLICT (barcode) DO NOTHING""",
                        (barcode, label[:150], model[:120], lab, category, qty, unit, desc, cond, status))
            if cur.rowcount:
                added += 1
                cur.execute("INSERT INTO equipment_custody_log (barcode, user_id, action, condition, note) VALUES (%s,NULL,'admin_update',%s,'added to inventory (seed)')",
                            (barcode, cond))
    # the team's original items: fill the new descriptive fields only
    cur.execute("UPDATE lab_equipment SET data_source='seed' WHERE data_source IS NULL")
    cur.execute("""UPDATE lab_equipment SET model = COALESCE(model, name), description = COALESCE(description, name)
                   WHERE data_source='seed' AND (model IS NULL OR description IS NULL)""")
    return {"equipment_added": added}


def seed(actor: Actor | None = None) -> dict:
    with db.tx() as cur:
        out = {**seed_venues(cur), **seed_equipment(cur)}
        audit.log(cur, actor, "facilities.seed", "facilities", "*", detail=out)
    return out
