"""Zero-dependency real-world infrastructure & code importers (Phase P5).

Converts five real-world infrastructure and schema formats into idiomatic,
schema-valid Excalidraw diagram specs using 100% Python 3 stdlib (zero PyYAML,
zero hcl2, zero third-party parsers):

  - `import_k8s`       — Multi-doc Kubernetes / Helm-rendered YAML (`---`)
  - `import_gha`       — GitHub Actions workflow YAML (`.github/workflows/*.yml`)
  - `import_prisma`    — Prisma schema (`schema.prisma`) -> crow's-foot ERD
  - `import_openapi`        — OpenAPI 3.x / Swagger 2.0 (JSON or YAML) -> API overview
  - `import_terraform`      — `terraform show -json` AND direct `.tf` HCL -> Cloud architecture
  - `import_cloudformation` — AWS CloudFormation / SAM / CDK-synth (YAML or JSON) -> AWS architecture

Every emitted spec passes `ve_schema.validate_spec(spec, ve, strict_keys=True)`
with zero errors and compiles cleanly via `ve_core.dung()` + `ve_lint.soat()`.
"""
from __future__ import annotations

import copy
import json
import re
from collections import OrderedDict
from typing import Any

import ve_aws_rules as _VAR
import ve_components as VC
import ve_yaml as _VY
from ve_yaml import (
    MAX_ALIAS_NODES,
    MAX_INPUT_BYTES,
    MAX_YAML_DEPTH,
    YAMLParseError,
)

# ───────────────────────── shared helpers ─────────────────────────

_BELOW_LABEL_FAMILIES = frozenset({
    'db', 'bucket', 'person', 'rack', 'net', 'eip', 'repo', 'lake', 'ledger', 'cluster', 'cloudsvc',
})


def _check_input_size(text: str, label: str = 'Input') -> None:
    """Enforce `MAX_INPUT_BYTES` cap before parsing untrusted infrastructure files."""
    if len(text) > MAX_INPUT_BYTES or len(text.encode('utf-8')) > MAX_INPUT_BYTES:
        raise ValueError(f'{label} exceeds maximum allowed size of {MAX_INPUT_BYTES} bytes')


def _check_nesting_depth(obj: Any, max_depth: int = MAX_YAML_DEPTH, label: str = 'Input') -> None:
    """Iteratively verify container nesting depth does not exceed `max_depth`."""
    stack: list[tuple[Any, int]] = [(obj, 0)]
    while stack:
        cur, depth = stack.pop()
        if depth > max_depth:
            raise ValueError(f'{label} nesting depth exceeds maximum of {max_depth}')
        if isinstance(cur, dict):
            for v in cur.values():
                if isinstance(v, (dict, list)):
                    stack.append((v, depth + 1))
        elif isinstance(cur, list):
            for item in cur:
                if isinstance(item, (dict, list)):
                    stack.append((item, depth + 1))


_strip_code_fence = _VY._strip_code_fence
_split_top_level = _VY._split_top_level


def _sanitize_id(raw: str, used: set[str] | None = None, prefix: str = 'n') -> str:
    """Turn an arbitrary identifier into a clean Excalidraw spec ID."""
    s = re.sub(r'[^a-zA-Z0-9_.-]+', '_', str(raw or '').strip()).strip('_.-')
    if not s:
        s = prefix
    if s[0].isdigit():
        s = f'{prefix}_{s}'
    if used is None:
        return s
    cand = s
    k = 2
    while cand in used:
        cand = f'{s}_{k}'
        k += 1
    used.add(cand)
    return cand


def _trunc(s: str, max_len: int) -> str:
    s = re.sub(r'\s+', ' ', str(s or '')).strip()
    if len(s) <= max_len:
        return s
    return s[: max(1, max_len - 1)].rstrip() + '…'


def _est_text_w(txt: str, sz: int = 16) -> float:
    if not txt:
        return 0.0
    return max(
        (sum(0.66 if ch.isupper() else 0.54 for ch in line) for line in str(txt).split('\n')),
        default=0.0,
    ) * sz


def _canon_preset(key: str | None) -> str | None:
    if not key:
        return None
    canon, entry = VC.resolve_preset(key)
    if canon and entry and canon in VC.PRESETS:
        return canon
    return None


def _valid_brand_icon(key: str | None) -> str | None:
    """Return a validated brand logo key from `assets/tech-logos.json`, or None."""
    if not key:
        return None
    k = str(key).strip().lower()
    logos = VC._nap_logos()
    icons = logos.get('icons', {})
    aliases = logos.get('aliases', {})
    if k in icons:
        return k
    if k in aliases and aliases[k] in icons:
        return aliases[k]
    return None


def _image_to_brand_icon(image: str) -> str | None:
    """Infer a validated brand logo from a container image string (e.g. `postgres:16-alpine`)."""
    if not image:
        return None
    ref = image.strip().lower().split('@', 1)[0]
    last_slash = ref.rfind('/')
    colon = ref.rfind(':')
    if colon > last_slash:
        ref = ref[:colon]
    parts = [p for p in ref.split('/') if p]
    if not parts:
        return None
    repo = parts[-1]
    cands = [repo]
    for pref in ('cp-', 'bitnami-', 'official-', 'apache-'):
        if repo.startswith(pref):
            cands.append(repo[len(pref):])
    for suf in ('-server', '-alpine', '-debian', '-slim', '-collector', '-engine', '-service', '-broker', '-db'):
        if repo.endswith(suf) and len(repo) > len(suf) + 1:
            cands.append(repo[:-len(suf)])
    if len(parts) >= 2 and '.' not in parts[-2]:
        cands.append(parts[-2])
    cands.extend(t for t in re.split(r'[-_.]', repo) if len(t) >= 2 and not t.isdigit())

    hints = {
        'postgres': 'postgres', 'postgresql': 'postgres', 'postgis': 'postgres',
        'mysql': 'mysql', 'mariadb': 'mariadb', 'mongo': 'mongodb', 'mongodb': 'mongodb',
        'redis': 'redis', 'valkey': 'valkey', 'memcached': 'memcached',
        'nginx': 'nginx', 'haproxy': 'haproxy', 'envoy': 'envoy', 'traefik': 'traefik',
        'kong': 'kong', 'rabbitmq': 'rabbitmq', 'kafka': 'kafka', 'nats': 'nats',
        'elasticsearch': 'elasticsearch', 'opensearch': 'opensearch',
        'prometheus': 'prometheus', 'grafana': 'grafana', 'jaeger': 'jaeger',
        'clickhouse': 'clickhouse', 'cassandra': 'cassandra', 'neo4j': 'neo4j',
        'minio': 'minio', 'keycloak': 'keycloak', 'vault': 'vault', 'etcd': 'etcd',
        'node': 'nodejs', 'nodejs': 'nodejs', 'python': 'python', 'golang': 'go',
        'rust': 'rust', 'openjdk': 'java', 'dotnet': 'dotnet', 'fastapi': 'fastapi',
    }
    for cand in cands:
        mapped = hints.get(cand, cand)
        ic = _valid_brand_icon(mapped)
        if ic:
            return ic
    return None


def _short_image_name(image: str) -> str:
    """Shorten a container image ref to `repo:tag` (capped cleanly)."""
    if not image:
        return ''
    s = str(image).strip().split('@', 1)[0]
    parts = [p for p in s.split('/') if p]
    if not parts:
        return ''
    tail = parts[-1]
    return _trunc(tail, 24)


# ═══════════════════════════ UNIFIED YAML PARSER DELEGATION ═══════════════════════════


def _delegate_yaml_documents(text: str) -> list[Any]:
    """Parse single- or multi-document YAML/JSON via `ve_yaml` while honoring module size cap."""
    if isinstance(text, str) and text.strip():
        _check_input_size(text, 'YAML input')
    return _VY.parse_yaml_documents(text)


def _delegate_yaml(text: str) -> Any:
    """Parse a single YAML/JSON document via `ve_yaml` and return the first non-empty value."""
    docs = _delegate_yaml_documents(text)
    return docs[0] if docs else None


parse_yaml_documents = _delegate_yaml_documents
parse_yaml_docs = _delegate_yaml_documents
parse_yaml = _delegate_yaml


# ═══════════════════════════ 1. KUBERNETES IMPORTER ═══════════════════════════

_K8S_SUPPORTED_KINDS: dict[str, str] = {
    'namespace': 'Namespace',
    'ingress': 'Ingress',
    'service': 'Service',
    'deployment': 'Deployment',
    'statefulset': 'StatefulSet',
    'daemonset': 'DaemonSet',
    'cronjob': 'CronJob',
    'job': 'Job',
    'pod': 'Pod',
    'configmap': 'ConfigMap',
    'secret': 'Secret',
    'persistentvolumeclaim': 'PersistentVolumeClaim',
    'horizontalpodautoscaler': 'HorizontalPodAutoscaler',
}

_K8S_WORKLOAD_KINDS = frozenset({'Deployment', 'StatefulSet', 'DaemonSet', 'Pod'})


def _k8s_pod_spec_and_labels(kind: str, res: dict) -> tuple[dict, dict]:
    """Return `(pod_spec, pod_labels)` for a K8s workload resource."""
    spec = res.get('spec') if isinstance(res.get('spec'), dict) else {}
    meta = res.get('metadata') if isinstance(res.get('metadata'), dict) else {}
    meta_labels = meta.get('labels') if isinstance(meta.get('labels'), dict) else {}

    if kind == 'Pod':
        return spec, dict(meta_labels)
    if kind == 'CronJob':
        jt = spec.get('jobTemplate') if isinstance(spec.get('jobTemplate'), dict) else {}
        jt_spec = jt.get('spec') if isinstance(jt.get('spec'), dict) else {}
        tmpl = jt_spec.get('template') if isinstance(jt_spec.get('template'), dict) else {}
    else:
        tmpl = spec.get('template') if isinstance(spec.get('template'), dict) else {}
    t_meta = tmpl.get('metadata') if isinstance(tmpl.get('metadata'), dict) else {}
    t_spec = tmpl.get('spec') if isinstance(tmpl.get('spec'), dict) else {}
    t_labels = t_meta.get('labels') if isinstance(t_meta.get('labels'), dict) else {}
    labels = dict(meta_labels)
    labels.update(t_labels)
    return t_spec, labels


def _k8s_first_image(pod_spec: dict) -> str:
    containers = pod_spec.get('containers')
    if isinstance(containers, list):
        for c in containers:
            if isinstance(c, dict) and c.get('image'):
                return str(c['image'])
    return ''


def _k8s_labels_match(selector: dict, labels: dict) -> bool:
    """Return True iff non-empty `selector` is a subset of `labels`."""
    if not selector or not labels:
        return False
    for k, v in selector.items():
        if str(k) not in labels or str(labels[str(k)]) != str(v):
            return False
    return True


def _k8s_extract_pod_refs(pod_spec: dict) -> tuple[list[str], list[str], list[str]]:
    """Extract `(pvc_names, configmap_names, secret_names)` referenced by a pod spec."""
    pvcs: list[str] = []
    cms: list[str] = []
    secrets: list[str] = []

    def _add(dst: list[str], val: Any) -> None:
        if isinstance(val, str) and val.strip() and val.strip() not in dst:
            dst.append(val.strip())

    volumes = pod_spec.get('volumes')
    if isinstance(volumes, list):
        for vol in volumes:
            if not isinstance(vol, dict):
                continue
            pvc = vol.get('persistentVolumeClaim')
            if isinstance(pvc, dict):
                _add(pvcs, pvc.get('claimName'))
            cm = vol.get('configMap')
            if isinstance(cm, dict):
                _add(cms, cm.get('name'))
            sec = vol.get('secret')
            if isinstance(sec, dict):
                _add(secrets, sec.get('secretName') or sec.get('name'))
            proj = vol.get('projected')
            if isinstance(proj, dict) and isinstance(proj.get('sources'), list):
                for src in proj['sources']:
                    if not isinstance(src, dict):
                        continue
                    if isinstance(src.get('configMap'), dict):
                        _add(cms, src['configMap'].get('name'))
                    if isinstance(src.get('secret'), dict):
                        _add(secrets, src['secret'].get('name'))

    for c_key in ('containers', 'initContainers'):
        containers = pod_spec.get(c_key)
        if not isinstance(containers, list):
            continue
        for c in containers:
            if not isinstance(c, dict):
                continue
            env_from = c.get('envFrom')
            if isinstance(env_from, list):
                for ef in env_from:
                    if not isinstance(ef, dict):
                        continue
                    if isinstance(ef.get('configMapRef'), dict):
                        _add(cms, ef['configMapRef'].get('name'))
                    if isinstance(ef.get('secretRef'), dict):
                        _add(secrets, ef['secretRef'].get('name'))
            env = c.get('env')
            if isinstance(env, list):
                for ev in env:
                    if not isinstance(ev, dict):
                        continue
                    vf = ev.get('valueFrom')
                    if not isinstance(vf, dict):
                        continue
                    if isinstance(vf.get('configMapKeyRef'), dict):
                        _add(cms, vf['configMapKeyRef'].get('name'))
                    if isinstance(vf.get('secretKeyRef'), dict):
                        _add(secrets, vf['secretKeyRef'].get('name'))
    return pvcs, cms, secrets


def _k8s_chain_depth(node_ids: list[str], edges: list[tuple[str, str]]) -> int:
    """Return the longest acyclic path length (in layers/nodes) among `node_ids`."""
    if not node_ids:
        return 0
    id_set = set(node_ids)
    out_adj: dict[str, list[str]] = {n: [] for n in node_ids}
    indeg: dict[str, int] = {n: 0 for n in node_ids}
    for u, v in edges:
        if u in id_set and v in id_set and u != v:
            out_adj[u].append(v)
            indeg[v] += 1
    q = [n for n in node_ids if indeg[n] == 0]
    depth: dict[str, int] = {n: 1 for n in node_ids}
    head = 0
    while head < len(q):
        u = q[head]
        head += 1
        du = depth[u]
        for v in out_adj[u]:
            if depth[v] < du + 1:
                depth[v] = du + 1
            indeg[v] -= 1
            if indeg[v] == 0:
                q.append(v)
    return max(depth.values(), default=1)


def import_k8s(
    text: str,
    *,
    name: str | None = None,
    title: str | None = None,
    layout: str | None = None,
) -> dict:
    """Convert multi-document Kubernetes / Helm YAML into an Excalidraw architecture spec."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('Kubernetes input is empty')
    _check_input_size(text, 'Kubernetes input')
    docs = parse_yaml_docs(text)
    if not docs:
        raise ValueError('Kubernetes input contains no valid YAML documents')

    # Unpack `kind: List` items and flatten documents
    raw_items: list[dict] = []
    for doc in docs:
        if isinstance(doc, list):
            raw_items.extend(x for x in doc if isinstance(x, dict))
        elif isinstance(doc, dict):
            if str(doc.get('kind', '')).strip().lower() == 'list' and isinstance(doc.get('items'), list):
                raw_items.extend(x for x in doc['items'] if isinstance(x, dict))
            else:
                raw_items.append(doc)

    # Filter to recognized K8s manifests
    resources: list[dict] = []
    declared_namespaces: OrderedDict[str, dict] = OrderedDict()
    has_explicit_ns = False
    for obj in raw_items:
        raw_kind = str(obj.get('kind') or '').strip()
        canon_kind = _K8S_SUPPORTED_KINDS.get(raw_kind.lower())
        if not canon_kind:
            continue
        meta = obj.get('metadata') if isinstance(obj.get('metadata'), dict) else {}
        rname = str(meta.get('name') or '').strip()
        if not rname:
            continue
        ns = str(meta.get('namespace') or '').strip()
        if canon_kind == 'Namespace':
            declared_namespaces[rname] = obj
            has_explicit_ns = True
            continue
        if ns:
            has_explicit_ns = True
        resources.append({
            'kind': canon_kind,
            'name': rname,
            'ns': ns or 'default',
            'explicit_ns': bool(ns),
            'raw': obj,
        })

    if not resources and not declared_namespaces:
        raise ValueError('Kubernetes input contains no recognized Kubernetes resources')

    used_ids: set[str] = set()
    # Assign deterministic, readable IDs
    kind_short = {
        'Ingress': 'ing', 'Service': 'svc', 'Deployment': 'deploy', 'StatefulSet': 'sts',
        'DaemonSet': 'ds', 'CronJob': 'cj', 'Job': 'job', 'Pod': 'pod',
        'ConfigMap': 'cm', 'Secret': 'sec', 'PersistentVolumeClaim': 'pvc',
        'HorizontalPodAutoscaler': 'hpa', 'Namespace': 'ns',
    }
    ns_set = {r['ns'] for r in resources}
    multi_ns = len(ns_set) > 1 or has_explicit_ns

    # Lookup tables for edge inference
    by_ns_kind_name: dict[tuple[str, str, str], str] = {}
    by_kind_name: dict[tuple[str, str], list[str]] = {}
    workloads_by_ns: dict[str, list[dict]] = {}
    ns_members: OrderedDict[str, list[str]] = OrderedDict()
    for ns_name in declared_namespaces:
        ns_members.setdefault(ns_name, [])

    node_elements: list[dict] = []

    # Edge case: manifest ONLY defines Namespace objects
    if not resources and declared_namespaces:
        for ns_name in declared_namespaces:
            nid = _sanitize_id(f'ns_{ns_name}', used_ids, prefix='ns')
            node_elements.append({'t': 'k8s', 'kind': 'namespace', 'id': nid, 'title': ns_name})
        spec: dict = {
            'strategy': 'architecture',
            'layout': 'dag-lr',
            'layoutRankGap': 100,
            'layoutGap': 56,
            'elements': node_elements,
        }
        eff_title = title or name or 'Kubernetes Namespaces'
        if eff_title:
            spec['title'] = eff_title
        return spec

    for res in resources:
        kind = res['kind']
        rname = res['name']
        ns = res['ns']
        obj = res['raw']
        spec_d = obj.get('spec') if isinstance(obj.get('spec'), dict) else {}
        prefix = kind_short.get(kind, 'k8s')
        base_id = f'{ns}_{prefix}_{rname}' if multi_ns and len(ns_set) > 1 else f'{prefix}_{rname}'
        rid = _sanitize_id(base_id, used_ids, prefix=prefix)
        res['id'] = rid
        by_ns_kind_name[(ns, kind, rname)] = rid
        by_kind_name.setdefault((kind, rname), []).append(rid)
        ns_members.setdefault(ns, []).append(rid)

        pod_spec, pod_labels = _k8s_pod_spec_and_labels(kind, obj)
        res['pod_spec'] = pod_spec
        res['pod_labels'] = pod_labels
        if kind in _K8S_WORKLOAD_KINDS:
            workloads_by_ns.setdefault(ns, []).append(res)

        if kind == 'Ingress':
            hosts: list[str] = []
            rules = spec_d.get('rules')
            if isinstance(rules, list):
                for rl in rules:
                    if isinstance(rl, dict) and rl.get('host'):
                        h = str(rl['host']).strip()
                        if h and h not in hosts:
                            hosts.append(h)
            el: dict = {'t': 'k8s', 'kind': 'ingress', 'id': rid, 'title': _trunc(rname, 26)}
            if hosts:
                el['sub'] = _trunc(', '.join(hosts[:2]), 28)
            node_elements.append(el)

        elif kind == 'Service':
            stype = str(spec_d.get('type') or 'ClusterIP')
            ports_txt: list[str] = []
            ports = spec_d.get('ports')
            if isinstance(ports, list):
                for p in ports[:2]:
                    if isinstance(p, dict) and p.get('port') is not None:
                        ports_txt.append(f":{p['port']}")
            sub = f"{stype} {' '.join(ports_txt)}".strip()
            el = {'t': 'k8s', 'kind': 'svc', 'id': rid, 'title': _trunc(rname, 26), 'sub': _trunc(sub, 28)}
            node_elements.append(el)

        elif kind in ('Deployment', 'StatefulSet', 'DaemonSet'):
            k8s_kind = 'statefulset' if kind == 'StatefulSet' else 'deployment'
            img = _k8s_first_image(pod_spec)
            short_img = _short_image_name(img)
            t_lbl = _trunc(rname, 26)
            sub_lbl = (
                _trunc(f'DaemonSet · {short_img}' if short_img else 'DaemonSet', 28)
                if kind == 'DaemonSet'
                else short_img
            )
            kw = max(160, round(max(_est_text_w(t_lbl, 16) + 46, _est_text_w(sub_lbl, 13) + 40)))
            kh = 80 if sub_lbl else 72
            el = {'t': 'k8s', 'kind': k8s_kind, 'id': rid, 'title': t_lbl, 'w': kw, 'h': kh}
            reps = spec_d.get('replicas')
            if isinstance(reps, int) and reps > 0:
                el['replicas'] = reps
            if sub_lbl:
                el['sub'] = sub_lbl
            ic = _image_to_brand_icon(img)
            if ic:
                el['icon'] = ic
            node_elements.append(el)

        elif kind == 'CronJob':
            sched = str(spec_d.get('schedule') or '').strip()
            img = _short_image_name(_k8s_first_image(pod_spec))
            sub = sched or img
            el = {'t': 'k8s', 'kind': 'cronjob', 'id': rid, 'title': _trunc(rname, 26)}
            if sub:
                el['sub'] = _trunc(sub, 26)
            node_elements.append(el)

        elif kind in ('Job', 'Pod'):
            img = _k8s_first_image(pod_spec)
            short_img = _short_image_name(img)
            t_lbl = _trunc(rname, 26)
            sub_lbl = _trunc(f'Job · {short_img}' if short_img else 'Job', 28) if kind == 'Job' else short_img
            kw = max(156, round(max(_est_text_w(t_lbl, 16) + 46, _est_text_w(sub_lbl, 13) + 40)))
            kh = 80 if sub_lbl else 72
            el = {'t': 'k8s', 'kind': 'pod', 'id': rid, 'title': t_lbl, 'w': kw, 'h': kh}
            if sub_lbl:
                el['sub'] = sub_lbl
            ic = _image_to_brand_icon(img)
            if ic:
                el['icon'] = ic
            node_elements.append(el)

        elif kind == 'ConfigMap':
            data_d = obj.get('data') if isinstance(obj.get('data'), dict) else {}
            el = {'t': 'k8s', 'kind': 'configmap', 'id': rid, 'title': _trunc(rname, 26)}
            if data_d:
                el['sub'] = f'{len(data_d)} key{"s" if len(data_d) != 1 else ""}'
            node_elements.append(el)

        elif kind == 'Secret':
            sec_type = str(obj.get('type') or '').strip()
            short_type = sec_type.split('/')[-1] if sec_type else ''
            data_d = obj.get('data') if isinstance(obj.get('data'), dict) else (
                obj.get('stringData') if isinstance(obj.get('stringData'), dict) else {}
            )
            sub_parts = []
            if short_type and short_type.lower() != 'opaque':
                sub_parts.append(short_type)
            if data_d:
                sub_parts.append(f'{len(data_d)} key{"s" if len(data_d) != 1 else ""}')
            el = {'t': 'k8s', 'kind': 'secret', 'id': rid, 'title': _trunc(rname, 26)}
            if sub_parts:
                el['sub'] = _trunc(' · '.join(sub_parts), 26)
            node_elements.append(el)

        elif kind == 'PersistentVolumeClaim':
            reqs = (spec_d.get('resources') or {}).get('requests') if isinstance(spec_d.get('resources'), dict) else {}
            storage = str(reqs.get('storage') or '').strip() if isinstance(reqs, dict) else ''
            sc = str(spec_d.get('storageClassName') or '').strip()
            sub = ' · '.join(x for x in (storage, sc) if x)
            el = {'t': 'k8s', 'kind': 'pvc', 'id': rid, 'title': _trunc(rname, 26)}
            if sub:
                el['sub'] = _trunc(sub, 26)
            node_elements.append(el)

        elif kind == 'HorizontalPodAutoscaler':
            min_r = spec_d.get('minReplicas', 1)
            max_r = spec_d.get('maxReplicas')
            rng = f'\n{min_r}-{max_r} pods' if max_r is not None else ''
            node_elements.append({
                't': 'node',
                'preset': 'nodegroup',
                'id': rid,
                'text': f'HPA: {_trunc(rname, 20)}{rng}',
            })

    def _lookup_target(ns: str, kind: str, target_name: str) -> str | None:
        if not target_name:
            return None
        hit = by_ns_kind_name.get((ns, kind, target_name))
        if hit:
            return hit
        cands = by_kind_name.get((kind, target_name), [])
        return cands[0] if len(cands) == 1 else None

    # Infer edges
    edge_elements: list[dict] = []
    seen_edges: set[tuple[str, str]] = set()

    def _add_edge(src: str, dst: str, *, label: str = '', dashed: bool = False) -> None:
        if not src or not dst or src == dst or (src, dst) in seen_edges:
            return
        seen_edges.add((src, dst))
        arr: dict = {'t': 'arrow', 'from': src, 'to': dst}
        if dashed:
            arr['dashed'] = True
        if label:
            arr['text'] = _trunc(label, 22)
            arr['size'] = 14
        edge_elements.append(arr)

    for res in resources:
        kind = res['kind']
        ns = res['ns']
        rid = res['id']
        obj = res['raw']
        spec_d = obj.get('spec') if isinstance(obj.get('spec'), dict) else {}

        if kind == 'Ingress':
            svc_routes: OrderedDict[str, list[str]] = OrderedDict()

            def _rec_backend(backend: Any, route_lbl: str) -> None:
                if not isinstance(backend, dict):
                    return
                sname = None
                svc_obj = backend.get('service')
                if isinstance(svc_obj, dict) and svc_obj.get('name'):
                    sname = str(svc_obj['name']).strip()
                elif backend.get('serviceName'):
                    sname = str(backend['serviceName']).strip()
                if sname:
                    svc_routes.setdefault(sname, [])
                    if route_lbl and route_lbl not in svc_routes[sname]:
                        svc_routes[sname].append(route_lbl)

            _rec_backend(spec_d.get('defaultBackend') or spec_d.get('backend'), 'default')
            rules = spec_d.get('rules')
            if isinstance(rules, list):
                for rl in rules:
                    if not isinstance(rl, dict):
                        continue
                    host = str(rl.get('host') or '').strip()
                    http_obj = rl.get('http') if isinstance(rl.get('http'), dict) else {}
                    paths = http_obj.get('paths')
                    if isinstance(paths, list):
                        for p in paths:
                            if not isinstance(p, dict):
                                continue
                            path_s = str(p.get('path') or '/').strip()
                            lbl = f'{host}{path_s}' if (host and len(host) + len(path_s) <= 24) else path_s
                            _rec_backend(p.get('backend'), lbl)

            for sname, labels in svc_routes.items():
                dst = _lookup_target(ns, 'Service', sname)
                if dst:
                    lbl = ', '.join(labels[:2]) if labels else ''
                    _add_edge(rid, dst, label=lbl)

        elif kind == 'Service':
            selector = spec_d.get('selector')
            if isinstance(selector, dict) and selector:
                # Port label if single concise port
                port_lbl = ''
                ports = spec_d.get('ports')
                if isinstance(ports, list) and ports and isinstance(ports[0], dict):
                    tp = ports[0].get('targetPort') or ports[0].get('port')
                    if tp is not None:
                        port_lbl = f':{tp}'
                for wl in workloads_by_ns.get(ns, []):
                    if _k8s_labels_match(selector, wl['pod_labels']):
                        _add_edge(rid, wl['id'], label=port_lbl)

        elif kind in ('Deployment', 'StatefulSet', 'DaemonSet', 'Pod', 'Job', 'CronJob'):
            pvcs, cms, secrets = _k8s_extract_pod_refs(res['pod_spec'])
            # StatefulSet volumeClaimTemplates matching standalone PVCs
            vcts = spec_d.get('volumeClaimTemplates')
            if isinstance(vcts, list):
                for vct in vcts:
                    if isinstance(vct, dict) and isinstance(vct.get('metadata'), dict):
                        vname = str(vct['metadata'].get('name') or '').strip()
                        if vname and vname not in pvcs:
                            pvcs.append(vname)
            for pname in pvcs:
                dst = _lookup_target(ns, 'PersistentVolumeClaim', pname)
                if dst:
                    _add_edge(rid, dst, label='mount', dashed=True)
            for cname in cms:
                dst = _lookup_target(ns, 'ConfigMap', cname)
                if dst:
                    _add_edge(rid, dst, label='config', dashed=True)
            for secname in secrets:
                dst = _lookup_target(ns, 'Secret', secname)
                if dst:
                    _add_edge(rid, dst, label='secret', dashed=True)

        elif kind == 'HorizontalPodAutoscaler':
            ref = spec_d.get('scaleTargetRef')
            if isinstance(ref, dict):
                t_name = str(ref.get('name') or '').strip()
                t_kind_raw = str(ref.get('kind') or '').strip()
                t_kind = _K8S_SUPPORTED_KINDS.get(t_kind_raw.lower(), 'Deployment')
                dst = _lookup_target(ns, t_kind, t_name)
                if not dst:
                    for fallback_k in ('Deployment', 'StatefulSet', 'DaemonSet'):
                        dst = _lookup_target(ns, fallback_k, t_name)
                        if dst:
                            break
                if dst:
                    min_r = spec_d.get('minReplicas', 1)
                    max_r = spec_d.get('maxReplicas')
                    lbl = f'scale {min_r}-{max_r}' if max_r is not None else 'scales'
                    _add_edge(rid, dst, label=lbl, dashed=True)

    # Namespace `cloudzone` containers when explicit namespace metadata or multiple namespaces exist
    zone_elements: list[dict] = []
    if multi_ns:
        for ns_name, members in ns_members.items():
            if not members:
                continue
            zid = _sanitize_id(f'ns_{ns_name}', used_ids, prefix='ns')
            zone_elements.append({
                't': 'cloudzone',
                'id': zid,
                'provider': 'k8s',
                'title': ns_name,
                'contains': list(members),
            })

    non_empty_ns = [ns_name for ns_name, members in ns_members.items() if members]
    node_ids_all = [el['id'] for el in node_elements if isinstance(el, dict) and el.get('id')]
    edge_pairs_all = [
        (el['from'], el['to'])
        for el in edge_elements
        if isinstance(el, dict) and el.get('from') and el.get('to')
    ]
    chain_layers = _k8s_chain_depth(node_ids_all, edge_pairs_all)
    if layout is not None:
        eff_layout = layout
    elif chain_layers >= 4 and len(non_empty_ns) <= 1:
        # Deep single-namespace chains (e.g. Ingress -> Service -> Deployment -> PVC)
        # automatically adapt orientation to fit blog columns without shrinking text < 8px.
        eff_layout = 'dag-auto'
    else:
        eff_layout = 'dag-lr'

    spec_out: dict = {
        'strategy': 'architecture',
        'layout': eff_layout,
        'layoutGap': 58,
        'elements': zone_elements + node_elements + edge_elements,
    }
    eff_title = title or name
    if not eff_title:
        non_def = [k for k in ns_members if ns_members[k] and k != 'default']
        eff_title = f'Kubernetes: {non_def[0]}' if len(non_def) == 1 else 'Kubernetes Architecture'
    spec_out['title'] = eff_title
    return spec_out


# ═══════════════════════════ 2. GITHUB ACTIONS IMPORTER ═══════════════════════════

def _gha_extract_triggers(on_val: Any) -> list[tuple[str, str]]:
    """Extract `[(event_name, concise_detail), ...]` from a GitHub Actions `on:` block."""
    triggers: list[tuple[str, str]] = []
    if isinstance(on_val, str) and on_val.strip():
        triggers.append((on_val.strip(), ''))
    elif isinstance(on_val, list):
        for item in on_val:
            if isinstance(item, str) and item.strip():
                triggers.append((item.strip(), ''))
    elif isinstance(on_val, dict):
        for ev, cfg in on_val.items():
            ev_s = str(ev).strip()
            if not ev_s:
                continue
            detail = ''
            if ev_s == 'schedule' and isinstance(cfg, list):
                crons = [str(it.get('cron')).strip() for it in cfg if isinstance(it, dict) and it.get('cron')]
                if crons:
                    detail = crons[0]
            elif isinstance(cfg, dict):
                parts: list[str] = []
                branches = cfg.get('branches')
                if isinstance(branches, list) and branches:
                    parts.append(', '.join(str(b) for b in branches[:2]))
                elif isinstance(branches, str):
                    parts.append(branches)
                tags = cfg.get('tags')
                if isinstance(tags, list) and tags:
                    parts.append('tags: ' + ', '.join(str(t) for t in tags[:2]))
                types_v = cfg.get('types')
                if not parts and isinstance(types_v, list) and types_v:
                    parts.append(', '.join(str(t) for t in types_v[:2]))
                detail = '; '.join(parts)
            triggers.append((ev_s, _trunc(detail, 26) if detail else ''))
    return triggers


def _gha_short_runner(runs_on: Any) -> str:
    if isinstance(runs_on, list):
        toks = [str(x).strip() for x in runs_on if x]
        raw = ', '.join(toks[:2])
    elif isinstance(runs_on, str):
        raw = runs_on.strip()
    else:
        return ''
    if not raw:
        return ''
    low = raw.lower()
    if '${{' in raw:
        m = re.search(r'matrix\.([A-Za-z0-9_-]+)', raw)
        return f'matrix.{m.group(1)}' if m else 'matrix-os'
    if 'ubuntu' in low:
        return 'ubuntu'
    if 'macos' in low:
        return 'macos'
    if 'windows' in low:
        return 'windows'
    if 'self-hosted' in low:
        return 'self-hosted'
    return _trunc(raw, 18)


def _gha_matrix_badge(strategy: Any) -> str:
    if not isinstance(strategy, dict):
        return ''
    mat = strategy.get('matrix')
    if not isinstance(mat, dict):
        return ''
    dims: list[tuple[str, int]] = []
    for k, v in mat.items():
        if str(k) in ('include', 'exclude'):
            continue
        if isinstance(v, list) and v:
            dims.append((str(k), len(v)))
    if not dims:
        inc = mat.get('include')
        if isinstance(inc, list) and inc:
            return f'matrix ×{len(inc)}'
        return 'matrix'
    if len(dims) == 1:
        dk, cnt = dims[0]
        return _trunc(f'matrix: {dk}×{cnt}', 18)
    shape = '×'.join(str(c) for _, c in dims[:3])
    return f'matrix {shape}'


def _gha_job_icon(job_id: str, job_name: str, step_uses: list[str]) -> str:
    hay = f"{job_id} {job_name} {' '.join(step_uses)}".lower()
    if 'docker' in hay or 'build-push-action' in hay:
        return _valid_brand_icon('docker') or 'githubactions'
    if 'kubernetes' in hay or 'kubectl' in hay or 'helm' in hay:
        return _valid_brand_icon('kubernetes') or 'githubactions'
    if 'terraform' in hay:
        return _valid_brand_icon('terraform') or 'githubactions'
    if 'aws-actions' in hay:
        return _valid_brand_icon('aws') or 'githubactions'
    if 'google-github-actions' in hay:
        return _valid_brand_icon('gcp') or 'githubactions'
    return 'githubactions'


def import_gha(text: str, *, name: str | None = None, title: str | None = None) -> dict:
    """Convert a GitHub Actions workflow YAML file into a `dag-lr` CI/CD spec."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('GitHub Actions input is empty')
    _check_input_size(text, 'GitHub Actions input')
    doc = parse_yaml(text)
    if not isinstance(doc, dict):
        raise ValueError('GitHub Actions workflow must be a YAML mapping')
    jobs = doc.get('jobs')
    if not isinstance(jobs, dict) or not jobs:
        raise ValueError('GitHub Actions workflow contains no "jobs" definitions')

    wf_name = str(doc.get('name') or '').strip()
    on_val = doc.get('on') if 'on' in doc else doc.get(True)
    triggers = _gha_extract_triggers(on_val)

    used_ids: set[str] = set()
    job_id_map: OrderedDict[str, str] = OrderedDict()
    for jkey in jobs:
        job_id_map[str(jkey)] = _sanitize_id(f'job_{jkey}', used_ids, prefix='job')

    # Parse job metadata, needs, and artifact upload/download
    job_meta: OrderedDict[str, dict] = OrderedDict()
    artifact_producers: dict[str, list[str]] = {}
    artifact_consumers: list[tuple[str, str]] = []
    root_jobs: list[str] = []

    for jkey, jcfg in jobs.items():
        jk = str(jkey)
        cfg = jcfg if isinstance(jcfg, dict) else {}
        disp = str(cfg.get('name') or jk).strip()
        runner = _gha_short_runner(cfg.get('runs-on'))
        matrix_b = _gha_matrix_badge(cfg.get('strategy'))

        env_raw = cfg.get('environment')
        env_name = ''
        if isinstance(env_raw, str):
            env_name = env_raw.strip()
        elif isinstance(env_raw, dict) and env_raw.get('name'):
            env_name = str(env_raw['name']).strip()

        raw_needs = cfg.get('needs')
        needs_list: list[str] = []
        if isinstance(raw_needs, str) and raw_needs.strip():
            needs_list = [raw_needs.strip()]
        elif isinstance(raw_needs, list):
            needs_list = [str(x).strip() for x in raw_needs if x]
        valid_needs = [dep for dep in needs_list if dep in job_id_map and dep != jk]
        if not valid_needs:
            root_jobs.append(jk)

        steps = cfg.get('steps') if isinstance(cfg.get('steps'), list) else []
        reusable = str(cfg.get('uses') or '').strip()
        step_uses: list[str] = []
        notable_actions: list[str] = []
        for st in steps:
            if not isinstance(st, dict):
                continue
            uses_s = str(st.get('uses') or '').strip()
            if not uses_s:
                continue
            step_uses.append(uses_s)
            action_base = uses_s.split('@', 1)[0]
            action_short = action_base.split('/')[-1]
            with_d = st.get('with') if isinstance(st.get('with'), dict) else {}
            if 'upload-artifact' in action_base.lower():
                art_name = str(with_d.get('name') or 'artifact').strip()
                artifact_producers.setdefault(art_name, [])
                if jk not in artifact_producers[art_name]:
                    artifact_producers[art_name].append(jk)
            elif 'download-artifact' in action_base.lower():
                art_name = str(with_d.get('name') or '*').strip()
                artifact_consumers.append((jk, art_name))
            elif action_short not in ('checkout',) and action_short not in notable_actions:
                notable_actions.append(action_short)

        if reusable and not steps:
            sub = _trunc(f"uses: {reusable.split('/')[-1].split('@')[0]}", 28)
        elif steps:
            s_cnt = f"{len(steps)} step{'s' if len(steps) != 1 else ''}"
            if notable_actions:
                sub = _trunc(f"{s_cnt} · {', '.join(notable_actions[:2])}", 30)
            else:
                sub = s_cnt
        else:
            sub = ''

        job_meta[jk] = {
            'id': job_id_map[jk],
            'label': _trunc(disp, 26),
            'runner': runner,
            'matrix': matrix_b,
            'env': _trunc(env_name, 16) if env_name else '',
            'needs': valid_needs,
            'sub': sub,
            'icon': _gha_job_icon(jk, disp, step_uses + ([reusable] if reusable else [])),
        }

    if not root_jobs:
        # Cycle fallback: treat first job as entry point
        root_jobs.append(next(iter(job_meta)))

    elements: list[dict] = []
    trigger_ids: list[str] = []

    # Emit trigger node(s)
    if triggers:
        if len(triggers) == 1 or len(root_jobs) == 1:
            for ev, det in triggers[:4]:
                tid = _sanitize_id(f'trig_{ev}', used_ids, prefix='trig')
                trigger_ids.append(tid)
                ev_low = ev.lower()
                if ev_low == 'schedule':
                    preset = 'cron'
                elif ev_low == 'push':
                    preset = 'git'
                elif ev_low in ('pull_request', 'pull_request_target'):
                    preset = 'github'
                elif ev_low == 'workflow_dispatch':
                    preset = 'cli'
                else:
                    preset = 'webhook'
                t_label = f'on: {ev}' + (f'\n{det}' if det else '')
                elements.append({'t': 'node', 'preset': preset, 'id': tid, 'text': t_label})
        else:
            # Combined trigger hub avoids K_{m,n} crossings when multiple triggers fan into multiple root jobs
            tid = _sanitize_id('triggers', used_ids, prefix='trig')
            trigger_ids.append(tid)
            lines = [f'{ev} ({det})' if det else ev for ev, det in triggers[:4]]
            if len(triggers) > 4:
                lines.append(f'+{len(triggers) - 4} more')
            hub_txt = 'Triggers\n' + '\n'.join(lines)
            w_hub = max(168, round(_est_text_w(hub_txt, 15) + 46))
            h_hub = max(72, round((len(lines) + 1) * 15 * 1.35 + 24))
            elements.append({
                't': 'service',
                'kind': 'tool',
                'icon': 'github',
                'id': tid,
                'w': w_hub,
                'h': h_hub,
                'size': 15,
                'color': 'l4',
                'fill': 'soft',
                'text': hub_txt,
            })

    # Emit job nodes with runner / matrix / environment tags
    for jk, info in job_meta.items():
        lbl = info['label']
        sub = info['sub']
        w = max(172, round(max(_est_text_w(lbl, 16), _est_text_w(sub, 13)) + 58))
        h = 74 if sub else 60
        tags: list[dict] = []
        if info['matrix']:
            tags.append({'text': info['matrix'], 'pos': 'tl'})
        if info['runner']:
            tags.append({'text': info['runner'], 'pos': 'bl'})
        if info['env']:
            tags.append({'text': f"env: {info['env']}", 'pos': 'br', 'color': 'l3'})
        node_el: dict = {
            't': 'service',
            'kind': 'worker',
            'icon': info['icon'],
            'id': info['id'],
            'w': w,
            'h': h,
            'size': 16,
            'text': lbl,
        }
        if sub:
            node_el['sub'] = sub
        if info['env']:
            node_el['color'] = 'l3'
        if tags:
            node_el['tags'] = tags
        elements.append(node_el)

    # Wire trigger -> root jobs
    edge_by_pair: OrderedDict[tuple[str, str], dict] = OrderedDict()

    def _ensure_edge(src_id: str, dst_id: str, **props: Any) -> dict:
        key = (src_id, dst_id)
        if key not in edge_by_pair:
            edge_by_pair[key] = {'t': 'arrow', 'from': src_id, 'to': dst_id}
        edge_by_pair[key].update(props)
        return edge_by_pair[key]

    for tid in trigger_ids:
        for rj in root_jobs:
            _ensure_edge(tid, job_meta[rj]['id'])

    # Wire `needs` DAG edges
    for jk, info in job_meta.items():
        for dep in info['needs']:
            _ensure_edge(job_meta[dep]['id'], info['id'])

    # Wire artifact flows as dashed arrows
    has_artifacts = False
    for dst_jk, art_name in artifact_consumers:
        if art_name == '*':
            producers = [p for plist in artifact_producers.values() for p in plist]
            lbl = 'artifacts'
        else:
            producers = artifact_producers.get(art_name, [])
            lbl = _trunc(art_name, 16)
        for src_jk in producers:
            if src_jk == dst_jk:
                continue
            src_id, dst_id = job_meta[src_jk]['id'], job_meta[dst_jk]['id']
            _ensure_edge(src_id, dst_id, dashed=True, color='l6', text=lbl, size=14)
            has_artifacts = True

    elements.extend(edge_by_pair.values())

    spec_out: dict = {
        'strategy': 'architecture',
        'colorMode': 'cloud',
        'layout': 'dag-lr',
        'layoutRankGap': 148 if has_artifacts else 124,
        'layoutGap': 64,
        'elements': elements,
    }
    spec_out['title'] = title or name or wf_name or 'GitHub Actions Workflow'
    return spec_out


# ═══════════════════════════ 3. PRISMA SCHEMA IMPORTER ═══════════════════════════

def _strip_c_comments(text: str) -> str:
    """Strip `// ...`, `/// ...`, and `/* ... */` comments outside string literals."""
    out: list[str] = []
    i, n = 0, len(text)
    in_dq = False
    while i < n:
        ch = text[i]
        if in_dq:
            out.append(ch)
            if ch == '\\' and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_dq = False
            i += 1
            continue
        if ch == '"':
            in_dq = True
            out.append(ch)
            i += 1
        elif ch == '/' and i + 1 < n and text[i + 1] == '/':
            while i < n and text[i] != '\n':
                i += 1
        elif ch == '/' and i + 1 < n and text[i + 1] == '*':
            i += 2
            while i + 1 < n and not (text[i] == '*' and text[i + 1] == '/'):
                i += 1
            i += 2
            out.append(' ')
        else:
            out.append(ch)
            i += 1
    return ''.join(out)


_HCL_HEREDOC_RE = re.compile(r'<<-?([A-Za-z_][A-Za-z0-9_]*)[ \t]*\r?\n')
_TF_SEG_INDEX_RE = re.compile(r'\[[^\]]+\](?=\.|$)')


def _hcl_heredoc_span(text: str, pos: int) -> tuple[int, int, int] | None:
    """If `text` starts an HCL heredoc (`<<EOF` / `<<-EOF`) at `pos`, return `(body_start, body_end, end_idx)`."""
    m_hd = _HCL_HEREDOC_RE.match(text, pos)
    if not m_hd:
        return None
    delim = m_hd.group(1)
    body_start = m_hd.end()
    end_rx = re.compile(rf'(?m)^[ \t]*{re.escape(delim)}[ \t]*\r?$')
    m_end = end_rx.search(text, body_start)
    if m_end:
        return body_start, m_end.start(), m_end.end()
    return body_start, len(text), len(text)


def _extract_balanced(
    text: str,
    open_idx: int,
    open_ch: str,
    close_ch: str,
    *,
    allow_heredoc: bool = False,
) -> tuple[str, int] | None:
    if open_idx >= len(text) or text[open_idx] != open_ch:
        return None
    depth = 0
    in_dq = False
    i, n = open_idx, len(text)
    while i < n:
        ch = text[i]
        if in_dq:
            if ch == '\\' and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_dq = False
        else:
            if allow_heredoc and ch == '<' and i + 1 < n and text[i + 1] == '<':
                span = _hcl_heredoc_span(text, i)
                if span is not None:
                    i = span[2]
                    continue
            if ch == '"':
                in_dq = True
            elif ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
                if depth == 0:
                    return text[open_idx + 1:i], i
        i += 1
    return None


def _parse_prisma_relation_attr(attr_body: str) -> dict:
    """Parse inside `@relation(...)` -> `{name, fields, references}`."""
    res: dict[str, Any] = {'name': None, 'fields': [], 'references': []}
    for part in _split_top_level(attr_body, ','):
        p = part.strip()
        if not p:
            continue
        m_f = re.match(r'^fields\s*:\s*\[([^\]]*)\]$', p)
        if m_f:
            res['fields'] = [x.strip() for x in m_f.group(1).split(',') if x.strip()]
            continue
        m_r = re.match(r'^references\s*:\s*\[([^\]]*)\]$', p)
        if m_r:
            res['references'] = [x.strip() for x in m_r.group(1).split(',') if x.strip()]
            continue
        m_n = re.match(r'^name\s*:\s*"([^"]*)"$', p)
        if m_n:
            res['name'] = m_n.group(1)
            continue
        m_q = re.match(r'^"([^"]*)"$', p)
        if m_q and res['name'] is None:
            res['name'] = m_q.group(1)
    return res


def import_prisma(text: str, *, name: str | None = None, title: str | None = None) -> dict:
    """Convert a Prisma schema (`schema.prisma`) into a crow's-foot `data-model` spec."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('Prisma schema input is empty')
    _check_input_size(text, 'Prisma schema input')
    cleaned = _strip_c_comments(_strip_code_fence(text))

    provider: str | None = None
    models: OrderedDict[str, dict] = OrderedDict()
    enums: OrderedDict[str, list[str]] = OrderedDict()

    block_re = re.compile(r'\b(datasource|generator|model|view|enum)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\{')
    pos = 0
    while True:
        m = block_re.search(cleaned, pos)
        if not m:
            break
        bkind, bname = m.group(1), m.group(2)
        bal = _extract_balanced(cleaned, m.end() - 1, '{', '}')
        if bal is None:
            raise ValueError(f"Prisma schema has unclosed block '{bkind} {bname}'")
        body, close_i = bal
        pos = close_i + 1

        if bkind == 'datasource':
            mp = re.search(r'\bprovider\s*=\s*"([^"]+)"', body)
            if mp:
                provider = mp.group(1).strip()
        elif bkind == 'enum':
            vals: list[str] = []
            for raw_ln in body.splitlines():
                ln = raw_ln.strip()
                if not ln or ln.startswith('@'):
                    continue
                tok = ln.split()[0]
                if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', tok):
                    vals.append(tok)
            enums[bname] = vals
        elif bkind in ('model', 'view'):
            fields: OrderedDict[str, dict] = OrderedDict()
            model_pks: list[str] = []
            model_uqs: list[str] = []

            for raw_ln in body.splitlines():
                ln = raw_ln.strip()
                if not ln:
                    continue
                # Block-level attributes: @@id([...]), @@unique([...])
                if ln.startswith('@@'):
                    m_id = re.match(r'^@@id\s*\(\s*\[([^\]]+)\]', ln)
                    if m_id:
                        model_pks.extend(x.strip().split('(')[0] for x in m_id.group(1).split(',') if x.strip())
                    m_uq = re.match(r'^@@unique\s*\(\s*\[([^\]]+)\]', ln)
                    if m_uq:
                        uqs = [x.strip().split('(')[0] for x in m_uq.group(1).split(',') if x.strip()]
                        if len(uqs) == 1:
                            model_uqs.append(uqs[0])
                    continue

                m_fld = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)\s+([A-Za-z_][A-Za-z0-9_]*(?:\([^)]*\))?)(\[\]|\?)?(.*)$', ln)
                if not m_fld:
                    continue
                fname, base_type, mod, attrs_str = m_fld.groups()
                is_list = (mod == '[]')
                is_opt = (mod == '?')
                is_pk = bool(re.search(r'(?<!@)@id\b', attrs_str))
                is_uq = bool(re.search(r'(?<!@)@unique\b', attrs_str))

                rel_info: dict | None = None
                m_rel = re.search(r'(?<!@)@relation\s*\(', attrs_str)
                if m_rel:
                    rbal = _extract_balanced(attrs_str, m_rel.end() - 1, '(', ')')
                    if rbal is not None:
                        rel_info = _parse_prisma_relation_attr(rbal[0])

                fields[fname] = {
                    'name': fname,
                    'base_type': base_type,
                    'is_list': is_list,
                    'is_opt': is_opt,
                    'pk': is_pk,
                    'fk': False,
                    'unique': is_uq,
                    'relation': rel_info,
                }

            for pk_f in model_pks:
                if pk_f in fields:
                    fields[pk_f]['pk'] = True
            for uq_f in model_uqs:
                if uq_f in fields:
                    fields[uq_f]['unique'] = True

            models[bname] = {'name': bname, 'fields': fields}

    if not models and not enums:
        raise ValueError('Prisma schema contains no model or enum definitions')

    model_names = set(models.keys())
    enum_names = set(enums.keys())

    # Resolve relationships between models
    explicit_rels: list[dict] = []
    implicit_list_pairs: list[tuple[str, str, str | None, str]] = []  # (modelA, modelB, rel_name, field_name)
    referenced_parents: set[str] = set()

    for mname, minfo in models.items():
        for fld in minfo['fields'].values():
            target = fld['base_type']
            if target not in model_names:
                continue
            rel = fld['relation']
            if rel and rel.get('fields'):
                fk_cols = rel['fields']
                for fc in fk_cols:
                    if fc in minfo['fields']:
                        minfo['fields'][fc]['fk'] = True
                # Inspect inverse field on parent model to determine 1:1 vs 1:N
                parent_fields = models[target]['fields'].values()
                inv_matches = [
                    pf for pf in parent_fields
                    if pf['base_type'] == mname
                    and (
                        rel.get('name') is None
                        or (pf['relation'] and pf['relation'].get('name') == rel.get('name'))
                    )
                ]
                fk_col_obj = minfo['fields'].get(fk_cols[0], {})
                single_pk_count = sum(1 for f in minfo['fields'].values() if f['pk'])
                is_one_to_one = (
                    bool(fk_col_obj.get('unique'))
                    or (bool(fk_col_obj.get('pk')) and single_pk_count == 1)
                    or (len(inv_matches) == 1 and not inv_matches[0]['is_list'])
                )
                is_optional_fk = bool(fk_col_obj.get('is_opt')) or fld['is_opt']
                explicit_rels.append({
                    'parent': target,
                    'child': mname,
                    'fk_col': fk_cols[0],
                    'rel_name': rel.get('name'),
                    'one_to_one': is_one_to_one,
                    'optional': is_optional_fk,
                })
                referenced_parents.add(target)
            elif fld['is_list']:
                rel_name = rel.get('name') if rel else None
                implicit_list_pairs.append((mname, target, rel_name, fld['name']))

    # Detect implicit M:N relations (both A has B[] and B has A[], with no explicit FK between them)
    explicit_pairs = {(r['parent'], r['child']) for r in explicit_rels} | {
        (r['child'], r['parent']) for r in explicit_rels
    }
    list_lookup: set[tuple[str, str, str | None]] = {(a, b, rn) for a, b, rn, _ in implicit_list_pairs}
    mn_rels: list[tuple[str, str, str]] = []
    seen_mn: set[tuple[str, str, str | None]] = set()
    for a, b, rn, _fname in implicit_list_pairs:
        if a == b:
            continue
        if (b, a, rn) in list_lookup:
            canon_pair = (min(a, b), max(a, b), rn)
            if canon_pair in seen_mn:
                continue
            if rn is None and (a, b) in explicit_pairs:
                continue
            seen_mn.add(canon_pair)
            mn_rels.append((a, b, rn or 'm:n'))

    # Assign IDs and emit `entity` elements
    used_ids: set[str] = set()
    mid_map: dict[str, str] = {}
    eid_map: dict[str, str] = {}
    for mname in models:
        mid_map[mname] = _sanitize_id(mname, used_ids, prefix='mdl')
    for ename in enums:
        eid_map[ename] = _sanitize_id(f'enum_{ename}', used_ids, prefix='en')

    elements: list[dict] = []
    enum_edges: list[tuple[str, str, str]] = []

    for mname, minfo in models.items():
        field_lines: list[str] = []
        for fld in minfo['fields'].values():
            btype = fld['base_type']
            # Skip pure navigation relation fields (they are represented by crow's-foot edges)
            if btype in model_names:
                continue
            if btype in enum_names:
                enum_edges.append((mid_map[mname], eid_map[btype], fld['name']))
            mod_s = '[]' if fld['is_list'] else ('?' if fld['is_opt'] else '')
            flags: list[str] = []
            if fld['pk']:
                flags.append('PK')
            if fld['fk']:
                flags.append('FK')
            if fld['unique'] and not fld['pk']:
                flags.append('UQ')
            flag_s = f"  {', '.join(flags)}" if flags else ''
            field_lines.append(f"{fld['name']}: {btype}{mod_s}{flag_s}")
        if not field_lines:
            field_lines.append('(relation model)')
        ent: dict = {
            't': 'entity',
            'id': mid_map[mname],
            'name': mname,
            'fields': field_lines,
        }
        if mname in referenced_parents:
            ent['color'] = 'l4'
        elements.append(ent)

    for ename, evals in enums.items():
        show_vals = evals[:10]
        if len(evals) > 10:
            show_vals.append(f'+{len(evals) - 10} more')
        if not show_vals:
            show_vals = ['(empty)']
        elements.append({
            't': 'entity',
            'id': eid_map[ename],
            'name': f'«enum» {ename}',
            'fields': show_vals,
            'color': 'l6',
        })

    # Emit crow's-foot FK relationship arrows
    seen_fk: set[tuple[str, str, str]] = set()
    for rel in explicit_rels:
        p_id = mid_map[rel['parent']]
        c_id = mid_map[rel['child']]
        dedup = (p_id, c_id, rel['fk_col'])
        if dedup in seen_fk:
            continue
        seen_fk.add(dedup)
        if rel['one_to_one']:
            head = 'zero-one' if rel['optional'] else 'one'
        else:
            head = 'zero-many' if rel['optional'] else 'one-many'
        arr: dict = {
            't': 'arrow',
            'from': p_id,
            'to': c_id,
            'tail': 'one',
            'head': head,
            'size': 15,
            'labelDy': -22,
            'text': rel['fk_col'],
        }
        if p_id == c_id:
            arr['fromSide'] = 'top'
            arr['toSide'] = 'right'
            arr['route'] = 'u-top'
            arr['clearance'] = 34
        elements.append(arr)

    # Emit implicit M:N crow's-foot arrows
    for a, b, lbl in mn_rels:
        elements.append({
            't': 'arrow',
            'from': mid_map[a],
            'to': mid_map[b],
            'tail': 'many',
            'head': 'many',
            'size': 15,
            'text': _trunc(lbl, 20),
        })

    # Emit dashed model -> enum links (deduplicated per pair)
    seen_en: set[tuple[str, str]] = set()
    for m_id, e_id, fname in enum_edges:
        if (m_id, e_id) in seen_en:
            continue
        seen_en.add((m_id, e_id))
        elements.append({
            't': 'arrow',
            'from': m_id,
            'to': e_id,
            'dashed': True,
            'color': 'muted',
            'size': 14,
            'text': _trunc(fname, 18),
        })

    spec_out: dict = {
        'strategy': 'data-model',
        'layout': 'dag-lr',
        'layoutRankGap': 104,
        'layoutGap': 56,
        'elements': elements,
    }
    if title:
        spec_out['title'] = title
    elif name:
        spec_out['title'] = name
    elif provider:
        spec_out['title'] = f'Prisma Schema ({provider})'
    else:
        spec_out['title'] = 'Prisma Schema'
    return spec_out


# ═══════════════════════════ 4. OPENAPI / SWAGGER IMPORTER ═══════════════════════════

_HTTP_METHODS = ('get', 'post', 'put', 'patch', 'delete', 'head', 'options')
_OPENAPI_MAX_GROUPS = 8
_OPENAPI_MAX_ENDPOINTS_PER_GROUP = 6
_OPENAPI_MAX_SCHEMAS = 8
_OPENAPI_MAX_SCHEMA_FIELDS = 8


def _collect_openapi_refs(obj: Any, out: list[str], *, _depth: int = 0) -> None:
    """Recursively collect `#/components/schemas/<Name>` and `#/definitions/<Name>` references."""
    if _depth > MAX_YAML_DEPTH:
        raise ValueError(f'OpenAPI schema nesting depth exceeds maximum of {MAX_YAML_DEPTH}')
    if isinstance(obj, dict):
        ref = obj.get('$ref')
        if isinstance(ref, str):
            m = re.match(r'^#/(?:components/schemas|definitions)/([^/]+)$', ref.strip())
            if m:
                sname = m.group(1)
                if sname not in out:
                    out.append(sname)
        for v in obj.values():
            _collect_openapi_refs(v, out, _depth=_depth + 1)
    elif isinstance(obj, list):
        for item in obj:
            _collect_openapi_refs(item, out, _depth=_depth + 1)


def _openapi_group_from_path(path_str: str) -> str:
    segs = [s for s in path_str.strip('/').split('/') if s]
    for seg in segs:
        low = seg.lower()
        if low in ('api', 'rest', 'public', 'internal') or re.fullmatch(r'v\d+(?:\.\d+)?', low):
            continue
        if seg.startswith('{') and seg.endswith('}'):
            continue
        return seg.replace('-', ' ').replace('_', ' ').title()
    return 'General'


def _openapi_prop_type(prop: Any, *, _depth: int = 0) -> str:
    if _depth > MAX_YAML_DEPTH:
        raise ValueError(f'OpenAPI property nesting depth exceeds maximum of {MAX_YAML_DEPTH}')
    if not isinstance(prop, dict):
        return 'any'
    ref = prop.get('$ref')
    if isinstance(ref, str):
        return ref.rsplit('/', 1)[-1]
    ptype = str(prop.get('type') or '')
    if ptype == 'array':
        items = prop.get('items')
        inner = _openapi_prop_type(items, _depth=_depth + 1) if isinstance(items, dict) else 'any'
        return f'{inner}[]'
    if ptype:
        fmt = prop.get('format')
        if fmt in ('uuid', 'date-time', 'date', 'email', 'uri', 'int64', 'float', 'double'):
            return str(fmt)
        return ptype
    for comb in ('oneOf', 'anyOf', 'allOf'):
        if isinstance(prop.get(comb), list) and prop[comb]:
            return _openapi_prop_type(prop[comb][0], _depth=_depth + 1)
    return 'object'


def import_openapi(text: str, *, name: str | None = None, title: str | None = None) -> dict:
    """Convert OpenAPI 3.x or Swagger 2.0 (JSON or YAML) into an API Architecture Overview spec."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('OpenAPI input is empty')
    _check_input_size(text, 'OpenAPI input')
    raw = _strip_code_fence(text).strip()
    doc: Any = None
    if raw.startswith('{'):
        try:
            doc = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f'OpenAPI JSON is malformed: {exc}') from exc
        except RecursionError as exc:
            raise ValueError(f'OpenAPI JSON nesting depth exceeds maximum of {MAX_YAML_DEPTH}') from exc
        _check_nesting_depth(doc, MAX_YAML_DEPTH, 'OpenAPI')
    else:
        doc = parse_yaml(raw)

    if not isinstance(doc, dict):
        raise ValueError('OpenAPI document must be a JSON/YAML object')
    has_marker = ('openapi' in doc) or ('swagger' in doc)
    paths = doc.get('paths')
    if not has_marker and not isinstance(paths, dict):
        raise ValueError('Input is not a valid OpenAPI 3.x or Swagger 2.0 specification')
    if not isinstance(paths, dict) or not paths:
        raise ValueError('OpenAPI specification contains no "paths" definitions')

    info = doc.get('info') if isinstance(doc.get('info'), dict) else {}
    api_title = str(info.get('title') or '').strip()
    api_ver = str(info.get('version') or '').strip()

    # Extract server / base URL
    server_url = ''
    servers = doc.get('servers')
    if isinstance(servers, list) and servers and isinstance(servers[0], dict):
        server_url = str(servers[0].get('url') or '').strip()
    elif doc.get('host'):
        bp = str(doc.get('basePath') or '').strip()
        server_url = f"{doc['host']}{bp}"

    # Extract security schemes (OpenAPI 3.x components.securitySchemes or Swagger 2.0 securityDefinitions)
    components = doc.get('components') if isinstance(doc.get('components'), dict) else {}
    sec_schemes = components.get('securitySchemes')
    if not isinstance(sec_schemes, dict):
        sec_schemes = doc.get('securityDefinitions') if isinstance(doc.get('securityDefinitions'), dict) else {}

    auth_labels: list[str] = []
    for sname, scfg in sec_schemes.items():
        if not isinstance(scfg, dict):
            auth_labels.append(str(sname))
            continue
        stype = str(scfg.get('type') or '').lower()
        scheme = str(scfg.get('scheme') or '').lower()
        bfmt = str(scfg.get('bearerFormat') or '').strip()
        if stype == 'http' and scheme == 'bearer':
            auth_labels.append(bfmt or 'Bearer')
        elif stype == 'oauth2':
            auth_labels.append('OAuth2')
        elif stype == 'apikey':
            auth_labels.append('API Key')
        elif stype == 'openidconnect':
            auth_labels.append('OIDC')
        else:
            auth_labels.append(str(sname))
    auth_labels = list(dict.fromkeys(auth_labels))

    # Extract schemas (OpenAPI 3.x components.schemas or Swagger 2.0 definitions)
    schemas_raw = components.get('schemas')
    if not isinstance(schemas_raw, dict):
        schemas_raw = doc.get('definitions') if isinstance(doc.get('definitions'), dict) else {}

    # Group operations by tag (or first path segment)
    groups: OrderedDict[str, dict] = OrderedDict()
    schema_ref_counts: dict[str, int] = {}

    for p_str, p_item in paths.items():
        if not isinstance(p_item, dict):
            continue
        path_key = str(p_str).strip()
        for method in _HTTP_METHODS:
            op = p_item.get(method)
            if not isinstance(op, dict):
                continue
            tags = op.get('tags')
            if isinstance(tags, list) and tags and str(tags[0]).strip():
                grp_name = str(tags[0]).strip()
            else:
                grp_name = _openapi_group_from_path(path_key)
            grp = groups.setdefault(grp_name, {'endpoints': [], 'schemas': []})
            ep_line = f'{method.upper():6} {_trunc(path_key, 26)}'
            if ep_line not in grp['endpoints']:
                grp['endpoints'].append(ep_line)
            refs: list[str] = []
            _collect_openapi_refs(op, refs)
            for sname in refs:
                if sname in schemas_raw:
                    if sname not in grp['schemas']:
                        grp['schemas'].append(sname)
                    schema_ref_counts[sname] = schema_ref_counts.get(sname, 0) + 1

    if not groups:
        raise ValueError('OpenAPI specification contains no HTTP operations under "paths"')

    # Cap tag groups cleanly if spec is huge
    shown_groups: OrderedDict[str, dict] = OrderedDict()
    if len(groups) <= _OPENAPI_MAX_GROUPS:
        shown_groups = groups
    else:
        ordered = sorted(groups.items(), key=lambda kv: (-len(kv[1]['endpoints']), kv[0]))
        top_items = ordered[: _OPENAPI_MAX_GROUPS - 1]
        rest_items = ordered[_OPENAPI_MAX_GROUPS - 1 :]
        for gname, gdata in top_items:
            shown_groups[gname] = gdata
        rem_eps = sum(len(g['endpoints']) for _, g in rest_items)
        rem_schemas: list[str] = []
        for _, g in rest_items:
            for sc in g['schemas']:
                if sc not in rem_schemas:
                    rem_schemas.append(sc)
        shown_groups[f'Other (+{len(rest_items)} tags)'] = {
            'endpoints': [f'{len(rest_items)} more resource groups', f'{rem_eps} endpoints total'],
            'schemas': rem_schemas,
        }

    # Select top referenced schemas (capped cleanly)
    referenced_by_shown: list[str] = []
    for gdata in shown_groups.values():
        for sc in gdata['schemas']:
            if sc not in referenced_by_shown:
                referenced_by_shown.append(sc)
    # Sort referenced schemas by frequency (descending), then original order
    schema_order = {k: i for i, k in enumerate(schemas_raw)}
    referenced_by_shown.sort(key=lambda s: (-schema_ref_counts.get(s, 0), schema_order.get(s, 9999)))
    shown_schemas = referenced_by_shown[:_OPENAPI_MAX_SCHEMAS]
    if not shown_schemas and schemas_raw:
        shown_schemas = list(schemas_raw.keys())[: min(4, _OPENAPI_MAX_SCHEMAS)]

    used_ids: set[str] = set()
    client_id = _sanitize_id('client', used_ids)
    gw_id = _sanitize_id('api_gateway', used_ids)
    elements: list[dict] = [
        {'t': 'node', 'preset': 'browser', 'id': client_id, 'text': 'Client'},
    ]

    auth_id: str | None = None
    if auth_labels:
        auth_id = _sanitize_id('api_auth', used_ids)
        auth_sub = _trunc(' / '.join(auth_labels[:2]), 22)
        elements.append({
            't': 'node',
            'preset': 'auth',
            'id': auth_id,
            'text': f'Auth\n({auth_sub})',
        })

    gw_text = 'API\nGateway'
    if api_ver:
        v_short = api_ver if api_ver.startswith('v') else f'v{api_ver}'
        gw_text = f'API GW\n{_trunc(v_short, 12)}'
    gw_el: dict = {'t': 'node', 'preset': 'apigateway', 'id': gw_id, 'text': gw_text}
    if server_url:
        short_srv = re.sub(r'^https?://', '', server_url).rstrip('/')
        gw_el['sub'] = _trunc(short_srv, 20)
    elements.append(gw_el)

    # Emit Tag/Resource service endpoint cards
    group_ids: dict[str, str] = {}
    for gname, gdata in shown_groups.items():
        gid = _sanitize_id(f'tag_{gname}', used_ids, prefix='tag')
        group_ids[gname] = gid
        eps = gdata['endpoints'][:_OPENAPI_MAX_ENDPOINTS_PER_GROUP]
        rem = len(gdata['endpoints']) - len(eps)
        if rem > 0:
            eps = eps + [f'+{rem} more endpoints']
        body_txt = '\n'.join(eps)
        card_w = max(
            210,
            round(max(_est_text_w(gname, 17), _est_text_w(body_txt, 14) * 1.24) + 42),
        )
        elements.append({
            't': 'card',
            'id': gid,
            'title': _trunc(gname, 26),
            'text': body_txt,
            'size': 14,
            'mono': True,
            'w': card_w,
            'color': 'l4',
            'fill': 'soft',
        })

    # Emit Data Schema entities
    schema_ids: dict[str, str] = {}
    for sname in shown_schemas:
        sid = _sanitize_id(f'schema_{sname}', used_ids, prefix='sch')
        schema_ids[sname] = sid
        scfg = schemas_raw.get(sname) if isinstance(schemas_raw.get(sname), dict) else {}
        props = scfg.get('properties') if isinstance(scfg.get('properties'), dict) else {}
        req_set = set(scfg.get('required')) if isinstance(scfg.get('required'), list) else set()
        field_lines: list[str] = []
        prop_items = list(props.items())
        for pname, pcfg in prop_items[:_OPENAPI_MAX_SCHEMA_FIELDS]:
            pt = _openapi_prop_type(pcfg)
            req_mark = '*' if pname in req_set else ''
            field_lines.append(_trunc(f'{pname}{req_mark}: {pt}', 30))
        if len(prop_items) > _OPENAPI_MAX_SCHEMA_FIELDS:
            field_lines.append(f'+{len(prop_items) - _OPENAPI_MAX_SCHEMA_FIELDS} more fields')
        if not field_lines:
            stype = str(scfg.get('type') or 'object')
            if isinstance(scfg.get('enum'), list):
                field_lines = [str(v) for v in scfg['enum'][:6]]
            else:
                field_lines = [f'({stype})']
        elements.append({
            't': 'entity',
            'id': sid,
            'name': _trunc(sname, 24),
            'fields': field_lines,
            'size': 14,
            'color': 'l3',
        })

    # Wire edges: Client -> API GW, Auth -> API GW, API GW -> Tag cards, Tag cards -> Schemas
    proto = 'HTTPS' if server_url.startswith('https://') else 'HTTP'
    elements.append({'t': 'arrow', 'from': client_id, 'to': gw_id, 'text': proto, 'size': 14})
    if auth_id:
        elements.append({
            't': 'arrow',
            'from': auth_id,
            'to': gw_id,
            'dashed': True,
            'text': 'auth',
            'size': 14,
        })

    for gname, gid in group_ids.items():
        elements.append({'t': 'arrow', 'from': gw_id, 'to': gid})
        linked = 0
        for sname in shown_groups[gname]['schemas']:
            if sname in schema_ids:
                elements.append({
                    't': 'arrow',
                    'from': gid,
                    'to': schema_ids[sname],
                    'dashed': True,
                    'color': 'muted',
                })
                linked += 1
                if linked >= 4:
                    break

    spec_out: dict = {
        'strategy': 'architecture',
        'colorMode': 'cloud',
        'layout': 'dag-lr',
        'layoutRankGap': 112,
        'layoutGap': 52,
        'elements': elements,
    }
    if title:
        spec_out['title'] = title
    elif name:
        spec_out['title'] = name
    elif api_title:
        spec_out['title'] = f'{api_title} ({api_ver})' if api_ver else api_title
    else:
        spec_out['title'] = 'OpenAPI Architecture'
    return spec_out


# ═══════════════════════════ 5. TERRAFORM IMPORTER ═══════════════════════════

# Container / zone resource types -> (provider, zone_kind)
_TF_VPC_TYPES: dict[str, tuple[str, str]] = {
    'aws_vpc': ('aws', 'aws-vpc'),
    'google_compute_network': ('gcp', 'gcp-vpc'),
    'azurerm_virtual_network': ('azure', 'azure-vnet'),
}

_TF_SUBNET_TYPES: dict[str, str] = {
    'aws_subnet': 'aws',
    'google_compute_subnetwork': 'gcp',
    'azurerm_subnet': 'azure',
}

# Glue/attachment/policy resources folded into transitive edges or zone hints
_TF_GLUE_TYPES = frozenset({
    'aws_security_group', 'aws_security_group_rule', 'aws_vpc_security_group_ingress_rule',
    'aws_vpc_security_group_egress_rule', 'aws_db_subnet_group', 'aws_elasticache_subnet_group',
    'aws_docdb_subnet_group', 'aws_neptune_subnet_group', 'aws_redshift_subnet_group',
    'aws_route_table', 'aws_route', 'aws_route_table_association', 'aws_main_route_table_association',
    'aws_vpc_endpoint_route_table_association', 'aws_vpc_endpoint_subnet_association',
    'aws_iam_role', 'aws_iam_policy', 'aws_iam_role_policy', 'aws_iam_role_policy_attachment',
    'aws_iam_instance_profile', 'aws_lb_listener', 'aws_lb_listener_rule', 'aws_lb_target_group',
    'aws_lb_target_group_attachment', 'aws_alb_listener', 'aws_alb_target_group',
    'aws_alb_target_group_attachment', 'aws_lambda_permission', 'aws_lambda_event_source_mapping',
    'aws_cloudwatch_event_target', 'aws_events_target', 'aws_cloudwatch_log_metric_filter',
    'aws_apigatewayv2_integration', 'aws_apigatewayv2_route', 'aws_apigatewayv2_stage',
    'aws_api_gateway_resource', 'aws_api_gateway_method', 'aws_api_gateway_integration',
    'aws_api_gateway_deployment', 'aws_api_gateway_stage', 'aws_sns_topic_subscription',
    'aws_s3_bucket_policy', 'aws_s3_bucket_versioning', 'aws_s3_bucket_public_access_block',
    'aws_s3_bucket_server_side_encryption_configuration', 'aws_s3_bucket_acl',
    'aws_cloudwatch_log_group', 'aws_ecs_task_definition',
    'google_compute_firewall', 'google_project_iam_member', 'google_project_iam_binding',
    'google_service_account', 'google_cloud_run_service_iam_member',
    'azurerm_network_security_group', 'azurerm_subnet_network_security_group_association',
    'azurerm_role_assignment',
})


def _tf_provider_for_type(rtype: str) -> str:
    if rtype.startswith('aws_'):
        return 'aws'
    if rtype.startswith('google_'):
        return 'gcp'
    if rtype.startswith('azurerm_'):
        return 'azure'
    return 'generic'


def _tf_map_preset(rtype: str, attrs: dict) -> str:
    """Map a Terraform resource type + attributes to a canonical `ve_components.PRESETS` key."""
    rt = rtype.lower()

    # Pre-check `aws_lb`/`aws_alb` with `gateway` load_balancer_type fallback
    if rt in ('aws_lb', 'aws_alb', 'aws_elb'):
        lbt = str(attrs.get('load_balancer_type') or '').lower()
        if lbt == 'network':
            return 'nlb'
        if lbt == 'gateway':
            return 'aws-network-firewall'
        return 'alb'
    if rt == 'aws_nlb':
        return 'nlb'
    if rt.startswith(('aws_api_gateway_', 'aws_apigatewayv2_')):
        return 'apigateway'
    if rt.startswith('aws_lambda_'):
        return 'lambda'
    if rt.startswith('aws_ecs_'):
        return 'ecs'
    if rt.startswith('aws_eks_'):
        return 'eks'
    if rt in ('aws_instance', 'aws_launch_template'):
        return 'ec2'
    if rt == 'aws_autoscaling_group':
        return 'aws-auto-scaling-group'
    if rt in ('aws_rds_cluster', 'aws_rds_cluster_instance'):
        return 'aurora'
    if rt in ('aws_db_instance',) or rt.startswith('aws_rds_'):
        eng = str(attrs.get('engine') or '').lower()
        if 'aurora' in eng:
            return 'aurora'
        return 'rds'
    if rt.startswith('aws_dynamodb_'):
        return 'dynamodb'
    if rt.startswith('aws_sqs_'):
        return 'sqs'
    if rt.startswith('aws_sns_'):
        return 'sns'
    if rt.startswith('aws_s3_'):
        return 's3'
    if rt.startswith('aws_cloudfront_'):
        return 'cloudfront'
    if rt.startswith('aws_elasticache_'):
        return 'elasticache'
    if rt.startswith('aws_route53_'):
        return 'route53'
    if rt.startswith('aws_waf'):
        return 'waf'
    if rt == 'aws_nat_gateway':
        return 'aws-nat-gateway'
    if rt == 'aws_internet_gateway':
        return 'aws-internet-gateway'
    if rt.startswith('aws_kinesis_firehose_'):
        return 'aws-firehose'
    if rt.startswith('aws_kinesis_'):
        return 'kinesis'
    if rt.startswith(('aws_cloudwatch_event_', 'aws_events_', 'aws_scheduler_')):
        return 'eventbridge'
    if rt.startswith('aws_cloudwatch_log_'):
        return 'aws-cloudwatch-logs'
    if rt in ('aws_cloudwatch_metric_alarm', 'aws_cloudwatch_composite_alarm'):
        return 'aws-cloudwatch-alarm'
    if rt.startswith('aws_cloudwatch_'):
        return 'cloudwatch'
    if rt.startswith('aws_secretsmanager_'):
        return 'secretsmanager'
    if rt.startswith('aws_kms_'):
        return 'kms'
    if rt.startswith('aws_cognito_'):
        return 'cognito'
    if rt.startswith('aws_iam_'):
        return 'iam'
    if rt.startswith(('aws_opensearch', 'aws_elasticsearch_')):
        return 'opensearch'
    if rt.startswith('aws_redshift'):
        return 'redshift'
    if rt.startswith('aws_ecr'):
        return 'aws-ecr'
    if rt == 'aws_vpc':
        return 'aws-vpc'
    if rt == 'aws_subnet':
        return 'switch'
    if rt.startswith('aws_'):
        ssot_hit = _VAR.lookup_tf_preset(rt, attrs)
        if ssot_hit:
            return ssot_hit

    # GCP mappings
    if rt.startswith('google_cloud_run_'):
        return 'cloudrun'
    if rt.startswith('google_cloudfunctions'):
        return 'cloudfunctions'
    if rt.startswith('google_sql_'):
        dbv = str(attrs.get('database_version') or '').lower()
        if 'postgres' in dbv:
            return 'postgres'
        if 'mysql' in dbv:
            return 'mysql'
        return 'sql'
    if rt.startswith('google_storage_'):
        return 'gcs'
    if rt.startswith('google_pubsub_'):
        return 'pubsub'
    if rt == 'google_container_cluster':
        return 'controlplane'
    if rt == 'google_container_node_pool':
        return 'nodegroup'
    if rt.startswith('google_container_'):
        return 'kubernetes'
    if rt in ('google_compute_forwarding_rule', 'google_compute_global_forwarding_rule',
              'google_compute_backend_service', 'google_compute_url_map'):
        return 'lb'
    if rt == 'google_compute_router_nat':
        return 'nat'
    if rt.startswith('google_compute_network'):
        return 'router'
    if rt.startswith('google_compute_subnetwork'):
        return 'switch'
    if rt.startswith('google_compute_'):
        return 'vm'
    if rt.startswith('google_bigquery_'):
        return 'bigquery'
    if rt.startswith('google_firestore_'):
        return 'firestore'
    if rt.startswith('google_redis_'):
        return 'redis'
    if rt.startswith('google_spanner_'):
        return 'gcp-spanner'
    if rt.startswith('google_bigtable_'):
        return 'gcp-bigtable'
    if rt.startswith('google_alloydb_'):
        return 'gcp-alloydb'
    if rt.startswith('google_filestore_'):
        return 'gcp-filestore'
    if rt.startswith('google_dataflow_'):
        return 'gcp-dataflow'
    if rt.startswith('google_dataproc_'):
        return 'gcp-dataproc'
    if rt.startswith('google_composer_'):
        return 'gcp-composer'
    if rt.startswith('google_vertex_ai_'):
        return 'gcp-vertexai'
    if rt.startswith('google_cloud_tasks_'):
        return 'gcp-cloudtasks'
    if rt.startswith('google_cloud_scheduler_'):
        return 'gcp-cloudscheduler'
    if rt.startswith('google_eventarc_'):
        return 'gcp-eventarc'
    if rt.startswith('google_workflows_'):
        return 'gcp-workflows'
    if rt.startswith('google_apigee_'):
        return 'gcp-apigee'
    if rt.startswith('google_compute_security_policy'):
        return 'gcp-cloudarmor'
    if rt.startswith('google_artifact_registry_'):
        return 'gcp-artifactregistry'
    if rt.startswith('google_cloudbuild_'):
        return 'gcp-cloudbuild'
    if rt.startswith('google_secret_manager_'):
        return 'gcp-secretmanager'
    if rt.startswith('google_kms_'):
        return 'gcp-kms'

    # Azure mappings
    if rt.startswith(('azurerm_lb', 'azurerm_application_gateway')):
        return 'lb'
    if rt.startswith('azurerm_api_management'):
        return 'apigateway'
    if rt.startswith(('azurerm_function_app', 'azurerm_linux_function_app', 'azurerm_windows_function_app')):
        return 'fn'
    if rt.startswith(('azurerm_app_service', 'azurerm_linux_web_app', 'azurerm_windows_web_app', 'azurerm_container_app')):
        return 'service'
    if rt.startswith('azurerm_kubernetes_'):
        return 'kubernetes'
    if rt.startswith(('azurerm_virtual_machine', 'azurerm_linux_virtual_machine', 'azurerm_windows_virtual_machine')):
        return 'vm'
    if rt.startswith('azurerm_postgresql_'):
        return 'postgres'
    if rt.startswith('azurerm_mysql_'):
        return 'mysql'
    if rt.startswith(('azurerm_mssql_', 'azurerm_sql_')):
        return 'sql'
    if rt.startswith('azurerm_cosmosdb_'):
        return 'mongodb'
    if rt.startswith('azurerm_storage_'):
        return 'bucket'
    if rt.startswith('azurerm_servicebus_'):
        return 'queue'
    if rt.startswith('azurerm_redis_'):
        return 'redis'
    if rt.startswith(('azurerm_cdn_', 'azurerm_frontdoor')):
        return 'cdn'
    if rt.startswith('azurerm_eventhub_'):
        return 'azure-eventhubs'
    if rt.startswith('azurerm_eventgrid_'):
        return 'azure-eventgrid'
    if rt.startswith('azurerm_logic_app_'):
        return 'azure-logicapps'
    if rt.startswith('azurerm_signalr_'):
        return 'azure-signalr'
    if rt.startswith('azurerm_key_vault'):
        return 'azure-keyvault'
    if rt.startswith('azurerm_firewall'):
        return 'azure-firewall'
    if rt.startswith('azurerm_bastion_'):
        return 'azure-bastion'
    if rt.startswith('azurerm_cognitive_'):
        return 'azure-openai'
    if rt.startswith('azurerm_synapse_'):
        return 'azure-synapse'
    if rt.startswith('azurerm_data_factory'):
        return 'azure-datafactory'
    if rt.startswith('azurerm_container_registry'):
        return 'azure-acr'
    if rt.startswith('azurerm_application_insights'):
        return 'azure-appinsights'
    if rt.startswith('azurerm_monitor_'):
        return 'azure-monitor'
    if rt == 'azurerm_virtual_network':
        return 'router'
    if rt == 'azurerm_subnet':
        return 'switch'

    # Generic fallback from tokens in resource type
    for tok, pre in (
        ('postgres', 'postgres'), ('mysql', 'mysql'), ('redis', 'redis'),
        ('kafka', 'kafka'), ('queue', 'queue'), ('topic', 'pubsub'),
        ('bucket', 'bucket'), ('storage', 'bucket'), ('lambda', 'lambda'),
        ('function', 'fn'), ('cluster', 'kubernetes'), ('database', 'sql'),
        ('db', 'sql'), ('gateway', 'gateway'), ('balancer', 'lb'), ('cdn', 'cdn'),
    ):
        if tok in rt:
            return pre
    return 'service'


def _strip_hcl_comments(text: str) -> str:
    """Strip HCL `# ...`, `// ...`, and `/* ... */` comments preserving strings and heredocs."""
    out: list[str] = []
    i, n = 0, len(text)
    in_dq = False
    while i < n:
        ch = text[i]
        if in_dq:
            out.append(ch)
            if ch == '\\' and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_dq = False
            i += 1
            continue

        # Heredoc `<<EOF` or `<<-EOF` (precompiled `.match(text, i)` avoids quadratic slicing)
        if ch == '<' and i + 1 < n and text[i + 1] == '<':
            span = _hcl_heredoc_span(text, i)
            if span is not None:
                end_i = span[2]
                out.append(text[i:end_i])
                i = end_i
                continue

        if ch == '"':
            in_dq = True
            out.append(ch)
            i += 1
        elif ch == '#':
            while i < n and text[i] != '\n':
                i += 1
        elif ch == '/' and i + 1 < n and text[i + 1] == '/':
            while i < n and text[i] != '\n':
                i += 1
        elif ch == '/' and i + 1 < n and text[i + 1] == '*':
            i += 2
            while i + 1 < n and not (text[i] == '*' and text[i + 1] == '/'):
                i += 1
            i += 2
            out.append(' ')
        else:
            out.append(ch)
            i += 1
    return ''.join(out)


def _hcl_mask_heredocs(body: str) -> str:
    """Replace HCL heredoc bodies with `""` so embedded lines never spoof scalar attributes."""
    if '<<' not in body:
        return body
    out: list[str] = []
    i, n = 0, len(body)
    in_dq = False
    while i < n:
        ch = body[i]
        if in_dq:
            out.append(ch)
            if ch == '\\' and i + 1 < n:
                out.append(body[i + 1])
                i += 2
                continue
            if ch == '"':
                in_dq = False
            i += 1
            continue
        if ch == '<' and i + 1 < n and body[i + 1] == '<':
            span = _hcl_heredoc_span(body, i)
            if span is not None:
                out.append('""')
                i = span[2]
                continue
        if ch == '"':
            in_dq = True
        out.append(ch)
        i += 1
    return ''.join(out)


def _hcl_extract_refs_from_text(body: str) -> set[str]:
    """Extract candidate Terraform addresses (`type.name`, `data.type.name`, `module.name`) from HCL body."""
    refs: set[str] = set()
    # Collect non-string code segments plus `${...}` interpolations inside strings and heredocs
    code_chunks: list[str] = []
    cur: list[str] = []
    i, n = 0, len(body)
    in_dq = False
    while i < n:
        ch = body[i]
        if in_dq:
            if ch == '\\' and i + 1 < n:
                i += 2
                continue
            if ch == '$' and i + 1 < n and body[i + 1] == '{':
                bal = _extract_balanced(body, i + 1, '{', '}', allow_heredoc=True)
                if bal is not None:
                    code_chunks.append(bal[0])
                    i = bal[1] + 1
                    continue
            if ch == '"':
                in_dq = False
            i += 1
            continue
        if ch == '<' and i + 1 < n and body[i + 1] == '<':
            span = _hcl_heredoc_span(body, i)
            if span is not None:
                if cur:
                    code_chunks.append(''.join(cur))
                    cur = []
                body_start, body_end, end_i = span
                j = body_start
                while j < body_end:
                    if body[j] == '$' and j + 1 < body_end:
                        if body[j + 1] == '$':
                            j += 2
                            continue
                        if body[j + 1] == '{':
                            bal = _extract_balanced(body, j + 1, '{', '}', allow_heredoc=True)
                            if bal is not None and bal[1] < body_end:
                                code_chunks.append(bal[0])
                                j = bal[1] + 1
                                continue
                    j += 1
                i = end_i
                continue
        if ch == '"':
            if cur:
                code_chunks.append(''.join(cur))
                cur = []
            in_dq = True
            i += 1
            continue
        cur.append(ch)
        i += 1
    if cur:
        code_chunks.append(''.join(cur))

    joined = ' '.join(code_chunks)
    for m in re.finditer(r'\b(data\.[A-Za-z_][A-Za-z0-9_-]*\.[A-Za-z_][A-Za-z0-9_-]*)\b', joined):
        refs.add(m.group(1))
    for m in re.finditer(r'\b(module\.[A-Za-z_][A-Za-z0-9_-]*)\b', joined):
        refs.add(m.group(1))
    for m in re.finditer(r'(?<![A-Za-z0-9_.-])([a-z][a-z0-9]*_[a-z0-9_]+)\.([A-Za-z_][A-Za-z0-9_-]*)\b', joined):
        refs.add(f'{m.group(1)}.{m.group(2)}')
    return refs


def _hcl_extract_attr_str(body: str, key: str) -> str:
    m = re.search(rf'(?m)^\s*{re.escape(key)}\s*=\s*"([^"\n]*)"', _hcl_mask_heredocs(body))
    return m.group(1).strip() if m else ''


def _hcl_extract_attr_bool(body: str, key: str) -> bool | None:
    m = re.search(rf'(?m)^\s*{re.escape(key)}\s*=\s*(true|false)\b', _hcl_mask_heredocs(body), re.I)
    if not m:
        return None
    return m.group(1).lower() == 'true'


def _hcl_extract_attr_refs(body: str, key: str) -> set[str]:
    """Extract Terraform resource addresses referenced on the RHS of `<key> = ...`."""
    masked = _hcl_mask_heredocs(body)
    out: set[str] = set()
    for m in re.finditer(rf'(?m)^\s*{re.escape(key)}\s*=\s*', masked):
        p = m.end()
        while p < len(masked) and masked[p] in ' \t':
            p += 1
        if p >= len(masked):
            continue
        if masked[p] == '[':
            bal = _extract_balanced(masked, p, '[', ']', allow_heredoc=True)
            rhs = bal[0] if bal else ''
        else:
            eol = masked.find('\n', p)
            rhs = masked[p:] if eol == -1 else masked[p:eol]
        out |= _hcl_extract_refs_from_text(rhs)
    return out


def _parse_terraform_hcl(text: str) -> tuple[OrderedDict[str, dict], list[tuple[str, str]]]:
    """Parse direct `.tf` HCL text into `(resources_by_addr, raw_dep_edges)`."""
    cleaned = _strip_hcl_comments(text)
    resources: OrderedDict[str, dict] = OrderedDict()

    # Match top-level `resource "type" "name" {`, `data "type" "name" {`, `module "name" {`
    hdr_re = re.compile(
        r'(?m)^\s*(?:(resource|data)\s+"([^"]+)"\s+"([^"]+)"|(module)\s+"([^"]+)")\s*\{'
    )
    pos = 0
    while True:
        m = hdr_re.search(cleaned, pos)
        if not m:
            break
        bal = _extract_balanced(cleaned, m.end() - 1, '{', '}', allow_heredoc=True)
        if bal is None:
            raise ValueError('Terraform HCL contains an unclosed block')
        body, close_i = bal
        pos = close_i + 1

        if m.group(4) == 'module':
            mname = m.group(5).strip()
            addr = f'module.{mname}'
            src = _hcl_extract_attr_str(body, 'source')
            attrs = {'source': src} if src else {}
            resources[addr] = {
                'addr': addr,
                'mode': 'module',
                'type': 'module',
                'name': mname,
                'attrs': attrs,
                'refs': _hcl_extract_refs_from_text(body),
                'vpc_refs': _hcl_extract_attr_refs(body, 'vpc_id'),
                'subnet_refs': _hcl_extract_attr_refs(body, 'subnet_id') | _hcl_extract_attr_refs(body, 'subnet_ids'),
            }
        else:
            mode = 'managed' if m.group(1) == 'resource' else 'data'
            rtype = m.group(2).strip()
            rname = m.group(3).strip()
            addr = f'data.{rtype}.{rname}' if mode == 'data' else f'{rtype}.{rname}'
            attrs: dict[str, Any] = {}
            for ak in ('name', 'bucket', 'cidr_block', 'ip_cidr_range', 'engine', 'runtime',
                       'instance_type', 'machine_type', 'load_balancer_type', 'database_version',
                       'availability_zone', 'function_name', 'metric_name', 'namespace'):
                v = _hcl_extract_attr_str(body, ak)
                if v:
                    attrs[ak] = v
            if rtype == 'aws_cloudwatch_log_metric_filter':
                mt_list: list[dict[str, str]] = []
                for mtm in re.finditer(r'(?m)^\s*metric_transformation\s*\{', body):
                    mt_bal = _extract_balanced(body, mtm.end() - 1, '{', '}', allow_heredoc=True)
                    if mt_bal is not None:
                        mt_n = _hcl_extract_attr_str(mt_bal[0], 'name')
                        mt_ns = _hcl_extract_attr_str(mt_bal[0], 'namespace')
                        if mt_n:
                            mt_list.append({'name': mt_n, 'namespace': mt_ns or ''})
                if mt_list:
                    attrs['metric_transformation'] = mt_list
            pub_b = _hcl_extract_attr_bool(body, 'map_public_ip_on_launch')
            if pub_b is not None:
                attrs['map_public_ip_on_launch'] = pub_b
            vpc_refs = (
                _hcl_extract_attr_refs(body, 'vpc_id')
                | _hcl_extract_attr_refs(body, 'network')
                | _hcl_extract_attr_refs(body, 'virtual_network_name')
            )
            subnet_refs = (
                _hcl_extract_attr_refs(body, 'subnet_id')
                | _hcl_extract_attr_refs(body, 'subnet_ids')
                | _hcl_extract_attr_refs(body, 'subnets')
                | _hcl_extract_attr_refs(body, 'subnetwork')
                | _hcl_extract_attr_refs(body, 'db_subnet_group_name')
            )
            resources[addr] = {
                'addr': addr,
                'mode': mode,
                'type': rtype,
                'name': rname,
                'attrs': attrs,
                'refs': _hcl_extract_refs_from_text(body),
                'vpc_refs': vpc_refs,
                'subnet_refs': subnet_refs,
            }

    edges: list[tuple[str, str]] = []
    known = set(resources.keys())
    for addr, rinfo in resources.items():
        for ref in sorted(rinfo['refs']):
            if ref in known and ref != addr:
                edges.append((addr, ref))
    return resources, edges


def _tf_normalize_addr(addr: str) -> str:
    """Strip Terraform `count`/`for_each` `[...]` index suffixes from every dot-separated segment."""
    s = str(addr or '').strip()
    if not s:
        return ''
    return _TF_SEG_INDEX_RE.sub('', s)


def _tf_collect_expr_refs(expr: Any, out: set[str], *, _depth: int = 0) -> None:
    """Recursively collect `references` strings from Terraform JSON `configuration..expressions`."""
    if _depth > MAX_YAML_DEPTH:
        raise ValueError(f'Terraform expression nesting depth exceeds maximum of {MAX_YAML_DEPTH}')
    if isinstance(expr, dict):
        refs = expr.get('references')
        if isinstance(refs, list):
            for r in refs:
                if isinstance(r, str):
                    # Normalize e.g.:
                    #   `aws_db_instance.main.endpoint` -> `aws_db_instance.main`
                    #   `module.queue[0].aws_sqs_queue.ingest.url` -> `module.queue.aws_sqs_queue.ingest`
                    #   `module.net["prod"].vpc_id` -> `module.net`
                    parts = [p for p in _tf_normalize_addr(r).split('.') if p]
                    if not parts or parts[0] in ('var', 'local', 'each', 'count', 'path', 'terraform', 'self'):
                        continue
                    idx = 0
                    while idx + 1 < len(parts) and parts[idx] == 'module':
                        idx += 2
                    if idx > 0:
                        out.add('.'.join(parts[:idx]))
                    if idx + 2 < len(parts) and parts[idx] == 'data':
                        out.add('.'.join(parts[:idx + 3]))
                    elif idx + 1 < len(parts) and ('_' in parts[idx] or idx == 0):
                        out.add('.'.join(parts[:idx + 2]))
        for v in expr.values():
            _tf_collect_expr_refs(v, out, _depth=_depth + 1)
    elif isinstance(expr, list):
        for item in expr:
            _tf_collect_expr_refs(item, out, _depth=_depth + 1)


def _parse_terraform_json(doc: dict) -> tuple[OrderedDict[str, dict], list[tuple[str, str]]]:
    """Parse `terraform show -json` / plan JSON into `(resources_by_addr, raw_dep_edges)`."""
    resources: OrderedDict[str, dict] = OrderedDict()
    val_to_addr: dict[str, str] = {}

    def _record_val_ids(attrs: dict, target_addr: str, rtype: str) -> None:
        for id_k in ('id', 'arn', 'endpoint', 'url', 'self_link'):
            v = attrs.get(id_k)
            if isinstance(v, str) and len(v) >= 4:
                val_to_addr[v] = target_addr
        if rtype in ('aws_db_subnet_group', 'azurerm_virtual_network') and isinstance(attrs.get('name'), str):
            val_to_addr[attrs['name']] = target_addr

    def _walk_values_module(mod: Any, mod_prefix: str = '', *, _depth: int = 0) -> None:
        if _depth > MAX_YAML_DEPTH:
            raise ValueError(f'Terraform module nesting depth exceeds maximum of {MAX_YAML_DEPTH}')
        if not isinstance(mod, dict):
            return
        norm_mod_prefix = _tf_normalize_addr(mod_prefix)
        for r in mod.get('resources') or []:
            if not isinstance(r, dict):
                continue
            rtype = str(r.get('type') or '').strip()
            rname = str(r.get('name') or '').strip()
            mode = str(r.get('mode') or 'managed').strip()
            addr = str(r.get('address') or '').strip()
            if not addr and rtype and rname:
                base = f'data.{rtype}.{rname}' if mode == 'data' else f'{rtype}.{rname}'
                addr = f'{norm_mod_prefix}.{base}' if norm_mod_prefix else base
            if not addr or not rtype:
                continue
            # Strip count/for_each `[...]` suffixes from EVERY dot-separated segment
            clean_addr = _tf_normalize_addr(addr)
            vals = r.get('values') if isinstance(r.get('values'), dict) else {}
            deps = set()
            for d in r.get('depends_on') or []:
                if isinstance(d, str):
                    norm_d = _tf_normalize_addr(d)
                    if norm_d:
                        deps.add(norm_d)
            _record_val_ids(vals, clean_addr, rtype)
            existing = resources.get(clean_addr)
            if existing is not None:
                existing['refs'].update(deps)
                if isinstance(vals, dict) and isinstance(existing.get('attrs'), dict):
                    for vk, vv in vals.items():
                        if vk not in existing['attrs'] or existing['attrs'][vk] in (None, ''):
                            existing['attrs'][vk] = vv
            else:
                resources[clean_addr] = {
                    'addr': clean_addr,
                    'mode': mode,
                    'type': rtype,
                    'name': rname or clean_addr.rsplit('.', 1)[-1],
                    'attrs': dict(vals),
                    'refs': deps,
                    'vpc_refs': set(),
                    'subnet_refs': set(),
                    'module': norm_mod_prefix,
                }
        for child in mod.get('child_modules') or []:
            if isinstance(child, dict):
                caddr = _tf_normalize_addr(str(child.get('address') or '').strip())
                _walk_values_module(child, caddr, _depth=_depth + 1)

    # Support `values`, `planned_values`, and `prior_state.values`
    for root_k in ('values', 'planned_values'):
        sec = doc.get(root_k)
        if isinstance(sec, dict) and isinstance(sec.get('root_module'), dict):
            _walk_values_module(sec['root_module'])
            if resources:
                break
    if not resources and isinstance(doc.get('prior_state'), dict):
        ps_vals = doc['prior_state'].get('values')
        if isinstance(ps_vals, dict) and isinstance(ps_vals.get('root_module'), dict):
            _walk_values_module(ps_vals['root_module'])

    # Walk `configuration` block to harvest expression references and `depends_on`
    def _walk_config_module(cmod: Any, mod_prefix: str = '', *, _depth: int = 0) -> None:
        if _depth > MAX_YAML_DEPTH:
            raise ValueError(f'Terraform module nesting depth exceeds maximum of {MAX_YAML_DEPTH}')
        if not isinstance(cmod, dict):
            return
        norm_mod_prefix = _tf_normalize_addr(mod_prefix)
        for r in cmod.get('resources') or []:
            if not isinstance(r, dict):
                continue
            raw_addr = _tf_normalize_addr(str(r.get('address') or '').strip())
            rtype = str(r.get('type') or '').strip()
            rname = str(r.get('name') or '').strip()
            mode = str(r.get('mode') or 'managed').strip()
            if not raw_addr and rtype and rname:
                raw_addr = f'data.{rtype}.{rname}' if mode == 'data' else f'{rtype}.{rname}'
            full_addr = _tf_normalize_addr(
                f'{norm_mod_prefix}.{raw_addr}'
                if (norm_mod_prefix and raw_addr and not raw_addr.startswith(f'{norm_mod_prefix}.') and raw_addr != norm_mod_prefix)
                else raw_addr
            )
            if not full_addr:
                continue
            if full_addr not in resources and rtype:
                resources[full_addr] = {
                    'addr': full_addr,
                    'mode': mode,
                    'type': rtype,
                    'name': rname or raw_addr.rsplit('.', 1)[-1],
                    'attrs': {},
                    'refs': set(),
                    'vpc_refs': set(),
                    'subnet_refs': set(),
                    'module': norm_mod_prefix,
                }
            target = resources.get(full_addr)
            if target is None:
                continue

            def _qualify(ref_s: str) -> str:
                ref_norm = _tf_normalize_addr(ref_s)
                if norm_mod_prefix and not ref_norm.startswith('module.'):
                    cand = f'{norm_mod_prefix}.{ref_norm}'
                    if cand in resources:
                        return cand
                return ref_norm

            for d in r.get('depends_on') or []:
                if isinstance(d, str):
                    target['refs'].add(_qualify(d))
            exprs = r.get('expressions') if isinstance(r.get('expressions'), dict) else {}
            all_refs: set[str] = set()
            _tf_collect_expr_refs(exprs, all_refs)
            for rf in all_refs:
                target['refs'].add(_qualify(rf))
            for vk in ('vpc_id', 'network', 'virtual_network_name'):
                if vk in exprs:
                    vrefs: set[str] = set()
                    _tf_collect_expr_refs(exprs[vk], vrefs)
                    target['vpc_refs'].update(_qualify(x) for x in vrefs)
            for sk in ('subnet_id', 'subnet_ids', 'subnets', 'subnetwork', 'vpc_config', 'network_configuration', 'db_subnet_group_name'):
                if sk in exprs:
                    srefs: set[str] = set()
                    _tf_collect_expr_refs(exprs[sk], srefs)
                    target['subnet_refs'].update(_qualify(x) for x in srefs)
        mcalls = cmod.get('module_calls') if isinstance(cmod.get('module_calls'), dict) else {}
        for mname, mobj in mcalls.items():
            if isinstance(mobj, dict) and isinstance(mobj.get('module'), dict):
                next_pref = _tf_normalize_addr(f'{norm_mod_prefix}.module.{mname}' if norm_mod_prefix else f'module.{mname}')
                _walk_config_module(mobj['module'], next_pref, _depth=_depth + 1)

    cfg = doc.get('configuration')
    if isinstance(cfg, dict) and isinstance(cfg.get('root_module'), dict):
        _walk_config_module(cfg['root_module'])

    # Fallback: match concrete `values.id` / `values.arn` / `values.endpoint` / `values.name` across resources
    for addr, rinfo in resources.items():
        attrs = rinfo['attrs']
        if isinstance(attrs, dict):
            _record_val_ids(attrs, addr, rinfo['type'])

    def _scan_vals_for_ids(obj: Any, self_addr: str, found: set[str], parent_key: str = '', *, _depth: int = 0) -> None:
        if _depth > MAX_YAML_DEPTH:
            raise ValueError(f'Terraform values nesting depth exceeds maximum of {MAX_YAML_DEPTH}')
        if isinstance(obj, str):
            hit = val_to_addr.get(obj)
            if hit and hit != self_addr:
                found.add(hit)
                if parent_key in ('vpc_id', 'network', 'virtual_network_name'):
                    resources[self_addr]['vpc_refs'].add(hit)
                elif parent_key in ('subnet_id', 'subnet_ids', 'subnets', 'subnetwork', 'db_subnet_group_name'):
                    resources[self_addr]['subnet_refs'].add(hit)
        elif isinstance(obj, dict):
            for k, v in obj.items():
                _scan_vals_for_ids(v, self_addr, found, str(k), _depth=_depth + 1)
        elif isinstance(obj, list):
            for item in obj:
                _scan_vals_for_ids(item, self_addr, found, parent_key, _depth=_depth + 1)

    for addr, rinfo in resources.items():
        if isinstance(rinfo['attrs'], dict):
            vfound: set[str] = set()
            _scan_vals_for_ids(rinfo['attrs'], addr, vfound)
            rinfo['refs'].update(vfound)

    edges: list[tuple[str, str]] = []
    known = set(resources.keys())
    for addr, rinfo in resources.items():
        for ref in sorted(rinfo['refs']):
            if ref in known and ref != addr:
                edges.append((addr, ref))
    return resources, edges


def _tf_friendly_label(rinfo: dict) -> str:
    rtype = rinfo['type']
    rname = rinfo['name']
    if rtype == 'module':
        return _trunc(f'module: {rname}', 24)
    # Strip cloud prefix for concise readable title, e.g. `aws_lambda_function` + `api` -> `api (Lambda)`
    short_type_names = {
        'aws_lb': 'ALB', 'aws_alb': 'ALB', 'aws_nlb': 'NLB', 'aws_elb': 'ELB',
        'aws_lambda_function': 'Lambda', 'aws_db_instance': 'RDS', 'aws_rds_cluster': 'Aurora',
        'aws_dynamodb_table': 'DynamoDB', 'aws_sqs_queue': 'SQS', 'aws_sns_topic': 'SNS',
        'aws_s3_bucket': 'S3', 'aws_cloudfront_distribution': 'CloudFront',
        'aws_elasticache_cluster': 'ElastiCache', 'aws_elasticache_replication_group': 'ElastiCache',
        'aws_ecs_service': 'ECS', 'aws_ecs_cluster': 'ECS Cluster', 'aws_eks_cluster': 'EKS',
        'aws_instance': 'EC2', 'aws_apigatewayv2_api': 'API GW', 'aws_api_gateway_rest_api': 'API GW',
        'aws_nat_gateway': 'NAT GW', 'aws_internet_gateway': 'IGW', 'aws_route53_zone': 'Route 53',
        'google_cloud_run_service': 'Cloud Run', 'google_cloud_run_v2_service': 'Cloud Run',
        'google_sql_database_instance': 'Cloud SQL', 'google_storage_bucket': 'GCS',
        'google_pubsub_topic': 'Pub/Sub', 'google_pubsub_subscription': 'Pub/Sub Sub',
        'google_container_cluster': 'GKE', 'google_compute_instance': 'GCE VM',
        'azurerm_kubernetes_cluster': 'AKS', 'azurerm_storage_account': 'Blob Storage',
        'azurerm_postgresql_flexible_server': 'Azure PG', 'azurerm_linux_function_app': 'Azure Fn',
        'azurerm_function_app': 'Azure Fn',
    }
    kind_lbl = short_type_names.get(rtype)
    if not kind_lbl:
        parts = rtype.split('_')[1:] if '_' in rtype else [rtype]
        kind_lbl = ' '.join(p.title() for p in parts[-2:])
    if kind_lbl.lower() in rname.lower():
        return _trunc(rname, 24)
    return _trunc(f'{rname}\n({kind_lbl})', 28)


def _extract_tf_aws_region(text: str, doc: dict | None = None) -> str:
    """Extract declared AWS `region` from `provider \"aws\" { region = \"...\" }` in HCL or JSON."""
    if isinstance(doc, dict):
        prov_cfg = (doc.get('configuration') or {}).get('provider_config')
        if isinstance(prov_cfg, dict):
            for pkey, aws_p in prov_cfg.items():
                if (pkey == 'aws' or str(pkey).startswith('aws:')) and isinstance(aws_p, dict):
                    reg_expr = (aws_p.get('expressions') or {}).get('region')
                    if isinstance(reg_expr, dict):
                        cv = reg_expr.get('constant_value')
                        if isinstance(cv, str) and re.match(r'^[a-z]{2}-[a-z]+-\d+$', cv.strip()):
                            return cv.strip()
        return ''
    cleaned = _strip_hcl_comments(text)
    for m in re.finditer(r'(?m)^\s*provider\s+"aws"\s*\{', cleaned):
        bal = _extract_balanced(cleaned, m.end() - 1, '{', '}', allow_heredoc=True)
        if bal is not None:
            reg = _hcl_extract_attr_str(bal[0], 'region')
            if reg and re.match(r'^[a-z]{2}-[a-z]+-\d+$', reg.strip()):
                return reg.strip()
    return ''


def _is_non_vpc_aws_resource(rtype: str, pinfo: dict) -> bool:
    """Return True if an AWS resource is global or regional-only and must not sit inside a VPC/Subnet."""
    ap = _VAR.lookup_tf_preset(rtype, pinfo.get('attrs'))
    if not ap:
        return False
    rule = _VAR.AWS_SERVICE_RULES.get(ap)
    if not rule:
        return False
    if rule['scope'] == 'global':
        return True
    if rule['scope'] == 'regional':
        # Lambda / Glue / CodeBuild / SageMaker / Batch may explicitly attach to subnets via vpc_config
        if pinfo.get('subnet_refs') and 'aws-subnet-private' in rule['allowed_parents']:
            return False
        return True
    return False


def import_terraform(text: str, *, name: str | None = None, title: str | None = None) -> dict:
    """Convert `terraform show -json` OR `.tf` HCL into a Cloud Architecture spec."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('Terraform input is empty')
    _check_input_size(text, 'Terraform input')
    raw = _strip_code_fence(text).strip()

    tf_doc: dict | None = None
    if raw.startswith('{'):
        try:
            tf_doc = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f'Terraform JSON is malformed: {exc}') from exc
        except RecursionError as exc:
            raise ValueError(f'Terraform JSON nesting depth exceeds maximum of {MAX_YAML_DEPTH}') from exc
        _check_nesting_depth(tf_doc, MAX_YAML_DEPTH, 'Terraform')
        if not isinstance(tf_doc, dict):
            raise ValueError('Terraform JSON root must be an object')
        resources, raw_edges = _parse_terraform_json(tf_doc)
    else:
        resources, raw_edges = _parse_terraform_hcl(raw)

    if not resources:
        raise ValueError('Terraform input contains no resource, data, or module definitions')

    aws_provider_region = _extract_tf_aws_region(raw, tf_doc)

    # Identify VPCs, Subnets, glue resources, and primary renderable resources
    vpc_addrs = {a for a, r in resources.items() if r['type'] in _TF_VPC_TYPES}
    subnet_addrs = {a for a, r in resources.items() if r['type'] in _TF_SUBNET_TYPES}
    primary_addrs = {
        a for a, r in resources.items()
        if a not in vpc_addrs and a not in subnet_addrs and r['type'] not in _TF_GLUE_TYPES
    }

    # Promote referenced `aws_iam_role` and `aws_cloudwatch_log_group` when referenced by primary workloads
    # (or metric filters -> alarms) and total node count remains readable (<= 18)
    if len(primary_addrs) <= 18:
        metric_filter_addrs = {
            a for a, r in resources.items() if r['type'] == 'aws_cloudwatch_log_metric_filter'
        }
        for cand_a, cand_r in resources.items():
            if cand_r['type'] not in ('aws_iam_role', 'aws_cloudwatch_log_group'):
                continue
            referenced_by_primary = any(cand_a in resources[pa]['refs'] for pa in primary_addrs)
            references_primary = bool(cand_r['refs'] & primary_addrs)
            via_metric_filter = cand_r['type'] == 'aws_cloudwatch_log_group' and any(
                cand_a in resources[mfa]['refs'] for mfa in metric_filter_addrs
            )
            if referenced_by_primary or references_primary or via_metric_filter:
                primary_addrs.add(cand_a)

    # If input only contains glue/VPC/subnet resources, render them as nodes so diagram isn't empty
    if not primary_addrs:
        primary_addrs = set(resources.keys())
        vpc_addrs = set()
        subnet_addrs = set()

    # Resolve subnet -> parent VPC
    subnet_to_vpc: dict[str, str] = {}
    for sa in subnet_addrs:
        sinfo = resources[sa]
        v_hits = [v for v in sinfo['vpc_refs'] if v in vpc_addrs]
        if not v_hits:
            v_hits = [v for v in sinfo['refs'] if v in vpc_addrs]
        if v_hits:
            subnet_to_vpc[sa] = v_hits[0]
        elif len(vpc_addrs) == 1:
            only_vpc = next(iter(vpc_addrs))
            if _tf_provider_for_type(sinfo['type']) == _tf_provider_for_type(resources[only_vpc]['type']):
                subnet_to_vpc[sa] = only_vpc

    # Expand glue subnet groups -> referenced subnets
    sg_subnets: dict[str, set[str]] = {}
    for a, r in resources.items():
        if r['type'] in (
            'aws_db_subnet_group', 'aws_elasticache_subnet_group',
            'aws_docdb_subnet_group', 'aws_neptune_subnet_group', 'aws_redshift_subnet_group',
        ):
            s_hits = (r['subnet_refs'] | r['refs']) & subnet_addrs
            if s_hits:
                sg_subnets[a] = s_hits

    # Resolve primary resource -> subnet(s) and VPC(s), keeping global/regional-only AWS services outside VPC!
    res_to_subnet: dict[str, str] = {}
    res_to_vpc: dict[str, str] = {}
    for pa in primary_addrs:
        pinfo = resources[pa]
        if _is_non_vpc_aws_resource(pinfo['type'], pinfo):
            continue
        sub_hits = (pinfo['subnet_refs'] | (pinfo['refs'] & subnet_addrs)) & subnet_addrs
        for g_ref in (pinfo['subnet_refs'] | pinfo['refs']):
            if g_ref in sg_subnets:
                sub_hits |= sg_subnets[g_ref]
        vpc_hits = (pinfo['vpc_refs'] | (pinfo['refs'] & vpc_addrs)) & vpc_addrs
        for sh in sub_hits:
            if sh in subnet_to_vpc:
                vpc_hits.add(subnet_to_vpc[sh])

        if len(sub_hits) == 1:
            res_to_subnet[pa] = next(iter(sub_hits))
        elif len(sub_hits) > 1:
            if vpc_hits:
                res_to_vpc[pa] = sorted(vpc_hits)[0]
            else:
                res_to_subnet[pa] = sorted(sub_hits)[0]
        if vpc_hits and pa not in res_to_vpc:
            res_to_vpc[pa] = sorted(vpc_hits)[0]

    # Fold glue resources into transitive primary->primary edges
    glue_addrs = {a for a in resources if a not in primary_addrs and a not in vpc_addrs and a not in subnet_addrs}
    folded_edges: list[tuple[str, str, str]] = []  # (src_addr, dst_addr, label)

    for ga in glue_addrs:
        ginfo = resources[ga]
        gt = ginfo['type']
        g_prim_refs = [ref for ref in sorted(ginfo['refs']) if ref in primary_addrs]
        referencing_prim = [pa for pa in primary_addrs if ga in resources[pa]['refs']]

        if gt == 'aws_lambda_event_source_mapping':
            lambdas = [x for x in g_prim_refs if resources[x]['type'].startswith('aws_lambda_')]
            sources = [x for x in g_prim_refs if x not in lambdas]
            for s in sources:
                for l in lambdas:
                    folded_edges.append((s, l, 'trigger'))
        elif gt == 'aws_sns_topic_subscription':
            topics = [x for x in g_prim_refs if resources[x]['type'] == 'aws_sns_topic']
            targets = [x for x in g_prim_refs if x not in topics]
            for t in topics:
                for dst in targets:
                    folded_edges.append((t, dst, 'notify'))
        elif gt in ('aws_cloudwatch_event_target', 'aws_events_target'):
            rules = [x for x in g_prim_refs if resources[x]['type'] in ('aws_cloudwatch_event_rule', 'aws_cloudwatch_event_bus')]
            targets = [x for x in g_prim_refs if x not in rules]
            for r_a in rules:
                for dst in targets:
                    folded_edges.append((r_a, dst, 'event'))
        elif gt == 'aws_cloudwatch_log_metric_filter':
            logs_list = [x for x in g_prim_refs if resources[x]['type'] == 'aws_cloudwatch_log_group']
            mf_keys: set[tuple[str, str]] = set()
            mt = ginfo['attrs'].get('metric_transformation')
            mt_items = mt if isinstance(mt, list) else ([mt] if isinstance(mt, dict) else [])
            for mti in mt_items:
                if isinstance(mti, dict):
                    mn = str(mti.get('name') or '').strip().lower()
                    ns = str(mti.get('namespace') or '').strip().lower()
                    if mn:
                        mf_keys.add((mn, ns))
            alarms = [
                pa for pa in primary_addrs
                if resources[pa]['type'] in ('aws_cloudwatch_metric_alarm', 'aws_cloudwatch_composite_alarm')
                and (
                    ga in resources[pa]['refs']
                    or bool(set(logs_list) & resources[pa]['refs'])
                    or any(
                        str(resources[pa]['attrs'].get('metric_name') or '').strip().lower() == mn
                        and (not ns or not resources[pa]['attrs'].get('namespace')
                             or str(resources[pa]['attrs'].get('namespace') or '').strip().lower() == ns)
                        for mn, ns in mf_keys
                    )
                )
            ]
            # Fallback only when unambiguously 1 log group and 1 alarm exist
            if not alarms and len(logs_list) == 1:
                all_alarms = [
                    pa for pa in primary_addrs
                    if resources[pa]['type'] in ('aws_cloudwatch_metric_alarm', 'aws_cloudwatch_composite_alarm')
                ]
                if len(all_alarms) == 1:
                    alarms = all_alarms
            for lg in logs_list:
                for al in alarms:
                    folded_edges.append((lg, al, 'metric filter'))
        elif gt in ('aws_apigatewayv2_integration', 'aws_api_gateway_integration'):
            gws = [x for x in g_prim_refs if resources[x]['type'].startswith(('aws_api_gateway_', 'aws_apigatewayv2_'))]
            targets = [x for x in g_prim_refs if x not in gws]
            for gw in gws:
                for dst in targets:
                    folded_edges.append((gw, dst, 'invoke'))
        elif gt in ('aws_lb_listener', 'aws_alb_listener'):
            lbs = [x for x in g_prim_refs if resources[x]['type'] in ('aws_lb', 'aws_alb', 'aws_nlb', 'aws_elb')]
            tgs = [ref for ref in ginfo['refs'] if ref in glue_addrs and 'target_group' in resources[ref]['type']]
            tg_targets: list[str] = []
            for tg in tgs:
                for pa in primary_addrs:
                    if tg in resources[pa]['refs'] and pa not in lbs:
                        tg_targets.append(pa)
                for ga2 in glue_addrs:
                    if 'target_group_attachment' in resources[ga2]['type'] and tg in resources[ga2]['refs']:
                        for ref2 in resources[ga2]['refs']:
                            if ref2 in primary_addrs and ref2 not in lbs:
                                tg_targets.append(ref2)
            for lb in lbs:
                for dst in tg_targets:
                    folded_edges.append((lb, dst, 'route'))
        elif gt == 'aws_ecs_task_definition':
            for src in referencing_prim:
                for dst in g_prim_refs:
                    if src != dst:
                        folded_edges.append((src, dst, ''))

    # Assign clean Excalidraw IDs
    used_ids: set[str] = set()
    addr_to_id: dict[str, str] = {}
    for addr in resources:
        if addr in primary_addrs:
            addr_to_id[addr] = _sanitize_id(addr, used_ids, prefix='tf')

    # Emit primary resource nodes
    node_elements: list[dict] = []
    for addr in resources:
        if addr not in primary_addrs:
            continue
        rinfo = resources[addr]
        nid = addr_to_id[addr]
        preset = _tf_map_preset(rinfo['type'], rinfo['attrs'])
        label = _tf_friendly_label(rinfo)
        node_el: dict = {
            't': 'node',
            'preset': preset,
            'id': nid,
            'text': label,
        }
        if rinfo['mode'] == 'data':
            node_el['dashed'] = True
        attrs = rinfo['attrs']
        tag_txt = (
            attrs.get('runtime')
            or attrs.get('instance_type')
            or attrs.get('machine_type')
            or attrs.get('engine')
        )
        if isinstance(tag_txt, str) and tag_txt.strip() and preset in VC.PRESETS:
            fam = VC.PRESETS[preset][0]
            pos = 'tl' if fam in _BELOW_LABEL_FAMILIES else 'br'
            node_el['tags'] = [{'text': _trunc(tag_txt.strip(), 16), 'pos': pos}]
        node_elements.append(node_el)

    # Build Subnet -> optional AZ -> VPC -> optional AWS Region zones (only non-empty zones!)
    subnet_members: OrderedDict[str, list[str]] = OrderedDict()
    for pa, sa in res_to_subnet.items():
        subnet_members.setdefault(sa, []).append(addr_to_id[pa])

    zone_elements: list[dict] = []
    subnet_frame_ids: dict[str, str] = {}
    subnet_az: dict[str, str] = {}
    vpc_contains: OrderedDict[str, list[str]] = OrderedDict()

    for sa, mems in subnet_members.items():
        if not mems:
            continue
        sinfo = resources[sa]
        s_prov = _tf_provider_for_type(sinfo['type'])
        fid = _sanitize_id(f'zone_{sa}', used_ids, prefix='sub')
        subnet_frame_ids[sa] = fid
        is_pub = bool(sinfo['attrs'].get('map_public_ip_on_launch')) or ('public' in sinfo['name'].lower())
        is_iso = (not is_pub) and ('isolated' in sinfo['name'].lower())
        if s_prov == 'aws':
            zstyle = 'aws-subnet-public' if is_pub else ('aws-subnet-isolated' if is_iso else 'aws-subnet-private')
        else:
            zstyle = 'subnet-public' if is_pub else 'subnet-private'
        cidr = str(sinfo['attrs'].get('cidr_block') or sinfo['attrs'].get('ip_cidr_range') or '').strip()
        az_val = str(sinfo['attrs'].get('availability_zone') or '').strip()
        if s_prov == 'aws' and az_val and re.match(r'^[a-z]{2}-[a-z]+-\d+[a-z]$', az_val):
            subnet_az[sa] = az_val
        f_el: dict = {
            't': 'frame',
            'id': fid,
            'zone': zstyle,
            'title': _trunc(f"Subnet: {sinfo['name']}", 28),
            'contains': list(mems),
        }
        if cidr:
            f_el['sub'] = cidr
        zone_elements.append(f_el)

    # Group AWS subnets into `aws-az` frames when >= 2 distinct AZs exist in the same VPC
    distinct_azs = sorted(set(subnet_az.values()))
    az_frame_els: list[dict] = []
    if len(distinct_azs) >= 2:
        az_groups: OrderedDict[tuple[str | None, str], list[str]] = OrderedDict()
        for sa, fid in subnet_frame_ids.items():
            parent_vpc = subnet_to_vpc.get(sa)
            az_v = subnet_az.get(sa)
            if az_v:
                az_groups.setdefault((parent_vpc, az_v), []).append(fid)
            elif parent_vpc:
                vpc_contains.setdefault(parent_vpc, []).append(fid)
        for (parent_vpc, az_v), fids in az_groups.items():
            az_id = _sanitize_id(f'az_{az_v}', used_ids, prefix='az')
            az_frame_els.append({
                't': 'cloudzone',
                'id': az_id,
                'zone': 'aws-az',
                'title': f'AZ: {az_v}',
                'contains': fids,
            })
            if parent_vpc:
                vpc_contains.setdefault(parent_vpc, []).append(az_id)
    else:
        for sa, fid in subnet_frame_ids.items():
            parent_vpc = subnet_to_vpc.get(sa)
            if parent_vpc:
                vpc_contains.setdefault(parent_vpc, []).append(fid)

    # Add direct VPC members (not already inside a subnet frame of that VPC)
    for pa, va in res_to_vpc.items():
        sa = res_to_subnet.get(pa)
        if sa and subnet_to_vpc.get(sa) == va and sa in subnet_frame_ids:
            continue
        vpc_contains.setdefault(va, []).append(addr_to_id[pa])

    # Prepend VPC `cloudzone` frames (outer before inner)
    vpc_zone_els: list[dict] = []
    aws_vpc_ids: list[str] = []
    for va, kids in vpc_contains.items():
        if not kids:
            continue
        vinfo = resources[va]
        prov, zkey = _TF_VPC_TYPES[vinfo['type']]
        vid = _sanitize_id(f'zone_{va}', used_ids, prefix='vpc')
        cidr = str(vinfo['attrs'].get('cidr_block') or '').strip()
        z_el: dict = {
            't': 'cloudzone',
            'id': vid,
            'zone': zkey,
            'title': _trunc(f"VPC: {vinfo['name']}", 28),
            'contains': list(kids),
        }
        if cidr:
            z_el['sub'] = cidr
        vpc_zone_els.append(z_el)
        if prov == 'aws':
            aws_vpc_ids.append(vid)

    # Wrap in `aws-region` when `provider "aws" { region = "..." }` is declared, keeping global services outside!
    region_zone_els: list[dict] = []
    if aws_provider_region:
        contained_in_vpc: set[str] = set()
        for vz in vpc_zone_els:
            contained_in_vpc.update(vz['contains'])
        for az_el in az_frame_els:
            contained_in_vpc.update(az_el['contains'])
        for sf in zone_elements:
            contained_in_vpc.update(sf['contains'])

        reg_kids: list[str] = list(aws_vpc_ids)
        for pa in primary_addrs:
            pinfo = resources[pa]
            if _tf_provider_for_type(pinfo['type']) != 'aws':
                continue
            nid = addr_to_id[pa]
            if nid in contained_in_vpc:
                continue
            ap = _VAR.lookup_tf_preset(pinfo['type'], pinfo['attrs'])
            sc = _VAR.AWS_SERVICE_RULES.get(ap or '', {}).get('scope', 'regional')
            if sc != 'global':
                reg_kids.append(nid)
        if reg_kids:
            reg_id = _sanitize_id(f'region_{aws_provider_region}', used_ids, prefix='reg')
            region_zone_els.append({
                't': 'cloudzone',
                'id': reg_id,
                'zone': 'aws-region',
                'title': f'Region: {aws_provider_region}',
                'contains': reg_kids,
            })

    # If no VPC/Region zones were created, wrap single-cloud multi-resource stacks in a clean provider cloudzone
    if not region_zone_els and not vpc_zone_els and not zone_elements and len(node_elements) >= 2:
        provs = {_tf_provider_for_type(resources[a]['type']) for a in primary_addrs} - {'generic'}
        if len(provs) == 1:
            only_p = next(iter(provs))
            z_map = {'aws': 'aws-account', 'gcp': 'gcp-project', 'azure': 'azure-vnet'}
            t_map = {'aws': 'AWS Stack', 'gcp': 'GCP Project', 'azure': 'Azure Resource Group'}
            if only_p in z_map:
                vpc_zone_els.append({
                    't': 'cloudzone',
                    'id': _sanitize_id(f'zone_{only_p}', used_ids, prefix='cloud'),
                    'zone': z_map[only_p],
                    'title': t_map[only_p],
                    'contains': [n['id'] for n in node_elements],
                })

    # Emit dependency / dataflow edges between primary nodes
    edge_elements: list[dict] = []
    seen_edges: set[tuple[str, str]] = set()

    def _is_iam_to_target_tf(src_a: str, dst_a: str) -> bool:
        if resources[src_a]['type'] != 'aws_iam_role':
            return False
        dst_ap = _VAR.lookup_tf_preset(resources[dst_a]['type'], resources[dst_a]['attrs'])
        dst_tags = _VAR.AWS_SERVICE_RULES.get(dst_ap or '', {}).get('tags', frozenset())
        return 'downstream_iam_target' in dst_tags and 'compute_caller' not in dst_tags

    def _add_tf_edge(src_a: str, dst_a: str, label: str = '') -> None:
        if src_a not in addr_to_id or dst_a not in addr_to_id or src_a == dst_a:
            return
        sid, did = addr_to_id[src_a], addr_to_id[dst_a]
        if (sid, did) in seen_edges:
            return
        seen_edges.add((sid, did))
        arr: dict = {'t': 'arrow', 'from': sid, 'to': did}
        if label:
            arr['text'] = _trunc(label, 20)
            arr['size'] = 14
        edge_elements.append(arr)

    for src_a, dst_a, lbl in folded_edges:
        _add_tf_edge(src_a, dst_a, lbl)

    for src_a, dst_a in raw_edges:
        if src_a in primary_addrs and dst_a in primary_addrs:
            # Skip redundant reverse IAM role arrow if compute -> role already exists (using sanitized IDs!)
            if (addr_to_id[dst_a], addr_to_id[src_a]) in seen_edges:
                continue
            # Suppress direct IAM Role -> downstream data/service target edge (matches AWS_IAM_DIRECT_TO_TARGET)
            if _is_iam_to_target_tf(src_a, dst_a):
                continue
            _add_tf_edge(src_a, dst_a)

    spec_out: dict = {
        'strategy': 'architecture',
        'colorMode': 'cloud',
        'layout': 'dag-lr',
        'layoutRankGap': 112,
        'layoutGap': 56,
        'elements': region_zone_els + vpc_zone_els + az_frame_els + zone_elements + node_elements + edge_elements,
    }
    spec_out['title'] = title or name or 'Terraform Infrastructure'
    return spec_out


# ═══════════════════════════ 6. CLOUDFORMATION / SAM / CDK IMPORTER ═══════════════════════════

_CFN_GLUE_TYPES = frozenset({
    'aws::ec2::securitygroup',
    'aws::ec2::securitygroupingress',
    'aws::ec2::securitygroupegress',
    'aws::ec2::routetable',
    'aws::ec2::route',
    'aws::ec2::subnetroutetableassociation',
    'aws::ec2::vpcgatewayattachment',
    'aws::ec2::vpcendpointroutetableassociation',
    'aws::ec2::vpcendpointsubnetassociation',
    'aws::rds::dbsubnetgroup',
    'aws::elasticache::subnetgroup',
    'aws::docdb::dbsubnetgroup',
    'aws::neptune::dbsubnetgroup',
    'aws::redshift::clustersubnetgroup',
    'aws::iam::role',
    'aws::iam::policy',
    'aws::iam::managedpolicy',
    'aws::iam::instanceprofile',
    'aws::lambda::permission',
    'aws::lambda::eventsourcemapping',
    'aws::sns::subscription',
    'aws::logs::loggroup',
    'aws::logs::metricfilter',
    'aws::logs::subscriptionfilter',
    'aws::elasticloadbalancingv2::listener',
    'aws::elasticloadbalancingv2::listenerrule',
    'aws::elasticloadbalancingv2::targetgroup',
    'aws::apigateway::resource',
    'aws::apigateway::method',
    'aws::apigateway::deployment',
    'aws::apigateway::stage',
    'aws::apigateway::account',
    'aws::apigatewayv2::integration',
    'aws::apigatewayv2::route',
    'aws::apigatewayv2::stage',
    'aws::s3::bucketpolicy',
    'aws::sqs::queuepolicy',
    'aws::sns::topicpolicy',
    'aws::ecs::taskdefinition',
})

_CFN_TAG_NAMES = (
    'Ref|GetAtt|Sub|Join|Select|Split|If|Equals|And|Or|Not|FindInMap|Base64|Cidr|ImportValue|GetAZs|Condition|Transform'
)
_CFN_SUB_REF_RE = re.compile(r'\$\{([A-Za-z][A-Za-z0-9]*)(?:\.[A-Za-z0-9.]+)?\}')
_CFN_INLINE_TAG_RE = re.compile(
    rf'^(?P<prefix>\s*(?:-\s+|[^#"\'\n][^:\n]*:\s+))!(?P<tag>{_CFN_TAG_NAMES})(?P<rest>\s+.*|\s*)$'
)
_CFN_BARE_LINE_TAG_RE = re.compile(
    rf'^(?P<prefix>\s*)!(?P<tag>{_CFN_TAG_NAMES})(?P<rest>\s+.*|\s*)$'
)
_CFN_FLOW_TAG_RE = re.compile(
    r'!(?P<tag>Ref|GetAtt|Sub)\s+(?P<arg>"(?:\\.|[^"\\])*"|\'(?:\'\'|[^\'])*\'|[^\s,\[\]{}#]+)'
)


def _strip_cfn_inline_comment(val: str) -> str:
    in_sq = False
    in_dq = False
    for idx, ch in enumerate(val):
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq and (idx == 0 or val[idx - 1] != '\\'):
            in_dq = not in_dq
        elif ch == '#' and not in_sq and not in_dq and (idx == 0 or val[idx - 1].isspace()):
            return val[:idx].rstrip()
    return val.rstrip()


def _unquote_cfn_scalar(val: str) -> str:
    s = _strip_cfn_inline_comment(val.strip())
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        try:
            return json.loads(s)
        except json.JSONDecodeError:
            return s[1:-1]
    if len(s) >= 2 and s[0] == "'" and s[-1] == "'":
        return s[1:-1].replace("''", "'")
    return s


def _rewrite_cfn_flow_tags(s: str) -> str:
    """Rewrite `!Ref X`, `!GetAtt X.Y`, `!Sub '...'` embedded inside YAML flow `[...]` / `{...}`."""
    out: list[str] = []
    i = 0
    n = len(s)
    in_sq = False
    in_dq = False
    while i < n:
        ch = s[i]
        if ch == "'" and not in_dq:
            in_sq = not in_sq
            out.append(ch)
            i += 1
            continue
        if ch == '"' and not in_sq and (i == 0 or s[i - 1] != '\\'):
            in_dq = not in_dq
            out.append(ch)
            i += 1
            continue
        if not in_sq and not in_dq and ch == '!':
            m = _CFN_FLOW_TAG_RE.match(s, i)
            if m:
                tag = m.group('tag')
                scalar = _unquote_cfn_scalar(m.group('arg'))
                key = 'Ref' if tag == 'Ref' else f'Fn::{tag}'
                out.append(f'{{{json.dumps(key)}: {json.dumps(scalar)}}}')
                i = m.end()
                continue
        out.append(ch)
        i += 1
    return ''.join(out)


def _normalize_cfn_yaml_tags(text: str) -> str:
    """Convert CloudFormation YAML short tags (`!Ref`, `!GetAtt`, `!Sub`, `!Join`, ...) into plain YAML."""
    out_lines: list[str] = []
    for line in text.splitlines():
        m = _CFN_INLINE_TAG_RE.match(line) or _CFN_BARE_LINE_TAG_RE.match(line)
        if not m:
            out_lines.append(_rewrite_cfn_flow_tags(line) if ('!Ref ' in line or '!GetAtt ' in line or '!Sub ' in line) else line)
            continue
        pref = m.group('prefix')
        tag = m.group('tag')
        rest = _strip_cfn_inline_comment(m.group('rest')).strip()
        if not rest or rest[0] in ('|', '>', '[', '{'):
            rewritten = _rewrite_cfn_flow_tags(rest) if rest and rest[0] in ('[', '{') else rest
            if tag == 'GetAtt' and rewritten.startswith('['):
                out_lines.append(f'{pref}{{"Fn::GetAtt": {rewritten}}}')
            elif tag == 'Sub' and rewritten.startswith('['):
                out_lines.append(f'{pref}{{"Fn::Sub": {rewritten}}}')
            else:
                out_lines.append(f'{pref}{rewritten}'.rstrip())
            continue
        scalar = _unquote_cfn_scalar(rest)
        if tag == 'Ref':
            out_lines.append(f'{pref}{{"Ref": {json.dumps(scalar)}}}')
        elif tag == 'GetAtt':
            out_lines.append(f'{pref}{{"Fn::GetAtt": {json.dumps(scalar)}}}')
        elif tag == 'Sub':
            out_lines.append(f'{pref}{{"Fn::Sub": {json.dumps(scalar)}}}')
        else:
            out_lines.append(f'{pref}{json.dumps(scalar)}')
    return '\n'.join(out_lines)


def _cfn_collect_refs(
    obj: Any,
    known_ids: set[str],
    out_refs: set[str],
    *,
    vpc_ids: set[str] | None = None,
    subnet_ids: set[str] | None = None,
    out_vpcs: set[str] | None = None,
    out_subnets: set[str] | None = None,
    parent_key: str = '',
    _depth: int = 0,
) -> None:
    if _depth > MAX_YAML_DEPTH:
        raise ValueError(f'CloudFormation property nesting depth exceeds maximum of {MAX_YAML_DEPTH}')

    def _record(hit_id: str) -> None:
        if hit_id not in known_ids:
            return
        out_refs.add(hit_id)
        pk_low = parent_key.lower()
        if vpc_ids and out_vpcs is not None and hit_id in vpc_ids and ('vpc' in pk_low or pk_low == ''):
            out_vpcs.add(hit_id)
        if subnet_ids and out_subnets is not None and hit_id in subnet_ids:
            out_subnets.add(hit_id)

    if isinstance(obj, dict):
        if 'Ref' in obj and isinstance(obj['Ref'], str):
            _record(obj['Ref'].strip())
        if 'Fn::GetAtt' in obj:
            ga = obj['Fn::GetAtt']
            if isinstance(ga, str) and '.' in ga:
                _record(ga.split('.', 1)[0].strip())
            elif isinstance(ga, list) and ga and isinstance(ga[0], str):
                _record(ga[0].strip())
        for k, v in obj.items():
            next_pk = parent_key if str(k).startswith('Fn::') or k == 'Ref' else str(k)
            _cfn_collect_refs(
                v, known_ids, out_refs,
                vpc_ids=vpc_ids, subnet_ids=subnet_ids,
                out_vpcs=out_vpcs, out_subnets=out_subnets,
                parent_key=next_pk, _depth=_depth + 1,
            )
    elif isinstance(obj, list):
        for item in obj:
            _cfn_collect_refs(
                item, known_ids, out_refs,
                vpc_ids=vpc_ids, subnet_ids=subnet_ids,
                out_vpcs=out_vpcs, out_subnets=out_subnets,
                parent_key=parent_key, _depth=_depth + 1,
            )
    elif isinstance(obj, str):
        # Only extract `${LogicalId}` substitution references — never match bare strings like `STAGE: Prod`
        for m in _CFN_SUB_REF_RE.finditer(obj):
            _record(m.group(1))


def _cfn_friendly_label(logical_id: str, rtype: str, entry: dict) -> str:
    # Prefer CDK construct leaf name when present (`MyStack/OrdersApi/Resource` -> `OrdersApi`)
    meta = entry.get('Metadata')
    base = logical_id
    if isinstance(meta, dict) and isinstance(meta.get('aws:cdk:path'), str):
        parts = [p for p in meta['aws:cdk:path'].split('/') if p and p not in ('Resource', 'Default')]
        if parts:
            base = parts[-1]
    # Humanize CamelCase logical ID (`OrdersTable` -> `Orders Table`)
    spaced = re.sub(r'([a-z0-9])([A-Z])', r'\1 \2', base)
    short_svc = rtype.split('::')[-1] if '::' in rtype else rtype
    short_map = {
        'Function': 'Lambda', 'RestApi': 'API GW', 'Api': 'API GW', 'HttpApi': 'API GW',
        'DBInstance': 'RDS', 'DBCluster': 'Aurora', 'Table': 'DynamoDB', 'SimpleTable': 'DynamoDB',
        'Bucket': 'S3', 'Queue': 'SQS', 'Topic': 'SNS', 'Distribution': 'CloudFront',
        'StateMachine': 'Step Fn', 'LoadBalancer': 'ALB', 'NatGateway': 'NAT GW',
        'InternetGateway': 'IGW', 'VPCEndpoint': 'VPC Endpoint', 'LogGroup': 'CW Logs',
        'Alarm': 'CW Alarm', 'Role': 'IAM Role',
    }
    svc_lbl = short_map.get(short_svc, short_svc)
    if svc_lbl.lower() in spaced.lower() or short_svc.lower() in spaced.lower():
        return _trunc(spaced, 26)
    return _trunc(f'{spaced}\n({svc_lbl})', 28)


def import_cloudformation(text: str, *, name: str | None = None, title: str | None = None) -> dict:
    """Convert AWS CloudFormation / SAM / CDK-synthesized YAML or JSON into an AWS Architecture spec."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('CloudFormation input is empty')
    _check_input_size(text, 'CloudFormation input')
    raw = _strip_code_fence(text).strip()

    if raw.startswith('{'):
        try:
            doc = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f'CloudFormation JSON is malformed: {exc}') from exc
        except RecursionError as exc:
            raise ValueError(f'CloudFormation JSON nesting depth exceeds maximum of {MAX_YAML_DEPTH}') from exc
    else:
        norm_yaml = _normalize_cfn_yaml_tags(raw)
        try:
            docs = _VY.parse_yaml_docs(norm_yaml)
        except YAMLParseError as exc:
            raise ValueError(f'CloudFormation YAML is malformed: {exc}') from exc
        doc = next((d for d in docs if isinstance(d, dict) and 'Resources' in d), docs[0] if docs else None)

    _check_nesting_depth(doc, MAX_YAML_DEPTH, 'CloudFormation')
    if not isinstance(doc, dict):
        raise ValueError('CloudFormation template root must be a mapping/object')
    raw_res = doc.get('Resources')
    if not isinstance(raw_res, dict) or not raw_res:
        raise ValueError('CloudFormation template contains no Resources section')

    resources: OrderedDict[str, dict[str, Any]] = OrderedDict()
    for lid, entry in raw_res.items():
        if not isinstance(lid, str) or not isinstance(entry, dict):
            continue
        rtype = str(entry.get('Type') or '').strip()
        if not rtype:
            continue
        props = entry.get('Properties') if isinstance(entry.get('Properties'), dict) else {}
        resources[lid] = {
            'id': lid,
            'type': rtype,
            'props': props,
            'entry': entry,
            'refs': set(),
            'vpc_refs': set(),
            'subnet_refs': set(),
        }

    if not resources:
        raise ValueError('CloudFormation Resources contains no typed resource entries')

    known_ids = set(resources.keys())
    vpc_lids = {lid for lid, r in resources.items() if r['type'].lower() == 'aws::ec2::vpc'}
    subnet_lids = {lid for lid, r in resources.items() if r['type'].lower() == 'aws::ec2::subnet'}

    for lid, r in resources.items():
        _cfn_collect_refs(
            r['props'], known_ids, r['refs'],
            vpc_ids=vpc_lids, subnet_ids=subnet_lids,
            out_vpcs=r['vpc_refs'], out_subnets=r['subnet_refs'],
        )
        dep_on = r['entry'].get('DependsOn')
        if isinstance(dep_on, str) and dep_on in known_ids:
            r['refs'].add(dep_on)
        elif isinstance(dep_on, list):
            for d in dep_on:
                if isinstance(d, str) and d in known_ids:
                    r['refs'].add(d)
        r['refs'].discard(lid)
        r['vpc_refs'].discard(lid)
        r['subnet_refs'].discard(lid)

    primary_lids = {
        lid for lid, r in resources.items()
        if lid not in vpc_lids
        and lid not in subnet_lids
        and r['type'].lower() not in _CFN_GLUE_TYPES
        and (_VAR.lookup_cfn_preset(r['type'], r['props']) is not None or r['type'].lower().startswith('custom::'))
    }

    # Promote referenced IAM Roles & CW LogGroups when stack is concise (<= 18 nodes)
    if len(primary_lids) <= 18:
        mf_lids = {lid for lid, r in resources.items() if r['type'].lower() == 'aws::logs::metricfilter'}
        for lid, r in resources.items():
            rt_low = r['type'].lower()
            if rt_low not in ('aws::iam::role', 'aws::logs::loggroup'):
                continue
            refd = any(lid in resources[p]['refs'] for p in primary_lids) or bool(r['refs'] & primary_lids)
            via_mf = rt_low == 'aws::logs::loggroup' and any(lid in resources[m]['refs'] for m in mf_lids)
            if refd or via_mf:
                primary_lids.add(lid)

    if not primary_lids:
        primary_lids = {
            lid for lid, r in resources.items()
            if _VAR.lookup_cfn_preset(r['type'], r['props']) is not None
        } or set(resources.keys())
        vpc_lids = set()
        subnet_lids = set()

    # Subnet -> VPC
    subnet_to_vpc: dict[str, str] = {}
    for sl in subnet_lids:
        v_hits = list(resources[sl]['vpc_refs'] or (resources[sl]['refs'] & vpc_lids))
        if v_hits:
            subnet_to_vpc[sl] = sorted(v_hits)[0]
        elif len(vpc_lids) == 1:
            subnet_to_vpc[sl] = next(iter(vpc_lids))

    # Expand DB/Cache subnet groups
    sg_subnets: dict[str, set[str]] = {}
    for lid, r in resources.items():
        if r['type'].lower() in (
            'aws::rds::dbsubnetgroup', 'aws::elasticache::subnetgroup',
            'aws::docdb::dbsubnetgroup', 'aws::neptune::dbsubnetgroup', 'aws::redshift::clustersubnetgroup',
        ):
            sh = (r['subnet_refs'] | r['refs']) & subnet_lids
            if sh:
                sg_subnets[lid] = sh

    res_to_subnet: dict[str, str] = {}
    res_to_vpc: dict[str, str] = {}
    for pl in primary_lids:
        r = resources[pl]
        preset = _VAR.lookup_cfn_preset(r['type'], r['props']) or 'service'
        rule = _VAR.AWS_SERVICE_RULES.get(preset)
        if rule and (
            rule['scope'] == 'global'
            or (rule['scope'] == 'regional' and not (r['subnet_refs'] and 'aws-subnet-private' in rule['allowed_parents']))
        ):
            continue
        sub_hits = set(r['subnet_refs'])
        for ref_id in r['refs']:
            if ref_id in sg_subnets:
                sub_hits |= sg_subnets[ref_id]
        vpc_hits = set(r['vpc_refs']) | (r['refs'] & vpc_lids)
        for sh in sub_hits:
            if sh in subnet_to_vpc:
                vpc_hits.add(subnet_to_vpc[sh])
        if len(sub_hits) == 1:
            res_to_subnet[pl] = next(iter(sub_hits))
        elif len(sub_hits) > 1 and vpc_hits:
            res_to_vpc[pl] = sorted(vpc_hits)[0]
        if vpc_hits and pl not in res_to_vpc:
            res_to_vpc[pl] = sorted(vpc_hits)[0]

    # Fold glue edges
    glue_lids = {lid for lid in resources if lid not in primary_lids and lid not in vpc_lids and lid not in subnet_lids}
    folded_edges: list[tuple[str, str, str]] = []
    for gl in glue_lids:
        gr = resources[gl]
        gt = gr['type'].lower()
        p_refs = [x for x in sorted(gr['refs']) if x in primary_lids]
        referencing_p = [p for p in primary_lids if gl in resources[p]['refs']]

        if gt == 'aws::lambda::eventsourcemapping':
            fns = [x for x in p_refs if 'lambda' in resources[x]['type'].lower() or 'function' in resources[x]['type'].lower()]
            srcs = [x for x in p_refs if x not in fns]
            for s in srcs:
                for f in fns:
                    folded_edges.append((s, f, 'trigger'))
        elif gt == 'aws::sns::subscription':
            topics = [x for x in p_refs if resources[x]['type'].lower() == 'aws::sns::topic']
            tgts = [x for x in p_refs if x not in topics]
            for t in topics:
                for dst in tgts:
                    folded_edges.append((t, dst, 'notify'))
        elif gt == 'aws::logs::metricfilter':
            lgs = [x for x in p_refs if resources[x]['type'].lower() == 'aws::logs::loggroup']
            mf_keys: set[tuple[str, str]] = set()
            mts = gr['props'].get('MetricTransformations')
            if isinstance(mts, list):
                for mt in mts:
                    if isinstance(mt, dict):
                        mn = str(mt.get('MetricName') or '').strip().lower()
                        ns = str(mt.get('MetricNamespace') or '').strip().lower()
                        if mn:
                            mf_keys.add((mn, ns))
            alarms = [
                p for p in primary_lids
                if resources[p]['type'].lower() in ('aws::cloudwatch::alarm', 'aws::cloudwatch::compositealarm')
                and (
                    gl in resources[p]['refs']
                    or bool(set(lgs) & resources[p]['refs'])
                    or any(
                        str(resources[p]['props'].get('MetricName') or '').strip().lower() == mn
                        and (not ns or not resources[p]['props'].get('Namespace')
                             or str(resources[p]['props'].get('Namespace') or '').strip().lower() == ns)
                        for mn, ns in mf_keys
                    )
                )
            ]
            # Fallback only when unambiguously 1 log group and 1 alarm exist
            if not alarms and len(lgs) == 1:
                all_alarms = [
                    p for p in primary_lids
                    if resources[p]['type'].lower() in ('aws::cloudwatch::alarm', 'aws::cloudwatch::compositealarm')
                ]
                if len(all_alarms) == 1:
                    alarms = all_alarms
            for lg in lgs:
                for al in alarms:
                    folded_edges.append((lg, al, 'metric filter'))
        elif gt in ('aws::apigatewayv2::integration', 'aws::apigateway::method'):
            apis = [x for x in p_refs if 'apigateway' in resources[x]['type'].lower() or 'serverless::api' in resources[x]['type'].lower()]
            tgts = [x for x in p_refs if x not in apis]
            for api in apis:
                for dst in tgts:
                    folded_edges.append((api, dst, 'invoke'))
        elif gt in ('aws::elasticloadbalancingv2::listener', 'aws::elasticloadbalancingv2::listenerrule'):
            lbs = [x for x in p_refs if 'loadbalancer' in resources[x]['type'].lower()]
            tgs = [x for x in gr['refs'] if x in glue_lids and resources[x]['type'].lower() == 'aws::elasticloadbalancingv2::targetgroup']
            tg_targets: list[str] = list(t for t in p_refs if t not in lbs)
            for tg in tgs:
                tg_targets.extend(x for x in resources[tg]['refs'] if x in primary_lids and x not in lbs)
                tg_targets.extend(p for p in primary_lids if tg in resources[p]['refs'] and p not in lbs)
            for lb in lbs:
                for dst in tg_targets:
                    folded_edges.append((lb, dst, 'route'))
        elif gt == 'aws::ecs::taskdefinition':
            for src in referencing_p:
                for dst in p_refs:
                    if src != dst:
                        folded_edges.append((src, dst, ''))

    # SAM implicit event wiring (`AWS::Serverless::Function` Properties.Events -> Api / SQS / SNS / S3 / EventBridge)
    for pl in primary_lids:
        r = resources[pl]
        if r['type'].lower() == 'aws::serverless::function':
            evts = r['props'].get('Events')
            if isinstance(evts, dict):
                ev_refs: set[str] = set()
                _cfn_collect_refs(evts, primary_lids, ev_refs)
                for ev_src in sorted(ev_refs):
                    if ev_src != pl:
                        folded_edges.append((ev_src, pl, 'trigger'))

    used_ids: set[str] = set()
    lid_to_id: dict[str, str] = {}
    for lid in resources:
        if lid in primary_lids:
            lid_to_id[lid] = _sanitize_id(lid, used_ids, prefix='cfn')

    node_elements: list[dict] = []
    for lid in resources:
        if lid not in primary_lids:
            continue
        r = resources[lid]
        nid = lid_to_id[lid]
        preset = _VAR.lookup_cfn_preset(r['type'], r['props']) or 'service'
        node_el: dict = {
            't': 'node',
            'preset': preset,
            'id': nid,
            'text': _cfn_friendly_label(lid, r['type'], r['entry']),
        }
        props = r['props']
        tag_val = props.get('Runtime') or props.get('Engine') or props.get('InstanceType') or props.get('DBInstanceClass')
        if isinstance(tag_val, str) and tag_val.strip() and preset in VC.PRESETS:
            fam = VC.PRESETS[preset][0]
            pos = 'tl' if fam in _BELOW_LABEL_FAMILIES else 'br'
            node_el['tags'] = [{'text': _trunc(tag_val.strip(), 16), 'pos': pos}]
        node_elements.append(node_el)

    subnet_members: OrderedDict[str, list[str]] = OrderedDict()
    for pl, sl in res_to_subnet.items():
        subnet_members.setdefault(sl, []).append(lid_to_id[pl])

    zone_elements: list[dict] = []
    subnet_frame_ids: dict[str, str] = {}
    subnet_az: dict[str, str] = {}
    vpc_contains: OrderedDict[str, list[str]] = OrderedDict()

    for sl, mems in subnet_members.items():
        if not mems:
            continue
        sr = resources[sl]
        fid = _sanitize_id(f'zone_{sl}', used_ids, prefix='sub')
        subnet_frame_ids[sl] = fid
        is_pub = (
            sr['props'].get('MapPublicIpOnLaunch') is True
            or str(sr['props'].get('MapPublicIpOnLaunch') or '').lower() == 'true'
            or 'public' in sl.lower()
        )
        is_iso = (not is_pub) and ('isolated' in sl.lower())
        zstyle = 'aws-subnet-public' if is_pub else ('aws-subnet-isolated' if is_iso else 'aws-subnet-private')
        cidr = sr['props'].get('CidrBlock')
        az_prop = sr['props'].get('AvailabilityZone')
        if isinstance(az_prop, str) and az_prop.strip():
            subnet_az[sl] = az_prop.strip()
        elif isinstance(az_prop, dict) and 'Fn::Select' in az_prop and isinstance(az_prop['Fn::Select'], list) and az_prop['Fn::Select']:
            subnet_az[sl] = f"AZ-{az_prop['Fn::Select'][0]}"
        f_el: dict = {
            't': 'frame',
            'id': fid,
            'zone': zstyle,
            'title': _trunc(f'Subnet: {sl}', 28),
            'contains': list(mems),
        }
        if isinstance(cidr, str) and cidr.strip():
            f_el['sub'] = cidr.strip()
        zone_elements.append(f_el)

    az_frame_els: list[dict] = []
    if len(set(subnet_az.values())) >= 2:
        az_groups: OrderedDict[tuple[str | None, str], list[str]] = OrderedDict()
        for sl, fid in subnet_frame_ids.items():
            pv = subnet_to_vpc.get(sl)
            az_v = subnet_az.get(sl)
            if az_v:
                az_groups.setdefault((pv, az_v), []).append(fid)
            elif pv:
                vpc_contains.setdefault(pv, []).append(fid)
        for (pv, az_v), fids in az_groups.items():
            az_id = _sanitize_id(f'az_{az_v}', used_ids, prefix='az')
            az_frame_els.append({
                't': 'cloudzone',
                'id': az_id,
                'zone': 'aws-az',
                'title': f'AZ: {az_v}',
                'contains': fids,
            })
            if pv:
                vpc_contains.setdefault(pv, []).append(az_id)
    else:
        for sl, fid in subnet_frame_ids.items():
            pv = subnet_to_vpc.get(sl)
            if pv:
                vpc_contains.setdefault(pv, []).append(fid)

    for pl, vl in res_to_vpc.items():
        sl = res_to_subnet.get(pl)
        if sl and subnet_to_vpc.get(sl) == vl and sl in subnet_frame_ids:
            continue
        vpc_contains.setdefault(vl, []).append(lid_to_id[pl])

    vpc_zone_els: list[dict] = []
    for vl, kids in vpc_contains.items():
        if not kids:
            continue
        vr = resources[vl]
        vid = _sanitize_id(f'zone_{vl}', used_ids, prefix='vpc')
        cidr = vr['props'].get('CidrBlock')
        vz: dict = {
            't': 'cloudzone',
            'id': vid,
            'zone': 'aws-vpc',
            'title': _trunc(f'VPC: {vl}', 28),
            'contains': list(kids),
        }
        if isinstance(cidr, str) and cidr.strip():
            vz['sub'] = cidr.strip()
        vpc_zone_els.append(vz)

    if not vpc_zone_els and not zone_elements and len(node_elements) >= 2:
        vpc_zone_els.append({
            't': 'cloudzone',
            'id': _sanitize_id('aws_stack', used_ids, prefix='cloud'),
            'zone': 'aws-cloud',
            'title': 'AWS CloudFormation Stack',
            'contains': [n['id'] for n in node_elements],
        })

    edge_elements: list[dict] = []
    seen_edges: set[tuple[str, str]] = set()

    def _add_cfn_edge(src_l: str, dst_l: str, label: str = '') -> None:
        if src_l not in lid_to_id or dst_l not in lid_to_id or src_l == dst_l:
            return
        sid, did = lid_to_id[src_l], lid_to_id[dst_l]
        if (sid, did) in seen_edges:
            return
        seen_edges.add((sid, did))
        arr: dict = {'t': 'arrow', 'from': sid, 'to': did}
        if label:
            arr['text'] = _trunc(label, 20)
            arr['size'] = 14
        edge_elements.append(arr)

    for s_l, d_l, lbl in folded_edges:
        _add_cfn_edge(s_l, d_l, lbl)

    # Reverse orientation when downstream resource holds `SourceArn`/`TopicArn`/`QueueArn` pointing to upstream
    def _is_iam_to_target_cfn(src_l: str, dst_l: str) -> bool:
        if resources[src_l]['type'].lower() != 'aws::iam::role':
            return False
        dst_ap = _VAR.lookup_cfn_preset(resources[dst_l]['type'], resources[dst_l]['props'])
        dst_tags = _VAR.AWS_SERVICE_RULES.get(dst_ap or '', {}).get('tags', frozenset())
        return 'downstream_iam_target' in dst_tags and 'compute_caller' not in dst_tags

    for lid in primary_lids:
        r = resources[lid]
        rt_low = r['type'].lower()
        for ref_l in sorted(r['refs']):
            if ref_l not in primary_lids:
                continue
            ref_t = resources[ref_l]['type'].lower()
            if (lid_to_id[ref_l], lid_to_id[lid]) in seen_edges:
                continue
            if _is_iam_to_target_cfn(lid, ref_l):
                continue
            if rt_low == 'aws::events::rule' and ref_t != 'aws::events::eventbus':
                _add_cfn_edge(lid, ref_l, 'event')
            elif ref_t == 'aws::cloudfront::originaccesscontrol' and rt_low == 'aws::cloudfront::distribution':
                _add_cfn_edge(lid, ref_l, 'OAC')
            else:
                _add_cfn_edge(lid, ref_l)

    desc = doc.get('Description')
    eff_title = title or name or (str(desc).strip()[:72] if isinstance(desc, str) and desc.strip() else 'AWS CloudFormation Stack')
    return {
        'strategy': 'architecture',
        'colorMode': 'cloud',
        'layout': 'dag-lr',
        'layoutRankGap': 112,
        'layoutGap': 56,
        'title': eff_title,
        'elements': vpc_zone_els + az_frame_els + zone_elements + node_elements + edge_elements,
    }
