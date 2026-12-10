"""Administrative command-line tools (secure provisioning - no credentials live in source code).

  python -m app.cli create-admin ADMIN02 admin@giki.edu.pk "Registrar Office" --scopes academic
  python -m app.cli create-student 2024999 u2024999@giki.edu.pk "New Student"   # random temporary password, shown once (--choose-password to type one)
  python -m app.cli set-password USER_ID
  python -m app.cli set-dob USER_ID 2003-05-17
  python -m app.cli provision-all [--include-existing] [--output FILE]   # random temporary passwords for students/faculty (never admins), shown once
  python -m app.cli reset-initial USER_ID [USER_ID ...] [--output FILE]  # new random temporary password(s); must be changed at next sign-in
  python -m app.cli synthetic-grades 2024405 ...               # TEST accounts only: realistic letter grades, marked synthetic
  python -m app.cli synthetic-offerings BSCS --semesters 3 5 7  # generated clash-free offerings, marked synthetic (--clear withdraws them)
  python -m app.cli complete-catalogue      # description, instructor and rooms for every course (official where found, else generated)
Chosen passwords are read from a hidden prompt (or GCORTEX_PASSWORD) and are never accepted as command-line arguments. Generated temporary
passwords are shown once (or written to a mode-600 file with --output) and stored only as salted hashes.
"""
import argparse
import getpass
import os
import secrets
import string
import sys

from app import db
from app.services import auth


def _password(confirm: bool = True) -> str:
    pw = os.environ.get("GCORTEX_PASSWORD")
    if pw:
        return pw
    pw = getpass.getpass("Password: ")
    if confirm and getpass.getpass("Repeat password: ") != pw:
        sys.exit("Passwords do not match.")
    return pw


def _temp_password() -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(12))
        if any(c.isdigit() for c in pw) and any(c.isalpha() for c in pw):
            return pw


def _show_credentials(creds: list[dict], output: str | None) -> None:
    """One-time display of temporary passwords: on the screen, or in a file only the current user can read. They are not stored anywhere else."""
    lines = [f"{c['user_id']}\t{c['role']}\t{c['email']}\t{c['temporary_password']}" for c in creds]
    text = "user_id\trole\temail\ttemporary_password\n" + "\n".join(lines) + "\n"
    if output:
        fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
        os.chmod(output, 0o600)
        print(f"{len(creds)} temporary password(s) written to {output} (readable only by you). Users must change them at first sign-in.")
    else:
        print(text + f"{len(creds)} temporary password(s) shown once; users must change them at first sign-in.")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("create-admin"); a.add_argument("user_id"); a.add_argument("email"); a.add_argument("name")
    a.add_argument("--scopes", nargs="+", default=["super"], choices=["super", "academic", "mess", "requisition"])
    s = sub.add_parser("create-student"); s.add_argument("user_id"); s.add_argument("email"); s.add_argument("name")
    f = sub.add_parser("create-faculty"); f.add_argument("user_id"); f.add_argument("email"); f.add_argument("name")
    for x in (s, f):
        x.add_argument("--choose-password", action="store_true", help="type a temporary password instead of generating a random one")
    p = sub.add_parser("set-password"); p.add_argument("user_id")
    pa = sub.add_parser("provision-all", help="random temporary passwords for student/faculty accounts without one (administrators are never included)")
    pa.add_argument("--include-existing", action="store_true", help="also reset student/faculty accounts that already have a password")
    pa.add_argument("--output", help="write the credentials to this file (mode 600) instead of the screen")
    d = sub.add_parser("set-dob"); d.add_argument("user_id"); d.add_argument("dob")
    r = sub.add_parser("reset-initial", help="new random temporary password(s) for student/faculty accounts, shown once")
    r.add_argument("user_ids", nargs="+"); r.add_argument("--output", help="write the credentials to this file (mode 600) instead of the screen")
    dp = sub.add_parser("init-demo-progress", help="mark earlier semesters passed and the current one in progress for EXPLICITLY named demo/seed students")
    dp.add_argument("students", nargs="+"); dp.add_argument("--program", default=None); dp.add_argument("--track", default=None)
    sg = sub.add_parser("synthetic-grades", help="give the synthetic/seed records of the named TEST students realistic letter grades and terms (marked synthetic)")
    sg.add_argument("students", nargs="+")
    so = sub.add_parser("synthetic-offerings", help="offer semesters of a programme this term with generated, clash-free timetables (marked synthetic)")
    so.add_argument("program"); so.add_argument("--semesters", nargs="+", type=int, required=True); so.add_argument("--capacity", type=int, default=50)
    so.add_argument("--clear", action="store_true", help="withdraw the generated offerings again (only those without registrations)")
    sub.add_parser("seed-facilities", help="add the venue and lab-equipment reference data (idempotent; never changes administrator edits)")
    sub.add_parser("complete-catalogue", help="give every course a description, instructor and rooms (official where available, otherwise generated and marked synthetic)")
    args = ap.parse_args(argv)

    if args.cmd == "create-admin":
        auth.create_user(None, user_id=args.user_id, full_name=args.name, email=args.email, role="admin", scopes=args.scopes, password=_password(), must_change=False)
        print(f"created administrator {args.user_id} with scopes {', '.join(args.scopes)}")
    elif args.cmd in ("create-student", "create-faculty"):
        role = "student" if args.cmd == "create-student" else "faculty"
        res = auth.create_user(None, user_id=args.user_id, full_name=args.name, email=args.email, role=role, must_change=True,
                               password=_password() if args.choose_password else None, use_initial_password=not args.choose_password)
        print(f"created {role} {args.user_id}")
        if res.get("temporary_password"):
            _show_credentials([{"user_id": args.user_id, "email": args.email, "role": role, "temporary_password": res["temporary_password"]}], None)
    elif args.cmd == "set-password":
        auth.set_password(None, args.user_id, _password(), must_change=False)
        print("password updated")
    elif args.cmd == "set-dob":
        auth.set_date_of_birth(None, args.user_id, args.dob)
        print("date of birth saved")
    elif args.cmd == "reset-initial":
        _show_credentials(auth.provision_initial_passwords(None, args.user_ids)["credentials"], args.output)
    elif args.cmd == "init-demo-progress":
        import json
        from app.services import curriculum
        print(json.dumps(curriculum.init_demo_progress(curriculum.SYSTEM, args.students, args.program, args.track), indent=2))
    elif args.cmd == "seed-facilities":
        import json
        from app import seed_facilities
        from app.services.curriculum import SYSTEM
        print(json.dumps(seed_facilities.seed(SYSTEM), indent=2))
    elif args.cmd == "complete-catalogue":
        import json
        from app import seed_catalogue
        from app.services.curriculum import SYSTEM
        print(json.dumps(seed_catalogue.complete_catalogue(SYSTEM), indent=2))
    elif args.cmd in ("synthetic-grades", "synthetic-offerings"):
        import json
        from app import seed_academic
        from app.services.curriculum import SYSTEM
        if args.cmd == "synthetic-grades":
            out = seed_academic.assign_synthetic_grades(SYSTEM, args.students)
        else:
            out = seed_academic.schedule_synthetic_offerings(SYSTEM, args.program, args.semesters, args.capacity, clear=args.clear)
        print(json.dumps(out, indent=2, default=str))
    elif args.cmd == "provision-all":
        res = auth.provision_all_initial(None, only_missing=not args.include_existing)
        if not res["credentials"]:
            print("no student or faculty account needed a temporary password")
        else:
            _show_credentials(res["credentials"], args.output)

if __name__ == "__main__":
    main()
