"""Complete course details: description, instructor, lecture room and lab for every course.

Owner decision (2026-12-10): no course detail is left blank because official information is missing.
* Descriptions: the official GIKI description when one can be found (current prospectus first; an older edition only when the course
  title still matches, so a re-used code never inherits another course's text); otherwise a default written from the course's title,
  code level, department, laboratory component, prerequisites and degree plans (`description_source='generated'`).
* Instructors: fictional names per department (the official sources publish no instructor-course assignments, and real staff are not
  attached to courses they may not teach). A generated name is discarded if it occurs anywhere in the indexed official documents.
* Rooms: department lecture rooms with plausible numbers (projects: a department lab); lab rooms use the laboratory names the Undergraduate Prospectus 2025 lists for
  each faculty (FCSE p. 35, FEE p. 99, FMCE p. 144/172, FME p. 199, Civil p. 225), matched to the course's subject.
* Offered courses never share an instructor or a room at the same time. Lecture and lab of a course share the instructor (the prospectus:
  labs are supervised by the course instructor).
Everything written here is marked `staffing_source='synthetic'` / `description_source='generated'`; values entered by the academic
office (`'registrar'` / `'admin'`) are never changed. Deterministic and idempotent.

  python -m app.cli complete-catalogue
"""
import hashlib
import random
import re

from app import db
from app.services import audit
from app.services.actor import Actor

_FCSE = "Faculty of Computer Science and Engineering"
DEPARTMENTS = {
    "FCSE": {"name": _FCSE, "area": "computing", "rooms": [f"FCSE LH-{i}" for i in range(1, 7)],
             "labs": ["Artificial Intelligence Laboratory", "Data Analytics Laboratory", "Software Engineering Laboratory", "Cybersecurity Lab",
                      "Intelligent Computing and Research (ICAR) Laboratory", "FCSE Hardware Lab 1", "FCSE Hardware Lab 2", "Embedded Systems Lab"]},
    "FEE": {"name": "Faculty of Electrical Engineering", "area": "electrical engineering", "rooms": [f"FEE LH-{i}" for i in range(1, 6)],
            "labs": ["Wave Propagation and Antennas Lab", "Electric Machines Lab", "Digital Logic Design Lab", "Analog Electronics Lab", "Robotics & Controls Lab",
                     "Communication Systems Lab", "Signal Processing Simulation Lab", "AI & Autonomous Systems Lab", "Microprocessor Systems Lab",
                     "Digital System Design Lab", "Measurement and Instrumentation Lab", "Power Electronics Lab", "Industrial Automation Lab",
                     "Power Transmission and Energy Lab", "Power Distribution and Utilization (PDU) Lab", "Power System Protection Lab", "High Voltage Engineering Lab"]},
    "FME": {"name": "Faculty of Mechanical Engineering", "area": "mechanical engineering", "rooms": [f"FME LH-{i}" for i in range(1, 5)],
            "labs": ["Computational Mechanics Lab", "Fluid Mechanics Lab", "Heat Transfer, Refrigeration and Air Conditioning Lab", "Heat Engine Lab",
                     "Solid Mechanics Lab", "Sub and Super-Sonic Wind Tunnel Lab", "CNC Training Lab", "CNC Industrial Lab", "Mechanical Workshop",
                     "Mechanical Vibration and Control Systems Lab", "Electronics and Instrumentation Lab", "Mechatronics Design Lab", "Composite Structures Lab",
                     "Welding and Metal Printing Lab", "Printed Electronics Lab", "3D Printing Lab", "Robotics and Automation Lab", "Electric Vehicle Technology Lab"]},
    "CIVIL": {"name": "Department of Civil Engineering", "area": "civil engineering", "rooms": [f"CED Room {i}" for i in (101, 102, 103, 104)],
              "labs": ["Mechanics of Structures Lab", "Highway Engineering Lab", "Geotechnical Engineering Lab", "Concrete and Construction Materials Lab",
                       "Surveying and Geomatics Lab", "Environmental Engineering Lab", "Fluid Mechanics and Hydrology Lab", "Hydraulics Engineering Lab",
                       "Computing and Simulation Lab", "AR/VR and Construction Automation Lab"]},
    "CHEM": {"name": "Faculty of Materials and Chemical Engineering", "area": "chemical engineering", "rooms": [f"FMCE LH-{i}" for i in range(1, 4)],
             "labs": ["Particle Technology Lab", "Thermodynamics Lab", "Reaction Engineering Lab", "Heat and Mass Transfer Lab", "Fluid Mechanics Lab (Chemical)",
                      "Environmental Engineering Lab (Chemical)", "Instrumentation and Process Control Lab", "Process Modelling and Simulation Lab",
                      "Natural Gas Processing and Piping Lab", "Integrated Petroleum Engineering Lab"]},
    "MAT": {"name": "Faculty of Materials and Chemical Engineering", "area": "materials engineering", "rooms": [f"FMCE LH-{i}" for i in range(4, 6)],
            "labs": ["Materials Characterization Lab", "Metallography and Optical Microscopy Lab", "Thin Film Lab", "Nanomaterials Synthesis Lab",
                     "Welding, Joining and Metal 3D Printing Lab", "Corrosion and Protective Coatings Lab"]},
    "SMS": {"name": "School of Management Sciences", "area": "management sciences", "rooms": [f"SMS Room {i}" for i in (1, 2, 3, 4, 5)],
            "labs": ["SMS Computer Lab", "SMS Language Lab"]},
    "SCI": {"name": "Faculty of Basic Sciences", "area": "mathematics and the sciences", "rooms": [f"FBS LH-{i}" for i in range(1, 6)],
            "labs": ["Applied Physics Lab", "Innovation and Makers Lab", "Chemistry Lab"]},
}
_PREFIX = {"CS": "FCSE", "AI": "FCSE", "CE": "FCSE", "SE": "FCSE", "CY": "FCSE", "DS": "FCSE", "EE": "FEE", "ME": "FME", "CV": "CIVIL",
           "CH": "CHEM", "MM": "MAT", "MS": "SMS", "HM": "SMS", "HU": "SMS", "MT": "SCI", "ES": "SCI", "PH": "SCI", "IF": "SCI"}
_AREA = {"CS": "computer science", "AI": "artificial intelligence", "CE": "computer engineering", "SE": "software engineering", "CY": "cyber security",
         "DS": "data science", "EE": "electrical engineering", "ME": "mechanical engineering", "CV": "civil engineering", "CH": "chemical engineering",
         "MM": "materials engineering", "MS": "management sciences", "HM": "humanities and social sciences", "HU": "humanities",
         "MT": "mathematics", "ES": "mathematics and engineering sciences", "PH": "physics", "IF": "engineering design and prototyping"}
# subject words -> preferred laboratory (checked before word overlap with the lab names)
_LAB_RULES = [
    (r"intelligen|machine learning|neural|vision|natural language|\bai\b|robot", ["Artificial Intelligence Laboratory", "AI & Autonomous Systems Lab", "Robotics and Automation Lab"]),
    (r"data|database|mining|analytics|warehous|visuali", ["Data Analytics Laboratory"]),
    (r"secur|forensic|hacking|crypt|network", ["Cybersecurity Lab", "Communication Systems Lab"]),
    (r"digital logic|microprocessor|embedded|organization|assembly|architecture|fpga|system design", ["FCSE Hardware Lab 1", "FCSE Hardware Lab 2", "Embedded Systems Lab", "Digital Logic Design Lab", "Microprocessor Systems Lab"]),
    (r"parallel|distributed|high performance", ["Intelligent Computing and Research (ICAR) Laboratory"]),
    (r"programming|software|web|mobile|compiler|operating|algorithm|object|devops|development|unix|computing", ["Software Engineering Laboratory", "Artificial Intelligence Laboratory", "Data Analytics Laboratory"]),
    (r"physics", ["Applied Physics Lab"]), (r"makers|innovation|workshop|prototyp", ["Innovation and Makers Lab", "Mechanical Workshop"]),
    (r"chemistry", ["Chemistry Lab"]), (r"communication skills|writing|english|expository", ["SMS Language Lab"]),
    (r"circuit|electronic", ["Analog Electronics Lab", "Electronics and Instrumentation Lab"]), (r"signal", ["Signal Processing Simulation Lab"]),
    (r"control", ["Robotics & Controls Lab", "Mechanical Vibration and Control Systems Lab", "Instrumentation and Process Control Lab"]),
    (r"power|energy|machine", ["Power Transmission and Energy Lab", "Electric Machines Lab"]),
    (r"survey|geomatic|geo ?informatic", ["Surveying and Geomatics Lab"]), (r"concrete|construction", ["Concrete and Construction Materials Lab"]),
    (r"soil|geotechn|foundation", ["Geotechnical Engineering Lab"]), (r"hydrolog|hydraul", ["Fluid Mechanics and Hydrology Lab", "Hydraulics Engineering Lab"]),
    (r"heat|thermo", ["Heat Transfer, Refrigeration and Air Conditioning Lab", "Thermodynamics Lab", "Heat and Mass Transfer Lab", "Heat Engine Lab"]),
    (r"fluid", ["Fluid Mechanics Lab", "Fluid Mechanics Lab (Chemical)"]), (r"solid|structur", ["Solid Mechanics Lab", "Mechanics of Structures Lab"]),
    (r"material|nano|metal", ["Materials Characterization Lab", "Nanomaterials Synthesis Lab", "Metallography and Optical Microscopy Lab"]),
]
_STOP = {"lab", "laboratory", "and", "of", "the", "in", "for", "to", "with", "i", "ii", "iii", "iv", "design", "engineering", "systems", "system"}
_FIRST_M = ["Ahmed", "Usman", "Hamza", "Bilal", "Fahad", "Imran", "Kamran", "Naveed", "Saad", "Tariq", "Zeeshan", "Faisal", "Junaid", "Asad", "Waqas",
            "Adnan", "Haris", "Shoaib", "Nadeem", "Omer", "Rehan", "Salman", "Danish", "Kashif"]
_FIRST_F = ["Ayesha", "Fatima", "Sana", "Hira", "Mahnoor", "Rabia", "Saima", "Nida", "Amna", "Zainab", "Maryam", "Sadia", "Iqra", "Huma", "Mehwish",
            "Anum", "Sobia", "Kiran", "Rida", "Shazia"]
_LAST = ["Siddiqui", "Qureshi", "Malik", "Butt", "Chaudhry", "Mirza", "Sheikh", "Abbasi", "Durrani", "Hashmi", "Rizvi", "Zaidi", "Khattak", "Afridi",
         "Baig", "Javed", "Rana", "Niazi", "Bhatti", "Awan", "Gillani", "Kazmi", "Raza", "Yousafzai", "Lodhi", "Paracha", "Tarar", "Sethi"]
POOL_SIZE = {"FCSE": 18, "FEE": 14, "FME": 10, "CIVIL": 8, "CHEM": 8, "MAT": 6, "SMS": 10, "SCI": 8}


def _rng(*parts) -> random.Random:
    return random.Random(int(hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest()[:16], 16))


def _h(*parts) -> int:
    return int(hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest()[:12], 16)


def department_key(code: str, department: str | None = None) -> str:
    """Owning faculty from the course-code prefix; for an unknown prefix the course's recorded department is used when it names a faculty."""
    key = _PREFIX.get(re.match(r"[A-Z]*", code.upper()).group(0))
    if key:
        return key
    norm = re.sub(r"\W+", " ", (department or "").lower().replace("&", "and"))
    for k, d in DEPARTMENTS.items():
        if d["name"].lower() in norm or norm and norm in d["name"].lower():
            return k
    return "SCI"


def owning_department(code: str, department: str | None = None) -> str:
    """The faculty/department that owns a course code (CS101 is an FCSE course even when a chemical-engineering plan lists it)."""
    return DEPARTMENTS[department_key(code, department)]["name"]


def is_lab(course: dict) -> bool:
    return course["course_code"].endswith("L") or bool(re.search(r"\blab(oratory)?\b\s*(?:[IV]+)?\s*$", course.get("title") or "", re.I))


def is_project(course: dict) -> bool:
    return bool(re.search(r"\bproject\b|\bthesis\b|internship|industrial training|summer training", course.get("title") or "", re.I))


# ── Fictional instructors ───────────────────────────────────

def _official_text() -> str:
    return " ".join(r["t"] for r in db.query("SELECT lower(coalesce(full_text,'')) AS t FROM knowledge_sources"))


def instructor_pools(official_text: str | None = None, taken: set[str] | None = None) -> dict[str, list[str]]:
    """Deterministic fictional names per department; a name that appears in any official document (a real person) is never used."""
    text = official_text if official_text is not None else _official_text()
    used = {n.lower() for n in (taken or set())}
    pools: dict[str, list[str]] = {}
    for key in DEPARTMENTS:
        rng, names = _rng("pool", key), []
        while len(names) < POOL_SIZE[key]:
            female = rng.random() < 0.4
            first = rng.choice(_FIRST_F if female else _FIRST_M)
            last = rng.choice(_LAST)
            full = f"{first} {last}"
            if full.lower() in used or full.lower() in text:
                continue
            used.add(full.lower())
            title = "Dr." if rng.random() < 0.7 else ("Ms." if female else "Mr.")
            names.append(f"{title} {full}")
        pools[key] = names
    return pools


# ── Descriptions ────────────────────────────────────────────

def _tokens(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if w not in _STOP and len(w) > 1}


def _clean(desc: str) -> str:
    d = re.sub(r"<<PAGE \d+>>", " ", desc)
    d = re.sub(r"(UNDERGRADUATE|GRADUATE) PROSPECTUS \d{4}|Ghulam Ishaq Khan Institute[^.]{0,80}?\d{1,3}|Faculty of [A-Z][A-Za-z ]{3,40}(?= [A-Z])", " ", d)
    d = re.sub(r"\s+", " ", d).strip(" :;-")
    d = re.sub(r"(\w)- (\w)", r"\1-\2", d)                    # "User- defined" (split at a line break) -> "User-defined"
    if len(d) > 900:
        cut = d[:900].rfind(". ")
        d = d[:cut + 1] if cut > 200 else d[:900].rstrip() + "…"
    return d


_HEADER = re.compile(r"(?:\b([A-Z]{2,4})\s?(\d{3})[A-Z]?\s*/\s*)?\b([A-Z]{2,4})\s?(\d{3})\b(?!L)\s*(?:/\s*([A-Z]{2,4})\s?(\d{3})[A-Z]?\s*)?"
                     r"([A-Z][^():]{2,110}?)\s*\(\s*\d+\s*[-–]?\s*\d+\s*[-–]?\s*\d+\s*\)\s*:?\s*(.{40,1400}?)"
                     r"(?=\s*Pre-?\s?requisites?\s*(?:\(s\))?\s*:|\s*Core for\s*:|\s\b[A-Z]{2,4}\s?\d{3}[A-Z]?\s+[A-Z][^()]{2,90}\(\s*\d|\s*$)", re.S)


def index_descriptions(documents: list[str]) -> dict[str, list[tuple[str, str]]]:
    """One pass over each official document: course code -> [(printed title, description)] in document priority order."""
    out: dict[str, list[tuple[str, str]]] = {}
    for text in documents:
        for m in _HEADER.finditer(text):
            for a, n in ((m.group(1), m.group(2)), (m.group(3), m.group(4)), (m.group(5), m.group(6))):
                if a and n:
                    out.setdefault(f"{a}{n}", []).append((m.group(7), m.group(8)))
    return out


def find_official_description(code: str, title: str, index: dict[str, list[tuple[str, str]]]) -> str | None:
    """The description printed for this code under a heading that names the same course (so a re-used code never borrows another course's text)."""
    want = _tokens(title)
    for head, body in index.get(code, []):
        if want and len(want & _tokens(head)) / len(want) >= 0.6:
            d = _clean(body)
            if len(d) >= 40:
                return d
    return None


_PROPER = {"english", "urdu", "pakistan", "islamic", "islam", "quran", "arabic", "chinese", "french", "german", "python", "java", "fourier", "laplace",
           "boolean", "newtonian", "unix", "linux", "matlab", "internet"}


def _subject_case(subject: str) -> str:
    """Lower-case a title for use inside a sentence, keeping acronyms (AI, UI/UX, CAD) and proper nouns (English, Pakistan)."""
    def one(w: str) -> str:
        core = re.sub(r"[^A-Za-z]", "", w)
        keep = core.lower() in _PROPER or (len(core) > 1 and core.isupper()) or re.search(r"[a-z][A-Z]", core)
        return w if keep else w.lower()
    return " ".join("-".join(one(part) for part in w.split("-")) for w in subject.split())


def _level(code: str) -> int:
    m = re.search(r"\d", code)
    return int(m.group(0)) if m else 1


# Core topics by subject (first match wins), so a generated description says what the course actually covers.
_TOPICS: list[tuple[str, str]] = [
    (r"asic|digital integrated circuit", "CMOS logic, standard-cell design flow, synthesis, timing analysis and layout"),
    (r"advanced engineering surveying|geo ?informatics", "GPS/GNSS positioning, total-station surveys, photogrammetry, remote sensing and GIS"),
    (r"engineering surveying", "levelling, traversing, distance and angle measurement, contouring and setting out"),
    (r"advanced fluid|fluid dynamics and turbomachinery", "viscous and boundary-layer flow, compressible flow and the performance of pumps, fans and turbines"),
    (r"fluid mechanics", "fluid statics, conservation of mass and momentum, Bernoulli's equation, pipe flow and dimensional analysis"),
    (r"advanced linear algebra", "vector spaces, linear transformations, eigenvalue problems, inner products and matrix decompositions"),
    (r"linear algebra", "systems of linear equations, matrices, determinants, vector spaces and eigenvalues"),
    (r"alloy production|casting", "melting practice, solidification, gating and riser design and casting defects"),
    (r"antenna", "radiation fundamentals, dipoles, arrays, aperture antennas and antenna measurements"),
    (r"wave propagation", "electromagnetic waves, transmission lines, propagation modes and antennas"),
    (r"applied physics", "mechanics, oscillations and waves, electricity and magnetism, and optics for engineers"),
    (r"building information|architectural", "architectural drawing, building information modelling (BIM) and coordinated design documentation"),
    (r"artificial intelligence", "search, knowledge representation, reasoning under uncertainty, planning and machine learning"),
    (r"indeterminate structural", "force and displacement methods, slope-deflection, moment distribution and matrix analysis of structures"),
    (r"structural analysis", "equilibrium, determinate trusses, beams and frames, influence lines and deflections"),
    (r"big data", "distributed storage and processing, MapReduce and Spark, NoSQL data stores and large-scale analytics"),
    (r"cellular|mobile communication", "cellular concepts, frequency reuse, fading channels, multiple access and 4G/5G networks"),
    (r"satellite communication", "orbits, link budgets, modulation and multiple access for satellite systems"),
    (r"wireless communication", "radio propagation, fading, diversity, OFDM and multiple-antenna systems"),
    (r"radar", "radar equation, pulse and Doppler radar, detection, clutter and tracking"),
    (r"microwave", "transmission lines, waveguides, S-parameters, impedance matching and microwave components"),
    (r"plant design", "process flowsheets, equipment sizing, cost estimation, safety and plant economics"),
    (r"thermodynamics", "energy balances, properties of pure substances and mixtures, entropy and phase and reaction equilibria"),
    (r"chemical engineering principles", "units, material and energy balances on process units and introductory stoichiometry"),
    (r"chemical process industries", "major chemical, petrochemical and fertiliser processes, raw materials and unit operations"),
    (r"chemistry, environment|climate", "atmospheric and water chemistry, pollutants, greenhouse gases and climate change"),
    (r"civics", "citizenship, the constitution, civic rights and responsibilities and community service"),
    (r"complex variables", "analytic functions, contour integration, residues and Laplace and Fourier transforms"),
    (r"computer architecture", "instruction-set design, pipelining, memory hierarchy, caches and parallel processors"),
    (r"computer communication", "layered network architecture, TCP/IP, routing, transport protocols and local-area networks"),
    (r"construction management", "project planning and scheduling, estimating, contracts, quality and site management"),
    (r"construction materials|concrete technology", "cement, aggregates, concrete mix design, testing and durability"),
    (r"construction minerals", "industrial minerals, aggregates and their testing for construction use"),
    (r"construction engineering", "construction methods, equipment, temporary works and site operations"),
    (r"corporate law", "company formation, governance, directors' duties, contracts and corporate compliance"),
    (r"critical thinking|expository", "argument analysis, academic reading and structured expository writing"),
    (r"english composition", "grammar, paragraph and essay development, comprehension and academic writing"),
    (r"data & network security|network security", "cryptography, authentication, firewalls, intrusion detection and secure protocols"),
    (r"data engineering", "data pipelines, ETL, data warehousing, data quality and workflow orchestration"),
    (r"data mining", "data preprocessing, association rules, classification, clustering and evaluation"),
    (r"data structures", "arrays, linked lists, stacks, queues, trees, graphs, hashing and algorithm analysis"),
    (r"deep neural|deep learning", "feed-forward, convolutional and recurrent networks, optimisation and regularisation"),
    (r"deformation|fracture", "dislocations, strengthening mechanisms, creep, fatigue and fracture mechanics"),
    (r"machine elements", "design of shafts, bearings, gears, springs and fasteners against static and fatigue loads"),
    (r"steel structures", "design of tension and compression members, beams, connections and steel frames"),
    (r"reinforced concrete", "limit-state design of reinforced concrete beams, slabs, columns and footings"),
    (r"development operations|devops", "version control, continuous integration and delivery, containers and infrastructure as code"),
    (r"digital forensics", "evidence acquisition, file-system and memory analysis, chain of custody and reporting"),
    (r"image processing", "image enhancement, filtering, transforms, segmentation and feature extraction"),
    (r"digital logic", "Boolean algebra, combinational and sequential circuits, flip-flops, counters and state machines"),
    (r"digital signal processing", "sampling, the z-transform, DFT and FFT, and FIR and IIR filter design"),
    (r"digital systems design", "HDL-based design, finite-state machines, datapaths and FPGA implementation"),
    (r"drives and control", "DC and AC motor drives, power-electronic converters and speed and torque control"),
    (r"machine design and maintenance", "design, testing, fault diagnosis and maintenance of electrical machines"),
    (r"special types of electrical machines", "stepper, reluctance, brushless DC and permanent-magnet machines"),
    (r"electric(al)? machines", "magnetic circuits, transformers, DC machines and induction and synchronous machines"),
    (r"estimation|installation", "wiring systems, load estimation, protection, earthing and installation planning"),
    (r"instrumentation & measurement|instrumentation and measurement", "measurement errors, bridges, transducers, signal conditioning and data acquisition"),
    (r"insulation materials", "dielectric properties, breakdown mechanisms and insulating materials for power equipment"),
    (r"network analysis|linear circuit", "circuit laws, network theorems, transient and AC steady-state analysis"),
    (r"electronic circuit design", "amplifier design, feedback, oscillators, filters and power stages"),
    (r"electronic devices", "diodes, BJTs, MOSFETs, biasing and small-signal amplifiers"),
    (r"embedded systems", "microcontroller architecture, peripherals, interrupts, real-time constraints and embedded C"),
    (r"microprocessor", "processor architecture, assembly programming, memory and I/O interfacing and interrupts"),
    (r"energy engineering|renewable", "energy resources, solar, wind and hydro conversion, storage and grid integration"),
    (r"engineering economy", "time value of money, cash-flow analysis, depreciation and comparison of alternatives"),
    (r"hydrology", "the hydrologic cycle, precipitation, runoff, hydrographs and flood estimation"),
    (r"entrepreneurship|freelancing", "opportunity identification, business models, marketing, freelancing platforms and client management"),
    (r"environmental engineering", "water and wastewater treatment, air pollution, solid waste and environmental regulation"),
    (r"ethical hacking", "reconnaissance, vulnerability assessment, exploitation and AI-assisted security testing"),
    (r"field operations|production", "well completion, artificial lift, production operations and surface facilities"),
    (r"financial accounting", "the accounting cycle, financial statements, journals and ledgers and basic analysis"),
    (r"heat transfer", "conduction, convection, radiation and heat-exchanger analysis"),
    (r"heat treatment", "phase transformations, annealing, quenching, tempering and surface hardening"),
    (r"high voltage", "generation and measurement of high voltages, breakdown in gases, liquids and solids, and insulation testing"),
    (r"highway|transportation engineering", "traffic flow, geometric design of roads, pavement design and transport planning"),
    (r"geochemistry|crystalline", "crystal structures, mineral chemistry and geochemical processes"),
    (r"geology", "minerals and rocks, geological structures, weathering and engineering geology"),
    (r"geotechnical|foundation engineering", "bearing capacity, settlement, shallow and deep foundations and slope stability"),
    (r"soil mechanics", "soil classification, compaction, permeability, consolidation and shear strength"),
    (r"inorganic and organic", "atomic structure, bonding, inorganic compounds and organic functional groups and reactions"),
    (r"physical and analytical", "chemical kinetics, equilibria, electrochemistry and analytical techniques"),
    (r"digital twin|process control", "sensors, control loops, PID tuning, process instrumentation and digital twins"),
    (r"robotics", "robot kinematics, dynamics, trajectory planning, sensors and control"),
    (r"software engineering|software construction", "requirements, design, construction, testing and maintenance of software"),
    (r"software quality", "quality models, testing strategies, reviews, metrics and quality assurance"),
    (r"secure software", "threat modelling, secure design principles, common vulnerabilities and secure coding"),
    (r"wavelets", "time-frequency analysis, continuous and discrete wavelet transforms and multiresolution analysis"),
    (r"joining", "welding processes, brazing, soldering and adhesive bonding"),
    (r"control systems|system dynamics", "modelling of dynamic systems, transfer functions, stability, root locus and frequency response"),
    (r"machine learning", "supervised and unsupervised learning, model evaluation and engineering applications"),
    (r"management elective", "management principles chosen from the School of Management Sciences' elective list"),
    (r"manufacturing", "casting, forming, machining and joining processes and their selection"),
    (r"mass transfer|separation processes", "diffusion, mass-transfer coefficients, distillation, absorption and extraction"),
    (r"vibration", "free and forced vibration, damping, multi-degree-of-freedom systems and vibration control"),
    (r"mechanics of solids|stress analysis", "stress and strain, axial, torsional and bending loads, deflection and failure theories"),
    (r"mineral evaluation|petrography", "optical mineralogy, thin-section petrography and mineral resource evaluation"),
    (r"minerals for energy", "minerals used in batteries, fuel cells and energy-conversion technologies"),
    (r"nano", "nanoscale phenomena, synthesis and characterisation of nanomaterials and nanodevices"),
    (r"natural gas", "gas processing, dehydration and sweetening, pipeline design and gas transmission"),
    (r"numerical", "root finding, interpolation, numerical differentiation and integration and solution of differential equations"),
    (r"occupational health|process safety", "hazard identification, risk assessment, safety management and accident prevention"),
    (r"operating systems", "processes and threads, scheduling, synchronisation, memory management and file systems"),
    (r"particle technology", "particle characterisation, size reduction, fluidisation and solid-fluid separation"),
    (r"petroleum refining|enhanced oil recovery", "crude oil properties, refining and conversion processes and recovery methods"),
    (r"polymers|composites", "polymer structure and properties, processing and fibre-reinforced composites"),
    (r"power distribution", "distribution networks, load characteristics, voltage regulation and utilisation of electrical energy"),
    (r"power economics", "tariffs, load forecasting, generation economics and energy markets"),
    (r"power electronics", "power semiconductor devices, rectifiers, DC-DC converters and inverters"),
    (r"power generation|power plant", "thermal, hydro, nuclear and renewable generation and power transmission"),
    (r"power system analysis|power system design", "per-unit systems, load flow, fault analysis and power-system stability"),
    (r"operation and control", "economic dispatch, unit commitment, load-frequency control and state estimation"),
    (r"smart grid", "advanced metering, demand response, distributed generation and grid communication"),
    (r"probability", "probability, random variables, distributions, estimation and hypothesis testing"),
    (r"modelling & simulation|modeling & simulation|simulation", "process modelling, steady-state and dynamic simulation and simulation software"),
    (r"product design", "the product development process, design thinking, prototyping and commercialisation"),
    (r"professional issues", "professional ethics, intellectual property, privacy, cyber law and the social impact of computing"),
    (r"programming fundamentals|python", "variables, control structures, functions, arrays and problem solving in a programming language"),
    (r"reaction kinetics|reactor", "rate laws, ideal reactor design, multiple reactions and non-isothermal reactors"),
    (r"signals and systems", "continuous and discrete signals, LTI systems, convolution and Fourier and Laplace analysis"),
    (r"sociology|human behavior", "society, culture, groups and the social and psychological basis of human behaviour"),
    (r"statics", "force systems, equilibrium of particles and rigid bodies, trusses, friction and centroids"),
    (r"transport phenomena", "momentum, heat and mass transport and their analogies"),
    (r"unix|system administration", "Unix/Linux administration, shell scripting, users and permissions, services and networking"),
    (r"ui/ux", "user research, interaction design, prototyping and usability evaluation"),
    (r"quran", "selected passages of the Quran, their meaning and their guidance for life"),
    (r"web", "HTML, CSS, JavaScript, server-side development, databases and mobile front ends"),
    (r"workshop", "safe use of hand and machine tools, fitting, welding and basic manufacturing practice"),
    (r"^computing$|introduction to computing|information and communication tech", "computer hardware and software, the internet, office productivity tools and basic problem solving"),
    (r"calculus", "limits, differentiation, integration and their applications"),
    (r"differential equations", "first- and second-order ODEs, systems of equations, Laplace transforms and series solutions"),
    (r"discrete", "logic, sets, relations, functions, combinatorics, graphs and proof techniques"),
    (r"database", "the relational model, SQL, normalisation, transactions and database design"),
    (r"object.oriented", "classes and objects, inheritance, polymorphism, encapsulation and design with objects"),
    (r"theory of automata|automata|computation", "finite automata, regular expressions, context-free grammars and Turing machines"),
    (r"compiler", "lexical analysis, parsing, semantic analysis, intermediate code and code generation"),
    (r"computer graphics", "rasterisation, transformations, viewing, shading and rendering pipelines"),
    (r"human computer interaction|hci", "user-centred design, interaction techniques, prototyping and usability evaluation"),
    (r"pakistan studies|ideology", "the history of the Pakistan movement, the constitution and contemporary Pakistan"),
    (r"islamic studies|islamiat", "the Quran and Sunnah, Islamic beliefs and ethics and Islamic civilisation"),
    (r"ethics", "ethical theories, professional codes of conduct and case studies in responsible practice"),
    (r"communication skills|technical writing|report writing", "technical writing, reports, presentations and professional communication"),
    (r"mechanics|physics", "mechanics, waves, electricity and magnetism and their engineering applications"),
    (r"x-ray|electron microscopy", "X-ray diffraction, scanning and transmission electron microscopy and phase analysis"),
]


def course_topics(title: str) -> str | None:
    t = title.lower()
    for rx, topics in _TOPICS:
        if re.search(rf"\b(?:{rx})", t):
            return topics
    return None


def default_description(course: dict, prereqs: list[str], programmes: list[str], lecture: dict | None = None) -> str:
    """A sensible default when no official description exists, written from the course's own catalogue data."""
    code, title = course["course_code"], (course.get("title") or course["course_code"]).strip(" /")
    prefix = re.match(r"[A-Z]*", code).group(0)
    key = department_key(code, course.get("department"))
    area, dept = _AREA.get(prefix, DEPARTMENTS[key]["area"]), DEPARTMENTS[key]["name"]
    if is_lab(course):
        lec = f"{lecture['course_code']} {lecture['title']}" if lecture else re.sub(r"\s*lab(oratory)?\b", "", title, flags=re.I).strip()
        hours = course.get("lab_hours") or 3
        return (f"{title} is the laboratory component of {lec}. In weekly {hours}-hour sessions supervised by the course instructor and the lab "
                f"engineers of the {dept}, students carry out guided experiments and exercises that put the lecture material into practice, "
                f"and document and discuss their results.")
    if is_project(course):
        return (f"{title} is a supervised {area} project in which students apply what they have learned during their degree to a substantial "
                f"design or research problem: defining the problem, planning and carrying out the work, and presenting and documenting the outcome. "
                f"It is organised by the {dept}.")
    focus = {1: "introduces the fundamentals of", 2: "develops a working knowledge of", 3: "builds an in-depth understanding of"}.get(_level(code), "examines advanced topics in")
    subject = re.sub(r"\s*\((?:[^)]*)\)\s*$", "", title)
    lead = re.match(r"(?i)^(introduction to|fundamentals of|principles of|basics of|foundations of|elements of)\s+(.+)$", subject)
    if lead:                                   # "Introduction to Computing" -> "introduces students to computing"
        focus, subject = ("introduces students to" if lead.group(1).lower() == "introduction to" else f"covers the {lead.group(1).split()[0].lower()} of"), lead.group(2)
    has_lab = bool(course.get("lab_hours") or course.get("has_lab"))
    topics = course_topics(subject)
    if topics:                                 # lead with what the course covers
        verb = {1: "introduces", 2: "covers", 3: "covers"}.get(_level(code), "examines")
        credits = course.get("credits")
        out = (f"{title} {verb} {topics}. It is offered by the {dept} as a {str(credits) + '-credit-hour ' if credits else ''}{area} course"
               f"{' with a weekly laboratory component' if has_lab else ''}.")
    else:
        lab = " A weekly laboratory component accompanies the lectures." if has_lab else ""
        out = (f"{title} is a {course.get('credits') or ''}-credit-hour {area} course offered by the {dept}. It {focus} {_subject_case(subject)}, "
               f"combining lectures, problem-solving and assessed coursework.{lab}").replace(" -credit-hour", "")
    if prereqs:
        out += f" It builds on {', '.join(prereqs)}."
    if programmes:
        names = programmes[:3]
        out += f" It is part of the {', '.join(names[:-1]) + ' and ' + names[-1] if len(names) > 1 else names[0]} degree plan{'s' if len(names) > 1 else ''}."
    return out


# ── Rooms ───────────────────────────────────────────────────

def lab_candidates(course: dict, key: str) -> list[str]:
    """Laboratories of the owning department, best subject match first."""
    labs = DEPARTMENTS[key]["labs"]
    title = (course.get("title") or "").lower()
    preferred = []
    for rx, names in _LAB_RULES:
        if re.search(rx, title):
            preferred += [n for n in names if n in labs and n not in preferred]
    words = _tokens(title)
    preferred.sort(key=lambda n: -len(words & _tokens(n)))      # a lab named after the subject ("Microprocessor Systems Lab") comes first
    ranked = sorted(labs, key=lambda n: (-len(words & _tokens(n)), (_h(course["course_code"], n))))
    overlap = [n for n in ranked if words & _tokens(n) and n not in preferred]
    rest = [n for n in ranked if n not in preferred and n not in overlap]
    return [n for n in preferred + overlap + rest]


def _rotated(items: list[str], seed: str) -> list[str]:
    i = _h(seed) % len(items) if items else 0
    return items[i:] + items[:i]


def _free(name: str, meetings, busy: dict[str, list]) -> bool:
    return not any(d1 == d2 and s1 < e2 and s2 < e1 for d1, s1, e1 in meetings for d2, s2, e2 in busy.get(name, []))


# ── Orchestration ───────────────────────────────────────────

def complete_catalogue(actor: Actor, codes: list[str] | None = None) -> dict:
    """Fill description, instructor, lecture room and lab room of every course (or of `codes`). Values from the academic office are kept."""
    actor.require_scope("academic")
    from app.services.courses import parse_slot
    with db.tx() as cur:
        cur.execute("""SELECT course_code, title, credits, slot, lab_slot, instructor, room, lab_room, description, description_source, staffing_source,
                              origin, catalog_only, is_active, lecture_hours, lab_hours, department FROM courses ORDER BY course_code FOR UPDATE""")
        allc = {r["course_code"]: dict(r) for r in cur.fetchall()}
        cur.execute("SELECT course_code, array_agg(prereq_code ORDER BY prereq_code) AS p FROM course_prerequisites GROUP BY 1")
        prereqs = {r["course_code"]: r["p"] for r in cur.fetchall()}
        cur.execute("""SELECT pc.course_code, array_agg(DISTINCT ap.name) AS names FROM program_courses pc JOIN academic_programs ap USING (program_id)
                       WHERE pc.course_code IS NOT NULL GROUP BY 1""")
        programmes = {r["course_code"]: sorted(r["names"]) for r in cur.fetchall()}
        cur.execute("""SELECT full_text FROM knowledge_sources WHERE full_text IS NOT NULL AND status IN ('active','superseded')
                       ORDER BY (status='active') DESC, (series='ug_prospectus') DESC, version_label DESC NULLS LAST""")
        documents = [re.sub(r"\s+", " ", r["full_text"]) for r in cur.fetchall()]
        index = index_descriptions(documents)
        official_text = " ".join(d.lower() for d in documents)
        cur.execute("SELECT lower(coalesce(full_text,'')) AS t FROM knowledge_sources WHERE full_text IS NOT NULL AND NOT (status IN ('active','superseded'))")
        official_text += " ".join(r["t"] for r in cur.fetchall())
        target = set(codes) if codes else set(allc)

        def meetings(c):
            offered = not c["catalog_only"] and c["is_active"]
            return (parse_slot(c["slot"]) if offered else []), (parse_slot(c["lab_slot"]) if offered else [])

        # time already claimed by the academic office's own assignments, and by courses outside this run
        inst_busy: dict[str, list] = {}
        room_busy: dict[str, list] = {}
        for c in allc.values():
            if c["staffing_source"] == "registrar" or c["course_code"] not in target:
                lec, lab = meetings(c)
                if c["instructor"]:
                    inst_busy.setdefault(c["instructor"], []).extend(lec + lab)
                if c["room"]:
                    room_busy.setdefault(c["room"], []).extend(lec)
                if c["lab_room"]:
                    room_busy.setdefault(c["lab_room"], []).extend(lab)
        taken = {c["instructor"].split(" ", 1)[-1] for c in allc.values() if c["instructor"]}
        pools = instructor_pools(official_text, taken)

        changed = {"descriptions_official": 0, "descriptions_generated": 0, "staffed": 0}
        order = sorted(target & set(allc), key=lambda k: (is_lab(allc[k]), k))      # lectures first, so labs can follow their lecture
        result: dict[str, dict] = {}
        for code in order:
            c = allc[code]
            new = {}
            # description
            if c["description_source"] not in ("admin",):
                official = None if code.endswith("L") else find_official_description(code, c["title"], index)
                if official:
                    if official != c["description"] or c["description_source"] != "official":
                        new.update(description=official, description_source="official"); changed["descriptions_official"] += 1
                elif c["description_source"] == "seed" and c["description"]:
                    pass                                                       # team-written text for a team-made course is kept
                else:
                    lecture = allc.get(code[:-1]) if code.endswith("L") else None
                    c2 = {**c, "has_lab": f"{code}L" in allc}
                    text = default_description(c2, prereqs.get(code) or [], programmes.get(code) or [], lecture)
                    if text != c["description"] or c["description_source"] != "generated":
                        new.update(description=text, description_source="generated"); changed["descriptions_generated"] += 1
            # staffing
            if c["staffing_source"] != "registrar":
                key = department_key(code, c["department"])
                lec_m, lab_m = meetings(c)
                lab_like, project = is_lab(c), is_project(c)
                companion = result.get(code[:-1]) if lab_like and code.endswith("L") else None
                prefer = [c["instructor"]] if c["instructor"] else []
                if companion and companion.get("instructor"):
                    prefer = [companion["instructor"]] + prefer
                instructor = next((n for n in prefer + _rotated(pools[key], code) if _free(n, lec_m + lab_m, inst_busy)), None) or (prefer + pools[key])[0]
                inst_busy.setdefault(instructor, []).extend(lec_m + lab_m)
                room = lab_room = None
                if not lab_like and not project:
                    room = next((r for r in _rotated(DEPARTMENTS[key]["rooms"], code) if _free(r, lec_m, room_busy)), DEPARTMENTS[key]["rooms"][0])
                    room_busy.setdefault(room, []).extend(lec_m)
                if lab_like or project or c["lab_slot"] or c.get("lab_hours"):          # projects get a department lab as their working space
                    cands = lab_candidates({**c, "title": (companion or {}).get("title") or c["title"]}, key)
                    lab_room = next((r for r in cands if _free(r, lab_m, room_busy)), cands[0])
                    room_busy.setdefault(lab_room, []).extend(lab_m)
                result[code] = {"instructor": instructor, "title": c["title"], "lab_room": lab_room}
                vals = {"instructor": instructor, "room": room, "lab_room": lab_room}
                if not lab_like and f"{code}L" in allc:
                    vals["lab_room"] = c["lab_room"]          # set from the separate lab course in the second pass
                if any(vals[k] != c[k] for k in vals) or c["staffing_source"] != "synthetic":
                    new.update(vals, staffing_source="synthetic", instructor_verified=False); changed["staffed"] += 1
            else:
                result[code] = {"instructor": c["instructor"], "title": c["title"], "lab_room": c["lab_room"]}
            if new:
                cur.execute(f"UPDATE courses SET {', '.join(k + '=%s' for k in new)} WHERE course_code=%s", [*new.values(), code])
        # a lecture course shows the laboratory where its separate lab course meets
        for code in order:
            lab = result.get(f"{code}L")
            c = allc[code]
            if lab and lab["lab_room"] and c["staffing_source"] != "registrar" and not is_lab(c):
                cur.execute("UPDATE courses SET lab_room=%s WHERE course_code=%s AND lab_room IS DISTINCT FROM %s", (lab["lab_room"], code, lab["lab_room"]))
        audit.log(cur, actor, "catalogue.complete", "course", ",".join(sorted(codes)) if codes else "*", detail=changed)
    return {"ok": True, **changed}
