#!/usr/bin/env python3
import sys

from dotenv import load_dotenv

import db


def main():
    load_dotenv()

    if len(sys.argv) < 3:
        print("Usage: python create_employee.py email password [name]")
        sys.exit(1)

    email = sys.argv[1]
    password = sys.argv[2]
    name = sys.argv[3] if len(sys.argv) > 3 else email

    db.init_db()
    user = db.create_employee(email, password, name)
    print(f"Employee saved: {user['email']}")


if __name__ == "__main__":
    main()
