"""Comprehensive tests for Wave 0B Shared Foundation modules:
  1. `scripts/ve_fs_guard.py` — symlink-safe path validation, confinement, sensitive paths, atomic O_NOFOLLOW I/O
  2. `scripts/ve_yaml.py` — hardened pure-Python YAML parser + merge key fixes (H10 & M5) + DoS caps
  3. `scripts/ve_svg_sanitize.py` — strict SVG-namespace allowlist sanitizer, CSS sanitizer, data URL guard, ID prefixer
"""
from __future__ import annotations

import base64
import json
import os
import pathlib
import stat
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
for _p in (str(ROOT / 'scripts'), str(ROOT / 'engine')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import theme as T  # noqa: E402
import ve_fs_guard as FSG  # noqa: E402
import ve_svg_sanitize as SVGS  # noqa: E402
import ve_yaml as VY  # noqa: E402


# ═══════════════════════════ 1. VE_FS_GUARD TESTS ═══════════════════════════


class TestOsRootAliases:
    def test_os_root_symlink_aliases_are_real_root_symlinks(self):
        aliases = FSG.os_root_symlink_aliases()
        assert isinstance(aliases, tuple)
        for p in aliases:
            assert isinstance(p, pathlib.Path)
            assert len(p.parts) == 2 and p.parts[0] == '/'
            st = os.lstat(p)
            assert stat.S_ISLNK(st.st_mode)
            assert FSG.is_exempt_os_alias(p, is_leaf=False) is True
            assert FSG.is_exempt_os_alias(p, is_leaf=True) is False

    def test_user_symlink_is_never_exempt(self, tmp_path):
        real_dir = tmp_path / 'real'
        real_dir.mkdir()
        user_link = tmp_path / 'user_link'
        user_link.symlink_to(real_dir)
        assert FSG.is_exempt_os_alias(user_link, is_leaf=False) is False
        assert FSG.is_exempt_os_alias(user_link, is_leaf=True) is False


class TestValidateNoSymlinkPath:
    @pytest.mark.parametrize('bad', [
        '',
        '   ',
        'foo\x00bar',
        'foo\nbar',
        'foo\rbar',
        'foo\tbar',
        'foo\x1fbar',
        'foo\x7fbar',
        b'/tmp/bytes',
        123,
    ])
    def test_rejects_empty_nul_control_and_non_str(self, bad):
        with pytest.raises(ValueError):
            FSG.validate_no_symlink_path(bad)

    def test_accepts_regular_existing_and_nonexistent_paths(self, tmp_path):
        sub = tmp_path / 'sub'
        sub.mkdir()
        f = sub / 'ok.json'
        f.write_text('{}', encoding='utf-8')

        assert FSG.validate_no_symlink_path(f, root_dir=tmp_path) == f.resolve()
        new_f = sub / 'future' / 'deep' / 'out.svg'
        assert FSG.validate_no_symlink_path(new_f, root_dir=tmp_path) == new_f.resolve()
        assert FSG.validate_no_symlink_path('sub/ok.json', base_dir=tmp_path, root_dir=tmp_path) == f.resolve()

    def test_allows_os_root_alias_prefix_e_g_macos_tmp(self):
        aliases = FSG.os_root_symlink_aliases()
        if pathlib.Path('/tmp') not in aliases:
            pytest.skip('/tmp is not an OS root symlink on this platform')
        cand = pathlib.Path('/tmp') / 've-fs-guard-nonexistent-subdir' / 'out.svg'
        res = FSG.validate_no_symlink_path(cand)
        assert res == cand.resolve()
        # Direct leaf OS root symlink MUST still be rejected
        with pytest.raises(ValueError, match='symlink'):
            FSG.validate_no_symlink_path('/tmp')

    def test_rejects_leaf_symlink_and_dangling_symlink(self, tmp_path):
        target = tmp_path / 'real.txt'
        target.write_text('hello', encoding='utf-8')
        link = tmp_path / 'link.txt'
        link.symlink_to(target)
        dangling = tmp_path / 'dangling.txt'
        dangling.symlink_to(tmp_path / 'does_not_exist.txt')

        with pytest.raises(ValueError, match='symlink'):
            FSG.validate_no_symlink_path(link, root_dir=tmp_path)
        with pytest.raises(ValueError, match='symlink'):
            FSG.validate_no_symlink_path(dangling, root_dir=tmp_path)

    def test_blocks_nonexistent_dotdot_symlink_bypass(self, tmp_path):
        """CRITICAL FIX: `<nonexistent>/../<symlink>/<child>` MUST be caught before `.resolve()`."""
        outside = tmp_path / 'outside'
        outside.mkdir()
        secret = outside / 'secret.txt'
        secret.write_text('TOP_SECRET', encoding='utf-8')

        work = tmp_path / 'work'
        work.mkdir()
        evil_link = work / 'evil_link'
        evil_link.symlink_to(outside)

        # Attack 1: nonexistent sibling collapsed via `..` into symlink -> existing child
        bypass1 = work / 'nonexistent_dir' / '..' / 'evil_link' / 'secret.txt'
        with pytest.raises(ValueError, match='symlink'):
            FSG.validate_no_symlink_path(bypass1)

        # Attack 2: deeper nonexistent chain collapsing into symlink -> nonexistent future child
        bypass2 = work / 'ghost_a' / 'ghost_b' / '..' / '..' / 'evil_link' / 'new_drop.txt'
        with pytest.raises(ValueError, match='symlink'):
            FSG.validate_no_symlink_path(bypass2)

        # Attack 3: relative variant via base_dir
        with pytest.raises(ValueError, match='symlink'):
            FSG.validate_no_symlink_path('ghost/../evil_link/secret.txt', base_dir=work)

        # Attack 4: symlink pointing INSIDE work still rejected through `<nonexistent>/..`
        inner = work / 'inner'
        inner.mkdir()
        inner_link = work / 'inner_link'
        inner_link.symlink_to(inner)
        with pytest.raises(ValueError, match='symlink'):
            FSG.validate_no_symlink_path(work / 'ghost' / '..' / 'inner_link' / 'file.json', root_dir=work)

    def test_blocks_existing_symlink_dotdot_sibling_traversal(self, tmp_path):
        outside = tmp_path / 'outside'
        outside.mkdir()
        work = tmp_path / 'work'
        work.mkdir()
        (work / 'safe.txt').write_text('ok', encoding='utf-8')
        (work / 'evil_link').symlink_to(outside)

        with pytest.raises(ValueError, match='symlink'):
            FSG.validate_no_symlink_path(work / 'evil_link' / '..' / 'safe.txt', root_dir=work)

    def test_enforces_root_dir_confinement(self, tmp_path):
        work = tmp_path / 'work'
        work.mkdir()
        outside = tmp_path / 'outside.json'
        outside.write_text('{}', encoding='utf-8')

        with pytest.raises(ValueError, match='escapes allowed root'):
            FSG.validate_no_symlink_path('../outside.json', base_dir=work, root_dir=work)
        with pytest.raises(ValueError, match='escapes allowed root'):
            FSG.validate_no_symlink_path(outside, root_dir=work)


class TestResolveConfinedPath:
    def test_confined_relative_and_absolute_rules(self, tmp_path):
        root = tmp_path / 'root'
        sub = root / 'sub'
        sub.mkdir(parents=True)
        inside_file = root / 'palette.json'
        inside_file.write_text('{}', encoding='utf-8')
        outside_file = tmp_path / 'outside.json'
        outside_file.write_text('{}', encoding='utf-8')

        # Relative inside root via `..` from sub -> allowed
        assert FSG.resolve_confined_path('../palette.json', base_dir=sub, root_dir=root) == inside_file.resolve()
        # Absolute inside root without symlinks -> allowed
        assert FSG.resolve_confined_path(inside_file, base_dir=sub, root_dir=root) == inside_file.resolve()
        # Absolute outside root -> rejected
        with pytest.raises(ValueError, match='escapes allowed root'):
            FSG.resolve_confined_path(outside_file, base_dir=sub, root_dir=root)
        # Relative escaping root -> rejected
        with pytest.raises(ValueError, match='escapes allowed root'):
            FSG.resolve_confined_path('../../outside.json', base_dir=sub, root_dir=root)
        # Without root_dir: allow_absolute_without_root toggle
        assert FSG.resolve_confined_path(outside_file, base_dir=sub, root_dir=None, allow_absolute_without_root=True) == outside_file.resolve()
        with pytest.raises(ValueError, match='Absolute'):
            FSG.resolve_confined_path(outside_file, base_dir=sub, root_dir=None, allow_absolute_without_root=False)


class TestSensitivePathsAndBlockedOutDirs:
    def test_blocks_sensitive_home_files_shell_profiles_and_system_dirs(self, tmp_path, monkeypatch):
        fake_home = tmp_path / 'fakehome'
        fake_home.mkdir()
        monkeypatch.setenv('HOME', str(fake_home))

        sensitive_rels = [
            '.ssh',
            '.ssh/id_ed25519',
            '.aws',
            '.aws/credentials',
            '.kube/config',
            '.gnupg/secring.gpg',
            '.config/gcloud/application_default_credentials.json',
            '.docker/config.json',
            '.npmrc',
            '.pypirc',
            '.netrc',
            '.bashrc',
            '.zshrc',
            '.profile',
            '.bash_profile',
            '.zprofile',
        ]
        for rel in sensitive_rels:
            cand = fake_home / rel
            assert FSG.is_sensitive_home_path(cand) is True, f'Expected sensitive: {rel}'
            assert FSG.is_blocked_default_out_dir(cand) is True, f'Expected blocked out dir: {rel}'

        # Direct $HOME root itself is blocked
        assert FSG.is_sensitive_home_path(fake_home) is True
        assert FSG.is_blocked_default_out_dir(fake_home) is True

        # Ancestor of $HOME and $HOME/.config are blocked as default out/scan dirs
        assert FSG.is_blocked_default_out_dir(tmp_path) is True
        assert FSG.is_blocked_default_out_dir(fake_home / '.config') is True

        # System dirs are blocked
        for sys_p in (
            '/', '/etc', '/etc/passwd', '/private/etc', '/usr', '/bin', '/sbin',
            '/System', '/Library', '/proc', '/sys', '/dev', 'C:\\Windows\\System32',
        ):
            assert FSG.is_sensitive_home_path(pathlib.Path(sys_p)) is True, f'Expected system blocked: {sys_p}'
            assert FSG.is_blocked_default_out_dir(pathlib.Path(sys_p)) is True

        # Normal project directory under $HOME is allowed!
        project = fake_home / 'projects' / 'diagrams'
        project.mkdir(parents=True)
        assert FSG.is_sensitive_home_path(project) is False
        assert FSG.is_blocked_default_out_dir(project) is False

    def test_blocked_default_out_dir_allows_system_temp_and_blocks_var(self, tmp_path):
        # Real OS temp dir (outside $HOME) is allowed; `/var/log` is blocked
        assert FSG.is_blocked_default_out_dir(tmp_path) is False
        assert FSG.is_blocked_default_out_dir(pathlib.Path('/var/log')) is True
        assert FSG.is_blocked_default_out_dir(pathlib.Path('/private/var/log')) is True


class TestNoFollowReadAndAtomicWrite:
    def test_open_readonly_nofollow_reads_enforces_cap_and_rejects_symlinks(self, tmp_path):
        f = tmp_path / 'data.bin'
        f.write_bytes(b'0123456789')
        assert FSG.open_readonly_nofollow(f) == b'0123456789'
        assert FSG.open_readonly_nofollow(f, max_bytes=10) == b'0123456789'
        with pytest.raises(ValueError, match='maximum allowed size'):
            FSG.open_readonly_nofollow(f, max_bytes=9)

        link = tmp_path / 'data.link'
        link.symlink_to(f)
        with pytest.raises(ValueError, match='symlink'):
            FSG.open_readonly_nofollow(link)

        sub = tmp_path / 'adir'
        sub.mkdir()
        with pytest.raises(ValueError, match='non-regular'):
            FSG.open_readonly_nofollow(sub)

    def test_atomic_write_nofollow_writes_replaces_rejects_symlinks_and_cleans_up(self, tmp_path, monkeypatch):
        out = tmp_path / 'report.txt'
        FSG.atomic_write_text_nofollow(out, 'first\n')
        assert out.read_text(encoding='utf-8') == 'first\n'

        FSG.atomic_write_bytes_nofollow(out, b'second', mode=0o600)
        assert out.read_bytes() == b'second'
        if os.name != 'nt':
            assert stat.S_IMODE(os.lstat(out).st_mode) == 0o600

        # Refuse to overwrite a leaf symlink
        victim = tmp_path / 'victim.txt'
        victim.write_text('UNTOUCHED', encoding='utf-8')
        sym = tmp_path / 'sym.txt'
        sym.symlink_to(victim)
        with pytest.raises(ValueError, match='symlink'):
            FSG.atomic_write_text_nofollow(sym, 'OVERWRITTEN')
        assert victim.read_text(encoding='utf-8') == 'UNTOUCHED'

        # Refuse to write via `<nonexistent>/../<symlink>/out.txt`
        outside = tmp_path / 'outside'
        outside.mkdir()
        sym_dir = tmp_path / 'sym_dir'
        sym_dir.symlink_to(outside)
        with pytest.raises(ValueError, match='symlink'):
            FSG.atomic_write_text_nofollow(tmp_path / 'ghost' / '..' / 'sym_dir' / 'drop.txt', 'bad')
        assert list(outside.iterdir()) == []

        # Temp file cleaned up on os.replace failure
        def _boom(_src, _dst):
            raise OSError('simulated replace failure')

        monkeypatch.setattr(os, 'replace', _boom)
        with pytest.raises(OSError, match='simulated replace failure'):
            FSG.atomic_write_text_nofollow(tmp_path / 'fail.txt', 'data')
        leftovers = [p for p in tmp_path.iterdir() if p.name.startswith('.ve-tmp-')]
        assert leftovers == []


# ═══════════════════════════ 2. VE_YAML TESTS ═══════════════════════════


class TestVeYamlCoreAndMergeFixes:
    def test_multidoc_scalars_flow_block_scalars_and_json_fast_path(self):
        yml = """
        %YAML 1.2
        ---
        name: "quoted # not a comment" # trailing comment
        ref: '#/components/schemas/User'
        image: ghcr.io/acme/app:1.4.2
        url: https://example.com:8443/v1
        num_int: 42
        num_float: -3.5e2
        flag_t: true
        flag_f: false
        empty: ~
        escaped: "line1\\n\\t\\u0041"
        single_esc: 'it''s fine'
        flow_list: [a, "b", {k: 1, flag: true}]
        multiline_flow: [
          alpha, # comment
          beta
        ]
        lit_strip: |-
          echo "hello"
          echo "--- not doc sep"
        lit_keep: |+
          keep_me

        lit_ind: |2
            two_leading_spaces
          zero_leading_spaces
        folded: >
          folded line one
          folded line two
        ...
        ---
        apiVersion: v1
        kind: ConfigMap
        """
        docs = VY.parse_yaml_documents(yml)
        assert docs == VY.parse_yaml_docs(yml)
        assert len(docs) == 2
        d0, d1 = docs
        assert d0['name'] == 'quoted # not a comment'
        assert d0['ref'] == '#/components/schemas/User'
        assert d0['image'] == 'ghcr.io/acme/app:1.4.2'
        assert d0['url'] == 'https://example.com:8443/v1'
        assert d0['num_int'] == 42
        assert d0['num_float'] == pytest.approx(-350.0)
        assert d0['flag_t'] is True and d0['flag_f'] is False and d0['empty'] is None
        assert d0['escaped'] == 'line1\n\tA'
        assert d0['single_esc'] == "it's fine"
        assert d0['flow_list'] == ['a', 'b', {'k': 1, 'flag': True}]
        assert d0['multiline_flow'] == ['alpha', 'beta']
        assert d0['lit_strip'] == 'echo "hello"\necho "--- not doc sep"'
        assert d0['lit_keep'] == 'keep_me\n\n'
        assert d0['lit_ind'] == '  two_leading_spaces\nzero_leading_spaces'
        assert d0['folded'] == 'folded line one folded line two'
        assert d1 == {'apiVersion': 'v1', 'kind': 'ConfigMap'}

        # JSON fast path & parse_yaml_scalar
        assert VY.parse_yaml('{"a": [1, true, null]}') == {'a': [1, True, None]}
        assert VY.parse_yaml_scalar('[1, "two", {x: 3}]') == [1, 'two', {'x': 3}]

    def test_merge_key_bug1_block_sequence_merge_and_precedence(self):
        """Tooling H10: block-sequence merge `<<:\\n  - *a\\n  - *b` with YAML 1.1 precedence."""
        yml = """
        a: &a
          host: primary.db
          port: 5432
          timeout: 10
        b: &b
          port: 6432
          ssl: true
          timeout: 30
        c:
          <<:
            - *a
            - *b
          timeout: 5
        d:
          host: override-before.db
          <<:
          - *a
          - *b
        """
        doc = VY.parse_yaml(yml)
        # Earlier `*a` beats `*b` (`port: 5432`), explicit `timeout: 5` overrides both, `ssl` from `*b`
        assert doc['c'] == {'host': 'primary.db', 'port': 5432, 'timeout': 5, 'ssl': True}
        # Explicit key BEFORE `<<:` (`host`) is NOT overwritten; same-indent `- *a` / `- *b` works too
        assert doc['d'] == {'host': 'override-before.db', 'port': 5432, 'timeout': 10, 'ssl': True}

    def test_merge_key_bug2_sequence_item_mapping_merge(self):
        """Tooling M5: merge key as first key OR sibling key of a sequence-item mapping."""
        yml = """
        common: &common
          image: nginx:1.27
          name: default-svc
          replicas: 2
        extra: &extra
          replicas: 5
          port: 8080
        containers:
          - <<: *common
            name: api
          - name: worker
            <<: *common
          - <<:
              - *common
              - *extra
            name: gateway
          - <<: [*common, *extra]
            port: 9090
        flow_merged:
          - {<<: *common, name: flow-after}
          - {name: flow-before, <<: *common}
        """
        doc = VY.parse_yaml(yml)
        c0, c1, c2, c3 = doc['containers']
        # 1. Merge as FIRST key of sequence item, overridden by sibling `name: api`
        assert c0 == {'image': 'nginx:1.27', 'name': 'api', 'replicas': 2}
        assert '<<' not in c0
        # 2. Explicit FIRST key `name: worker` MUST NOT be clobbered by sibling `<<: *common`
        assert c1 == {'name': 'worker', 'image': 'nginx:1.27', 'replicas': 2}
        # 3. Block-sequence merge as FIRST key of sequence item (`*common` beats `*extra` for `replicas`)
        assert c2 == {'image': 'nginx:1.27', 'name': 'gateway', 'replicas': 2, 'port': 8080}
        # 4. Flow-sequence merge as FIRST key of sequence item with override
        assert c3 == {'image': 'nginx:1.27', 'name': 'default-svc', 'replicas': 2, 'port': 9090}
        # 5. Flow mapping merges
        assert doc['flow_merged'][0] == {'image': 'nginx:1.27', 'name': 'flow-after', 'replicas': 2}
        assert doc['flow_merged'][1] == {'name': 'flow-before', 'image': 'nginx:1.27', 'replicas': 2}

    def test_security_caps_billion_laughs_depth_size_and_linear_speed(self, monkeypatch):
        # 1. Billion laughs via flow alias bomb
        lines = ['a: &a ["lol", "lol", "lol", "lol", "lol", "lol", "lol", "lol", "lol"]']
        prev = 'a'
        for ch in 'bcdefghijklmno':
            refs = ', '.join(f'*{prev}' for _ in range(9))
            lines.append(f'{ch}: &{ch} [{refs}]')
            prev = ch
        t0 = time.monotonic()
        with pytest.raises(VY.YAMLParseError, match='budget'):
            VY.parse_yaml('\n'.join(lines))
        assert (time.monotonic() - t0) < 0.25

        # 2. Billion laughs via block-sequence merge bomb
        mlines = ['a: &a', '  k1: v1', '  k2: v2']
        prev = 'a'
        for i in range(1, 18):
            cur = f'm{i}'
            mlines.extend([
                f'{cur}: &{cur}',
                '  <<:',
                f'    - *{prev}',
                f'  r1: *{prev}',
                f'  r2: *{prev}',
                f'  r3: *{prev}',
            ])
            prev = cur
        t1 = time.monotonic()
        with pytest.raises(VY.YAMLParseError, match='budget'):
            VY.parse_yaml('\n'.join(mlines))
        assert (time.monotonic() - t1) < 0.25

        # 3. Depth caps (block, flow, JSON)
        deep_block = '\n'.join('  ' * i + f'k{i}:' for i in range(100)) + '\n' + '  ' * 100 + 'leaf: 1\n'
        with pytest.raises(VY.YAMLParseError, match='depth'):
            VY.parse_yaml(deep_block)
        deep_flow = 'root: ' + '[' * 100 + "'x'" + ']' * 100
        with pytest.raises(VY.YAMLParseError, match='depth'):
            VY.parse_yaml(deep_flow)
        nested: dict = {'leaf': 1}
        for _ in range(100):
            nested = {'n': nested}
        with pytest.raises(VY.YAMLParseError, match='depth'):
            VY.parse_yaml(json.dumps(nested))

        # 4. Input byte cap (YAMLParseError is also a ValueError)
        assert issubclass(VY.YAMLParseError, ValueError)
        monkeypatch.setattr(VY, 'MAX_INPUT_BYTES', 128)
        with pytest.raises(VY.YAMLParseError, match='maximum allowed size'):
            VY.parse_yaml('a: ' + 'x' * 200)

        # 5. Linear performance on 2,500 keys (zero quadratic slicing)
        monkeypatch.setattr(VY, 'MAX_INPUT_BYTES', 4 * 1024 * 1024)
        big_yaml = '\n'.join(f'key_{i}: "value \\u0041 {i}"' for i in range(2500))
        t2 = time.monotonic()
        parsed_big = VY.parse_yaml(big_yaml)
        assert len(parsed_big) == 2500
        assert parsed_big['key_2499'] == 'value A 2499'
        assert (time.monotonic() - t2) < 0.5


# ═══════════════════════════ 3. VE_SVG_SANITIZE TESTS ═══════════════════════════


def _b64(text: str) -> str:
    return base64.b64encode(text.encode('utf-8')).decode('ascii')


class TestSvgSanitizeAndHrefGuards:
    def test_csp_meta_constants(self):
        assert "default-src 'none'" in SVGS.HTML_CSP_META
        assert "script-src 'unsafe-inline'" in SVGS.HTML_CSP_META
        assert "frame-ancestors 'none'" in SVGS.HTML_CSP_META
        assert "base-uri 'none'" in SVGS.HTML_CSP_META
        assert "form-action 'none'" in SVGS.HTML_CSP_META

        assert "default-src 'none'" in SVGS.HTML_CSP_META_NOSCRIPT
        assert "script-src 'none'" in SVGS.HTML_CSP_META_NOSCRIPT
        assert "unsafe-inline" not in SVGS.HTML_CSP_META_NOSCRIPT.split('script-src')[1].split(';')[0]

    def test_is_safe_svg_href_tag_rules_and_embedded_svg_validation(self):
        safe_svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>'
        evil_svg_script = '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        evil_svg_handler = '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><rect width="10" height="10"/></svg>'
        evil_svg_fo = '<svg xmlns="http://www.w3.org/2000/svg"><foreignObject><div>x</div></foreignObject></svg>'
        evil_svg_css = '<svg xmlns="http://www.w3.org/2000/svg"><style>body{background:url(https://evil.com/x)}</style></svg>'
        evil_svg_xhtml = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:x="http://www.w3.org/1999/xhtml"><x:script>alert(1)</x:script></svg>'

        safe_svg_b64 = f'data:image/svg+xml;base64,{_b64(safe_svg)}'
        safe_svg_pct = f'data:image/svg+xml,{urllib.parse.quote(safe_svg)}'
        nested_svg_b64 = f'data:image/svg+xml;base64,{_b64(f"""<svg xmlns="http://www.w3.org/2000/svg"><image href="{safe_svg_b64}"/></svg>""")}'

        # Local fragments allowed across tags
        for tag in ('a', 'use', 'image', ''):
            assert SVGS.is_safe_svg_href('#local-id', tag=tag) is True

        # `<image>`: raster base64 & verified SVG data URLs only
        assert SVGS.is_safe_svg_href('data:image/png;base64,AAAA', tag='image') is True
        assert SVGS.is_safe_svg_href('data:image/webp;base64,AAAA', tag='image') is True
        assert SVGS.is_safe_svg_href(safe_svg_b64, tag='image') is True
        assert SVGS.is_safe_svg_href(safe_svg_pct, tag='image') is True

        for bad_img in (
            f'data:image/svg+xml;base64,{_b64(evil_svg_script)}',
            f'data:image/svg+xml;base64,{_b64(evil_svg_handler)}',
            f'data:image/svg+xml;base64,{_b64(evil_svg_fo)}',
            f'data:image/svg+xml;base64,{_b64(evil_svg_css)}',
            f'data:image/svg+xml;base64,{_b64(evil_svg_xhtml)}',
            f'data:image/svg+xml,{urllib.parse.quote(evil_svg_handler)}',
            nested_svg_b64,
            f'data:image/svg+xml;base64,{urllib.parse.quote(safe_svg)}',
            'data:image/png;base64,not!!valid!!b64',
            'data:text/html,<script>alert(1)</script>',
            'https://example.com/pic.png',
            'http://example.com/pic.png',
            'file:///etc/passwd',
            'javascript:alert(1)',
        ):
            assert SVGS.is_safe_svg_href(bad_img, tag='image') is False, f'Should reject image href: {bad_img[:60]}'

        # `<a>`: allows https, #, safe relative; rejects javascript/vbscript/data/file/http/protocol-relative
        for ok_a in ('https://example.com/docs', '#section-1', './guide.html', '/docs/arch.html', 'page.html'):
            assert SVGS.is_safe_svg_href(ok_a, tag='a') is True, f'Should allow <a> href: {ok_a}'
        for bad_a in (
            'javascript:alert(1)',
            '  java\tscript:alert(1)',
            'JavaScript:alert(1)',
            'vbscript:msgbox(1)',
            'data:text/html,<script>alert(1)</script>',
            'file:///etc/passwd',
            'http://insecure.example.com',
            '//evil.example.com/phish',
            '/\\evil.example.com',
        ):
            assert SVGS.is_safe_svg_href(bad_a, tag='a') is False, f'Should reject <a> href: {bad_a}'

        # `<use>` and other tags: ONLY local fragment `#...`
        assert SVGS.is_safe_svg_href('https://example.com/icons.svg#i', tag='use') is False
        assert SVGS.is_safe_svg_href('data:image/png;base64,AAAA', tag='use') is False
        assert SVGS.is_safe_svg_href(safe_svg_b64, tag='use') is False
        assert SVGS.is_safe_svg_href('javascript:alert(1)', tag='feImage') is False

        # `is_safe_data_image_url`: raster base64 or safe base64 SVG only
        assert SVGS.is_safe_data_image_url('data:image/png;base64,AAAA') is True
        assert SVGS.is_safe_data_image_url('data:image/jpeg;base64,AAAA') is True
        assert SVGS.is_safe_data_image_url(safe_svg_b64) is True
        assert SVGS.is_safe_data_image_url(f'data:image/svg+xml;base64,{_b64(evil_svg_script)}') is False
        assert SVGS.is_safe_data_image_url('https://example.com/img.png') is False
        assert SVGS.is_safe_data_image_url('http://example.com/img.png') is False
        assert SVGS.is_safe_data_image_url('file:///etc/passwd') is False
        assert SVGS.is_safe_data_image_url('javascript:alert(1)') is False
        assert SVGS.is_safe_data_image_url('data:image/png;base64,AAAA\x00') is False

    def test_sanitize_css_text_strips_attacks_and_preserves_legit_svg_css(self):
        legit = (
            '@keyframes ve-dash { to { stroke-dashoffset: -18; } }\n'
            '@media (prefers-reduced-motion: no-preference) {\n'
            '  .ve-anim-flow { stroke: var(--l4); mask: url(#m-1); filter: url("#f-2"); }\n'
            '}\n'
            'svg[data-ve-fig]{--ink:#111A2B}'
        )
        assert SVGS.sanitize_css_text(legit) == legit

        dirty = (
            '@import url("https://evil.com/x.css"); '
            '@im/*obf*/port "https://evil.com/y.css"; '
            '@\\69 mport "https://evil.com/z.css"; '
            '.a { width: expression(alert(1)); height: exp/*x*/ression((1+2)); '
            'behavior: url(xss.htc); -moz-binding: url("http://evil/x.xml#xss"); '
            'background: url(https://evil.com/leak.png); '
            'list-style: url(http://evil.com/a); '
            'cursor: url(data:image/svg+xml,<svg/>); '
            'content: \\75 rl(//evil.com/p); '
            'mask: url(#keep-me); color: var(--ink); } '
            '</style><script>alert(9)</script>'
        )
        cleaned = SVGS.sanitize_css_text(dirty)
        low = cleaned.lower()
        assert '@import' not in low
        assert 'expression(' not in low
        assert 'behavior:' not in low
        assert '-moz-binding' not in low
        assert 'https://evil.com' not in low
        assert 'http://evil.com' not in low
        assert 'data:image' not in low
        assert '//evil.com' not in low
        assert '</style' not in low
        assert '<script' not in low
        # Safe local fragment and CSS var preserved
        assert 'url(#keep-me)' in cleaned
        assert 'var(--ink)' in cleaned

    def test_sanitize_svg_for_html_blocks_all_xss_probes_and_keeps_audit_clean(self):
        # 1. DOCTYPE / ENTITY fails closed before ET.fromstring
        xxe = '<!DOCTYPE svg [<!ENTITY lol "lol">]><svg xmlns="http://www.w3.org/2000/svg"><text>&lol;</text></svg>'
        assert SVGS.sanitize_svg_for_html(xxe) == ''
        assert SVGS.sanitize_svg_for_html('<script>alert(1)</script>') == ''

        # 2. Kitchen-sink SVG XSS probe
        dirty = (
            '<svg xmlns="http://www.w3.org/2000/svg" '
            'xmlns:xlink="http://www.w3.org/1999/xlink" '
            'xmlns:xhtml="http://www.w3.org/1999/xhtml" '
            'viewBox="0 0 200 100" onload="alert(1)">'
            '<style>@import url("https://evil.com/a.css"); '
            '.box { fill: var(--fill-soft); stroke: var(--ink); background: url(https://evil.com/b); mask: url(#m1); }</style>'
            '<script>alert("xss")</script>'
            '<xhtml:script>alert("xhtml")</xhtml:script>'
            '<g xmlns="http://www.w3.org/1999/xhtml"><img src="x" onerror="alert(2)"/></g>'
            '<foreignObject><div>evil</div></foreignObject>'
            '<iframe src="https://evil.example"/>'
            '<object data="https://evil.example"/>'
            '<embed src="https://evil.example"/>'
            '<form action="https://evil.example"><button formaction="https://evil.example">go</button></form>'
            '<animate attributeName="x" from="0" to="10"/>'
            '<set attributeName="href" to="javascript:alert(3)"/>'
            '<handler>alert(4)</handler>'
            '<a href="javascript:alert(5)" onclick="alert(6)" formaction="https://evil.example">'
            '<rect width="10" height="10" fill="var(--fill-l4)"/></a>'
            '<a href="https://docs.example.com/arch"><text fill="var(--ink)">Docs</text></a>'
            '<use xlink:href="https://evil.example/a.svg#x"/>'
            '<use href="#sym1"/>'
            '<g clip-path="url (https://evil.example/c#x)" mask="url(#m1)" '
            'style="fill: var(--ink); background: url(https://evil.example/bg); filter: url(#f1)">'
            '<image href="data:text/html,&lt;script&gt;alert(7)&lt;/script&gt;"/>'
            '<image href="data:image/png;base64,AAAA"/>'
            '<text fill="var(--ink)">safe label</text>'
            '</g></svg>'
        )
        out = SVGS.sanitize_svg_for_html(dirty)
        low = out.lower()
        assert out.startswith('<svg ')
        assert 'ns0:' not in out
        for forbidden in (
            '<script', 'xhtml', 'foreignobject', '<iframe', '<object', '<embed',
            '<form', '<button', '<animate', '<set', '<handler',
            'onload=', 'onclick=', 'onerror=', 'formaction=', 'javascript:',
            'data:text/html', '@import', 'https://evil.example', 'https://evil.com',
        ):
            assert forbidden not in low, f'Leaked forbidden token {forbidden!r} in: {out}'

        # Safe content preserved
        assert 'https://docs.example.com/arch' in out
        assert 'href="#sym1"' in out
        assert 'url(#m1)' in out
        assert 'url(#f1)' in out
        assert 'data:image/png;base64,AAAA' in out
        assert 'safe label' in out

        # Valid XML & zero theme.audit() hex violations
        root = ET.fromstring(out)
        assert root.tag == f'{{{SVGS.SVG_NS}}}svg'
        assert T.audit(out) == []

    def test_prefix_svg_ids_rewrites_attributes_only_and_preserves_text(self):
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
            '<defs><mask id="m1"><rect width="10" height="10" fill="var(--ink)"/></mask>'
            '<symbol id="sym1"/></defs>'
            '<g mask="url(#m1)" clip-path="url(#cp1)" marker-end="url(#arr1)" '
            'style="fill: url(#grad1); filter: url(\'#flt1\')">'
            '<use href="#sym1" xlink:href="#sym1"/>'
            '<a href="https://example.com/#keep"><text fill="var(--ink)">'
            '<tspan>id="root" href="#top" url(#keep)</tspan></text></a>'
            '<text fill="var(--ink)">id="foo" url(#bar) href="#baz"</text>'
            '</g></svg>'
        )
        out = SVGS.prefix_svg_ids(svg, 's2-')
        assert 'ns0:' not in out
        assert T.audit(out) == []

        root = ET.fromstring(out)
        ns = f'{{{SVGS.SVG_NS}}}'
        xns = f'{{{SVGS.XLINK_NS}}}'

        assert root.find(f'.//{ns}mask').attrib['id'] == 's2-m1'
        assert root.find(f'.//{ns}symbol').attrib['id'] == 's2-sym1'
        g = root.find(f'.//{ns}g')
        assert g.attrib['mask'] == 'url(#s2-m1)'
        assert g.attrib['clip-path'] == 'url(#s2-cp1)'
        assert g.attrib['marker-end'] == 'url(#s2-arr1)'
        assert 'url(#s2-grad1)' in g.attrib['style']
        assert "url('#s2-flt1')" in g.attrib['style']

        use = root.find(f'.//{ns}use')
        assert use.attrib['href'] == '#s2-sym1'
        assert use.attrib[f'{xns}href'] == '#s2-sym1'

        # External link fragment NOT touched
        anchor = root.find(f'.//{ns}a')
        assert anchor.attrib['href'] == 'https://example.com/#keep'

        # Literal <text> and <tspan> content completely untouched
        tspan = root.find(f'.//{ns}tspan')
        assert tspan.text == 'id="root" href="#top" url(#keep)'
        texts = root.findall(f'.//{ns}text')
        assert texts[-1].text == 'id="foo" url(#bar) href="#baz"'

        # DOCTYPE rejected cleanly
        assert SVGS.prefix_svg_ids('<!DOCTYPE svg><svg/>', 'p-') == ''
