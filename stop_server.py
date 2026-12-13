"""Proxy-compatible stop entry. Prefer modelctl stop for manual safe stopping."""
import argparse
import json
from modelctl import load_config, stop

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--if-idle', action='store_true')
    args = parser.parse_args()
    print(json.dumps(stop(load_config(), force=not args.if_idle)))
