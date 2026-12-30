#!/bin/sh
set -eu
cd "$(dirname "$0")"
blood --version
clang --version
python3 --version
blood check
blood lint
blood test --engine vm
blood test --engine native
blood build merchant.main -o ./bridge
python3 -B -m unittest -v test_merchant
python3 -B merchant.py
