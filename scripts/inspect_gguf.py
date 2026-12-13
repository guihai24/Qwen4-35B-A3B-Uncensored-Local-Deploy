import json
import math
from pathlib import Path
import struct

import argparse
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from modelctl import load_config
parser = argparse.ArgumentParser()
parser.add_argument('--path')
args = parser.parse_args()
cfg = load_config()
path = Path(args.path or cfg['model_path'])
if not path.exists():
    path = Path(str(path) + '.part')
DATA = Path(cfg['data_dir'])
DATA.mkdir(parents=True, exist_ok=True)

with path.open('rb') as f:
    def number(fmt):
        return struct.unpack('<' + fmt, f.read(struct.calcsize('<' + fmt)))[0]

    def string():
        n = number('Q')
        if n > 10_000_000:
            raise RuntimeError('Unexpected GGUF string length.')
        return f.read(n).decode('utf-8', errors='replace')

    formats = {0: 'B', 1: 'b', 2: 'H', 3: 'h', 4: 'I', 5: 'i',
               6: 'f', 7: '?', 10: 'Q', 11: 'q', 12: 'd'}

    def value(kind):
        if kind == 8:
            return string()
        if kind == 9:
            element, count = number('I'), number('Q')
            if count > 2_000_000:
                raise RuntimeError('Unexpected GGUF array size.')
            return [value(element) for _ in range(count)]
        return number(formats[kind])

    if f.read(4) != b'GGUF':
        raise RuntimeError('Not a GGUF model.')
    version, tensor_count, kv_count = number('I'), number('Q'), number('Q')
    metadata = {}
    for _ in range(kv_count):
        key, kind = string(), number('I')
        item = value(kind)
        if key in ['general.architecture', 'general.name', 'general.file_type',
                   'general.alignment'] or key.endswith('.context_length'):
            metadata[key] = item
    tensors = []
    for _ in range(tensor_count):
        name, dims_count = string(), number('I')
        dims = [number('Q') for _ in range(dims_count)]
        kind, offset = number('I'), number('Q')
        if name == 'per_layer_token_embd.weight':
            tensors.append({'name': name, 'dims': dims, 'parameters': math.prod(dims),
                            'ggml_type': kind, 'offset': offset})
    result = {'gguf_version': version, 'tensor_count': tensor_count,
              'metadata': metadata, 'n_gram_tensor': tensors,
              'header_bytes': f.tell()}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    (DATA / 'gguf-metadata.json').write_text(json.dumps(result, indent=2))
