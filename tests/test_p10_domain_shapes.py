"""Phase P10C tests — 24 AI/Agentic & Hardware presets + 4 systems macros (`context_window`, `packet`, `radar`, `datastruct`)."""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / 'scripts') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts'))
if str(ROOT / 'engine') not in sys.path:
    sys.path.insert(0, str(ROOT / 'engine'))

import ve  # noqa: E402
import ve_components as VC  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_schema as VS  # noqa: E402


def test_24_new_ai_and_hardware_presets_compile():
    ai_presets = [
        'llm-core', 'ai-agent', 'vector-db', 'tensor', 'mcp-server', 'tool-plug',
        'rag-chunker', 'eval-judge', 'gpu-cluster', 'prompt-template', 'memory-store',
        'router-llm', 'embedding-model', 'fine-tune',
    ]
    hw_presets = [
        'laptop', 'smartphone', 'tablet', 'desktop', 'server-rack', 'firewall-wall',
        'net-router', 'net-switch', 'iot-sensor', 'satellite',
    ]
    assert len(VC.PRESETS) == 414
    els = []
    for idx, pk in enumerate(ai_presets + hw_presets):
        assert pk in VC.PRESETS
        els.append({'t': 'node', 'id': f'n{idx}', 'preset': pk, 'x': (idx % 6) * 200, 'y': (idx // 6) * 140})
    spec = {'style': 'polished', 'elements': els}
    errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
    assert errs == [] and warns == []
    out, raw, hinh, lint_arrows, _ = VCORE.dung(els, ctx=VCORE.RenderContext.from_spec(spec))
    assert len(out) > 60
    for idx in range(len(els)):
        assert f'n{idx}' in hinh


def test_context_window_and_packet_sub_anchors():
    spec = {
        'style': 'polished',
        'elements': [
            {
                't': 'context_window', 'id': 'ctx', 'x': 40, 'y': 40, 'w': 600,
                'title': '128k Context Window Budget', 'maxTokens': 128000,
                'segments': [
                    {'id': 'sys', 'label': 'System', 'tokens': 4000, 'color': 'l4'},
                    {'id': 'tools', 'label': 'MCP Tools', 'tokens': 12000, 'color': 'orange'},
                    {'id': 'rag', 'label': 'RAG Chunks', 'tokens': 48000, 'color': 'emerald'},
                    {'id': 'hist', 'label': 'History', 'tokens': 24000, 'color': 'l6'},
                ],
            },
            {
                't': 'packet', 'id': 'pkt', 'x': 40, 'y': 190, 'w': 600, 'bitsPerRow': 32,
                'title': 'HTTP/2 Frame Header (9 bytes)',
                'fields': [
                    {'id': 'len', 'label': 'Length', 'bits': 24, 'color': 'l4'},
                    {'id': 'type', 'label': 'Type', 'bits': 8, 'color': 'orange'},
                    {'id': 'flags', 'label': 'Flags', 'bits': 8, 'color': 'emerald'},
                    {'id': 'r', 'label': 'R', 'bits': 1, 'color': 'muted'},
                    {'id': 'sid', 'label': 'Stream ID', 'bits': 31, 'color': 'cyan'},
                    {'id': 'payload', 'label': 'Frame Payload (Variable)', 'bits': 64, 'color': 'indigo'},
                ],
            },
            {'t': 'note', 'id': 'n1', 'x': 680, 'y': 220, 'text': 'END_STREAM | ACK', 'to': 'pkt.flags'},
            {'t': 'note', 'id': 'n2', 'x': 680, 'y': 60, 'text': 'Top-k chunks', 'to': 'ctx.rag'},
        ],
    }
    errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
    assert errs == [] and warns == []
    out, raw, hinh, lint_arrows, _ = VCORE.dung(spec['elements'], ctx=VCORE.RenderContext.from_spec(spec))
    assert 'ctx.rag' in hinh and 'ctx.sys' in hinh
    assert 'pkt.flags' in hinh and 'pkt.payload' in hinh


def test_radar_and_datastruct_kinds():
    spec = {
        'style': 'clean',
        'elements': [
            {
                't': 'radar', 'id': 'tr', 'x': 40, 'y': 40, 'r': 160,
                'title': 'Engineering Tech Radar',
                'blips': [
                    {'id': 'rust', 'label': 'Rust', 'quadrant': 3, 'ring': 0, 'status': 'stable'},
                    {'id': 'otel', 'label': 'OpenTelemetry', 'quadrant': 0, 'ring': 0, 'status': 'new'},
                    {'id': 'ebpf', 'label': 'eBPF', 'quadrant': 1, 'ring': 1, 'status': 'new'},
                    {'id': 'wasm', 'label': 'WasmEdge', 'quadrant': 2, 'ring': 2, 'status': 'stable'},
                ],
            },
            {
                't': 'datastruct', 'id': 'bt', 'kind': 'btree', 'x': 40, 'y': 460,
                'title': 'B+Tree Index',
                'nodes': [
                    {'id': 'root', 'keys': [30, 70], 'level': 0},
                    {'id': 'c0', 'keys': [10, 20], 'level': 1},
                    {'id': 'c1', 'keys': [40, 50], 'level': 1},
                    {'id': 'c2', 'keys': [80, 90], 'level': 1},
                ],
                'links': [
                    {'from': 'root', 'slot': 0, 'to': 'c0'},
                    {'from': 'root', 'slot': 1, 'to': 'c1'},
                    {'from': 'root', 'slot': 2, 'to': 'c2'},
                ],
            },
            {'t': 'datastruct', 'id': 'lsm', 'kind': 'lsm-levels', 'x': 520, 'y': 460, 'w': 260,
             'levels': ['MemTable', 'L0 (4MB)', 'L1 (40MB)', 'L2 (400MB)']},
            {'t': 'datastruct', 'id': 'rb', 'kind': 'ring-buffer', 'x': 40, 'y': 680,
             'items': ['0', '1', '2', '3', '4'], 'head': 1, 'tail': 3},
            {'t': 'datastruct', 'id': 'll', 'kind': 'linked-list', 'x': 480, 'y': 680,
             'items': ['head', 'mid', 'tail']},
            {'t': 'datastruct', 'id': 'ht', 'kind': 'hash-table', 'x': 40, 'y': 800,
             'buckets': [{'index': 0, 'chain': ['k1', 'k2']}, {'index': 1, 'chain': ['k3']}]},
        ],
    }
    errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
    assert errs == [] and warns == []
    out, raw, hinh, lint_arrows, _ = VCORE.dung(spec['elements'], ctx=VCORE.RenderContext.from_spec(spec))
    assert 'tr.rust' in hinh and 'bt.root' in hinh and 'bt.c1' in hinh and 'lsm.L0' in hinh
    assert len(lint_arrows) >= 8
