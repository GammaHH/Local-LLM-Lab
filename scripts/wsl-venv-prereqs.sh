set -e
echo "--- outbound connectivity ---"
curl -s -m 8 -o /dev/null -w "pypi_http=%{http_code}\n" https://pypi.org/simple/ || echo "pypi unreachable"
echo "--- apt-get update ---"
apt-get update -qq 2>&1 | tail -3
echo "--- install python3-venv python3-pip ---"
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv python3-pip 2>&1 | tail -5
echo "--- verify ---"
python3 -c 'import importlib.util as u; print("ensurepip=", u.find_spec("ensurepip") is not None, "venv=", u.find_spec("venv") is not None)'
command -v pip3 || echo "pip3 still ABSENT"