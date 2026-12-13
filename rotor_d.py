#!/usr/bin/env python3
"""Лаунчер ROTOR-D. Запуск: python3 rotor_d.py  (или python3 rotor_d.py --mock)"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from rotor_d.main import main

if __name__ == "__main__":
    main()
