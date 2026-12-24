"""Planted mistakes, one for each Python rule in `../rules.yml`.

`tools/semgrep_gate.py` scans this file in every run and fails the scan when a
rule stays silent on it. It is never run or imported.
"""
import hashlib
import os
import pickle
import ssl
import subprocess
import tempfile


def shell(command):
    subprocess.run(command, shell=True)  # MISTAKE
    os.system(command)  # MISTAKE
    subprocess.Popen(args=command, shell=True)  # MISTAKE


def data_as_code(blob):
    return pickle.loads(blob)  # MISTAKE


def guessable_file():
    return tempfile.mktemp()  # MISTAKE


def no_certificate_check():
    return ssl._create_unverified_context()  # MISTAKE


def compare(token, given):
    return token == given  # MISTAKE


def compare_the_other_way_round(token, given):
    return given != token  # MISTAKE


def compare_a_digest_call(blob, given):
    return hashlib.sha256(blob).hexdigest() == given  # MISTAKE


def compare_a_looked_up_secret(payload, given):
    return payload["token"] == given  # MISTAKE


def compare_a_fetched_secret(payload, given):
    return given != payload.get("token")  # MISTAKE


def every_network(server):
    server.bind(("0.0.0.0", 8080))  # MISTAKE
