"""Proxy-compatible startup entry; uses the same configuration as modelctl."""
import sys
from modelctl import main

if __name__ == '__main__':
    main(['start', *sys.argv[1:]])
